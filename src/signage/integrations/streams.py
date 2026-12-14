"""Streams: the MediaMTX catalog. `GET {base_url}/streams/` lists channels with a
status; only live ones go on the wall.

Streams tells its channels apart from its own view of them: `source.status` says whether it
could check its media server recently (`fresh`), only a while ago (`stale`), or not at all
(`unavailable`), and `source.age_seconds` how old that check is. An answer it can't vouch for
is no observation: the channels last confirmed stay on the screen, marked as not current,
until they are SIGNAGE_STREAMS_RETAIN_SECONDS old by Streams' own count. A confirmed answer
replaces them at once, also when it has no live channel.
"""

from __future__ import annotations

import math
import posixpath
import re
from datetime import datetime
from typing import Any, NotRequired, TypedDict
from urllib.parse import urlsplit

from django.conf import settings

from signage.integrations.base import Budget, IntegrationClient, Snapshot, media_type
from signage.models import Integration

MAX_REDIRECTS = 3
SOURCE_STATES = ("fresh", "stale", "unavailable")
# Stream IDs are placed into Django's <str:stream_id> URL reverse; reject slashes,
# control characters, or empty strings so a malformed upstream record never triggers 500.
STREAM_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
FORBIDDEN_THUMBNAIL_PREFIXES = ("/admin/", "/api/")


class Channel(TypedDict):
    id: str
    name: str
    audio_only: bool
    thumbnail_url: str
    watch_url: str


class StreamsData(TypedDict):
    live: list[Channel]
    # fresh, stale or unavailable. Anything else Streams might say counts as unavailable.
    source_status: str
    observed_at: str | None
    age_seconds: NotRequired[float | None]


def _age(source: dict[str, Any]) -> float | None:
    value = source.get("age_seconds")
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or value < 0
        or not math.isfinite(value)
    ):
        return None
    return float(value)


def parse_streams(payload: dict[str, Any]) -> StreamsData:
    source = payload.get("source") or {}
    status = source.get("status")
    if (source.get("age_seconds") is not None and _age(source) is None) or not isinstance(
        payload.get("results"), list
    ):
        status = "unavailable"
    live: list[Channel] = []
    for raw in payload.get("results") or []:
        # A channel whose status can't be confirmed is not shown as live.
        if not isinstance(raw, dict) or raw.get("status") != "live":
            continue
        raw_id = raw.get("id")
        if not isinstance(raw_id, str) or not STREAM_ID_RE.fullmatch(raw_id):
            continue
        live.append(
            {
                "id": raw_id,
                "name": str(raw.get("effective_name") or raw.get("display_name") or "?"),
                "audio_only": bool(raw.get("audio_only")),
                "thumbnail_url": str(raw.get("thumbnail_url") or ""),
                "watch_url": str(raw.get("watch_url") or ""),
            }
        )
    observed_at = source.get("observed_at")
    return {
        "live": live,
        "source_status": status if status in SOURCE_STATES else "unavailable",
        "observed_at": observed_at if isinstance(observed_at, str) else None,
        "age_seconds": _age(source),
    }


class StreamsClient(IntegrationClient[StreamsData]):
    kind = Integration.Kind.STREAMS

    def reports_stale(self, data: StreamsData) -> bool:
        return data["source_status"] != "fresh"

    def observation_age(self, snapshot: Snapshot[StreamsData], now: datetime) -> float | None:
        data = snapshot["data"]
        if data["source_status"] not in ("fresh", "stale"):
            return None
        age = _age(data)
        if age is None and (
            data["source_status"] != "fresh" or data.get("age_seconds") is not None
        ):
            return None
        # The clocks can differ. Count elapsed time locally after the upstream observation.
        elapsed = max(0.0, (now - snapshot["fetched_at"]).total_seconds())
        effective = (age or 0.0) + elapsed
        return effective if effective <= settings.SIGNAGE_STREAMS_RETAIN_SECONDS else None

    def unavailable(self, data: StreamsData) -> StreamsData:
        return {**data, "live": [], "source_status": "unavailable"}

    def _request(self, budget: Budget) -> StreamsData:
        return parse_streams(self.get_json("/streams/", budget))

    def thumbnail_source(self, stream_id: str) -> str | None:
        # The same channels as on the screen: retained ones keep their pictures.
        result = self.fetch()
        for channel in (result.data or {}).get("live", []):
            if channel["id"] == stream_id:
                return channel["thumbnail_url"] or None
        return None

    def thumbnail_target(self, url: str) -> str:
        """Where a thumbnail is fetched from: its normalized path on the address Streams was
        configured with. Path traversal and admin/API paths are rejected, and thumbnail fetches
        never carry upstream credentials."""
        assert self.config is not None
        base, wanted = urlsplit(self.config.base_url), urlsplit(url)
        if wanted.scheme not in ("", "http", "https") or not wanted.path.startswith("/"):
            raise ValueError(f"not a thumbnail address: {url}")
        segments = wanted.path.split("/")
        if ".." in segments or "\\" in wanted.path:
            raise ValueError(f"not a thumbnail address: {url}")
        normalized = posixpath.normpath(wanted.path)
        if wanted.path.endswith("/") and not normalized.endswith("/"):
            normalized += "/"
        if any(
            normalized == prefix.rstrip("/") or normalized.startswith(prefix)
            for prefix in FORBIDDEN_THUMBNAIL_PREFIXES
        ):
            raise ValueError(f"not a thumbnail address: {url}")
        query = f"?{wanted.query}" if wanted.query else ""
        return f"{base.scheme}://{base.netloc}{normalized}{query}"

    def fetch_bytes(self, url: str, budget: Budget | None = None) -> tuple[bytes, str]:
        """Fetch a public thumbnail without forwarding upstream auth headers, following
        redirects only as far as they stay on Streams within one operation's time."""
        budget = budget or self.budget()
        target = self.thumbnail_target(url)
        with self.client(authenticated=False) as client:
            for _ in range(MAX_REDIRECTS + 1):
                answer, body = self.receive(
                    client,
                    target,
                    budget,
                    max_bytes=settings.SIGNAGE_THUMBNAIL_MAX_BYTES,
                    headers={"Accept": "image/*"},
                    # The answer is passed on from this origin, so it has to be a picture.
                    accept=("a picture", lambda kind: kind.startswith("image/")),
                    follow=True,
                )
                if not answer.is_redirect:
                    return body, media_type(answer)
                target = self.thumbnail_target(answer.headers.get("location", ""))
        raise ValueError(f"the thumbnail redirects more than {MAX_REDIRECTS} times")
