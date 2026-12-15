"""Exercise the production cache on a temporary volume, independent of the dev cache."""

import pickle
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from diskcache_community.core import MODE_PICKLE
from django.core.cache import caches


@pytest.fixture
def shared_cache(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("DJANGO_SECRET_KEY", "test-only")
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "localhost")
    from config.settings.production import CACHES

    backend = {**CACHES["default"], "LOCATION": str(tmp_path)}
    settings.CACHES = {"default": backend, "other": backend}
    yield caches["default"]
    caches.close_all()


def test_workers_share_locks_and_keep_snapshots_and_thumbnails_after_reopening(shared_cache):
    snapshot = {"data": {"live": ["Stage 1"]}, "fetched_at": datetime.now(UTC)}
    thumbnail = (b"\xff\xd8\x00\xfe", "image/jpeg")
    shared_cache.set("streams:last", snapshot)
    shared_cache.set("thumbnail:last", thumbnail)
    shared_cache.set("bundle", {"passes": [{"title": "Játék"}]}, 1.5)
    assert shared_cache.add("lock", "first", 30)
    other = caches["other"]
    assert not other.add("lock", "second", 30)
    assert other.get("lock") == "first"
    assert other.get("bundle") == {"passes": [{"title": "Játék"}]}
    caches.close_all()
    assert other.get("streams:last") == snapshot
    assert other.get("thumbnail:last") == thumbnail


def test_pickled_cache_entry_is_a_miss_and_can_be_refreshed(shared_cache, tmp_path):
    shared_cache.set("bundle", {"passes": []})
    # A writer on the volume can change the serialization mode as well as the bytes.
    for path in tmp_path.glob("*/cache.db"):
        with closing(sqlite3.connect(path, autocommit=True)) as db:
            db.execute(
                "UPDATE Cache SET mode = ?, value = ?",
                (MODE_PICKLE, pickle.dumps({"passes": ["untrusted"]})),
            )
    with patch("pickle.load") as load:
        assert shared_cache.get("bundle") is None
        load.assert_not_called()
    assert shared_cache.add("bundle", {"passes": ["fresh"]})
    assert shared_cache.get("bundle") == {"passes": ["fresh"]}
