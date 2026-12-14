"""Validation rules for content/*.yaml using Pydantic v2 schemas. Pure Python (no Django
imports), so scripts/render_content.py can use them without the application installed."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

BANNED_GLYPHS = {
    chr(0x2013): "en dash",
    chr(0x2014): "em dash",
    chr(0x2026): "ellipsis character",
    chr(0x2018): "curly quote",
    chr(0x2019): "curly quote",
    chr(0x201C): "curly quote",
    chr(0x201D): "curly quote",
    chr(0x00A0): "non-breaking space",
}

# The data each layout draws. The text layouts show what the slide says and nothing live;
# each of the others shows one kind of live data, which another source would not have.
LAYOUT_SOURCES = {
    "hero": "static",
    "list": "static",
    "split": "static",
    "qr": "static",
    "credentials": "static",
    "now_next": "live:schedule",
    "schedule": "live:schedule",
    "servers": "live:projectile",
    "tournament": "live:bracket",
    "streams": "live:streams",
    "countdown": "live:clock",
}
LAYOUTS = set(LAYOUT_SOURCES)
SOURCES = set(LAYOUT_SOURCES.values())
LANGS = ("hu", "en")
MAX_ITEMS = 6
MAX_SPLIT_ITEMS = 4
MAX_ANNOUNCEMENT_CHARS = 300

# A placeholder is a lowercase name in braces, such as {wifi_ssid} or {team1}. Any other
# brace is ordinary text.
PLACEHOLDER_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
# The names the event has a value for, which is what a slide may use.
EVENT_PLACEHOLDERS = (
    "wifi_ssid",
    "wifi_password",
    "wifi_note",
    "venue_name",
    "venue_address",
    "starts_at_time",
    "starts_at_date",
    "assembly_point",
    "email",
)
TIME_RE = re.compile(r"([01]?\d|2[0-3]):[0-5]\d")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SCHEDULE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")


class LintError(Exception):
    pass


def source_problem(layout: object, source: object) -> str | None:
    """Why a slide can't show `source` in `layout`, or None when it can."""
    wanted = LAYOUT_SOURCES.get(str(layout))
    if wanted is None or source == wanted:
        return None
    return f"the {layout} layout shows {wanted} data, not {source}"


def item_limits(layout: object) -> tuple[set[int], int]:
    """The columns a layout shows items in, and how many items it shows in each. The split
    layout has two columns; the others show one list, in column 1."""
    return ({1, 2}, MAX_SPLIT_ITEMS) if layout == "split" else ({1}, MAX_ITEMS)


def unknown_placeholders(text: object) -> list[str]:
    """The {names} in a text that the event has no value for."""
    if not isinstance(text, str):
        return []
    return sorted(set(PLACEHOLDER_RE.findall(text)) - set(EVENT_PLACEHOLDERS))


def lint_text(text: str, where: str) -> None:
    for lineno, line in enumerate(text.splitlines(), start=1):
        for glyph, label in BANNED_GLYPHS.items():
            if glyph in line:
                raise LintError(f"{where}:{lineno}: {label} found")


def _check_quoted_time(value: Any) -> str:
    if not isinstance(value, str) or not TIME_RE.fullmatch(value):
        raise ValueError(f'expected a quoted time such as "10:00", found {value!r}')
    return value


def _check_day_offset(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 7:
        raise ValueError(f"day_offset must be a whole number of days (0 to 7), found {value!r}")
    return value


def _check_placeholders(text: str, lang: str) -> None:
    if unknown := unknown_placeholders(text):
        names = ", ".join(f"{{{name}}}" for name in unknown)
        raise ValueError(
            f"{lang}: unknown placeholder {names}; "
            f"the event provides {', '.join(EVENT_PLACEHOLDERS)}"
        )


def _format_validation_error(prefix: str, error: ValidationError) -> str:
    first = error.errors()[0]
    loc = ".".join(str(part) for part in first["loc"])
    msg = first["msg"]
    if msg.startswith("Value error, "):
        msg = msg.removeprefix("Value error, ")
    err_type = first["type"]
    if err_type == "list_type":
        msg = "expected a list"
    elif err_type in ("dict_type", "model_type", "model_attributes_type"):
        msg = "expected a mapping"
    where = f"{prefix}:{loc}" if loc else prefix
    return f"{where}: {msg}"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class BilingualText(_StrictModel):
    hu: Any = None
    en: Any = None

    @model_validator(mode="after")
    def _both_non_empty(self) -> BilingualText:
        for lang in LANGS:
            value = getattr(self, lang)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"missing or empty '{lang}'")
        return self


class SlideText(BilingualText):
    @model_validator(mode="after")
    def _known_placeholders(self) -> SlideText:
        for lang in LANGS:
            _check_placeholders(getattr(self, lang), lang)
        return self


class SlideItemSchema(SlideText):
    icon: str = ""


class SlideColumnSchema(_StrictModel):
    title: SlideText
    items: list[SlideItemSchema] = Field(default_factory=list)

    @field_validator("items")
    @classmethod
    def _limit_items(cls, value: list[SlideItemSchema]) -> list[SlideItemSchema]:
        if len(value) > MAX_SPLIT_ITEMS:
            raise ValueError(f"at most {MAX_SPLIT_ITEMS} items are shown in one column")
        return value


class SlideLinkSchema(_StrictModel):
    url: str
    label: SlideText | None = None
    qr: bool = False

    @field_validator("url")
    @classmethod
    def _non_empty_url(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("link url must not be empty")
        return value


class SlideDefaultsSchema(_StrictModel):
    duration_seconds: int = Field(default=15, ge=5, le=120)
    priority: int = Field(default=50, ge=0, le=100)
    bilingual_mode: Literal["alternate", "stacked"] = "stacked"


class SlideSchema(_StrictModel):
    id: str
    layout: str
    source: str = "static"
    phases: Any = None
    duration_seconds: int | None = Field(default=None, ge=5, le=120)
    priority: int | None = Field(default=None, ge=0, le=100)
    bilingual_mode: Literal["alternate", "stacked"] = "stacked"
    kicker: SlideText | None = None
    title: SlideText
    body: SlideText | None = None
    footer: SlideText | None = None
    empty: SlideText | None = None
    items: list[SlideItemSchema] = Field(default_factory=list)
    columns: list[SlideColumnSchema] = Field(default_factory=list)
    columns_labels: dict[str, BilingualText] = Field(default_factory=dict)
    sections: dict[str, BilingualText] = Field(default_factory=dict)
    link: SlideLinkSchema | None = None

    @field_validator("id")
    @classmethod
    def _non_empty_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("slide id missing")
        return value

    @field_validator("layout")
    @classmethod
    def _known_layout(cls, value: str) -> str:
        if value not in LAYOUTS:
            raise ValueError(f"unknown layout {value!r}")
        return value

    @field_validator("source")
    @classmethod
    def _known_source(cls, value: str) -> str:
        if value not in SOURCES:
            raise ValueError(f"unknown source {value!r}")
        return value

    @field_validator("items")
    @classmethod
    def _max_items(cls, value: list[SlideItemSchema]) -> list[SlideItemSchema]:
        if len(value) > MAX_ITEMS:
            raise ValueError(f"at most {MAX_ITEMS} items are shown on one slide")
        return value

    @model_validator(mode="after")
    def _check_layout_rules(self) -> SlideSchema:
        if problem := source_problem(self.layout, self.source):
            raise ValueError(problem)
        if self.phases != "all" and (
            not isinstance(self.phases, list)
            or not self.phases
            or not all(isinstance(p, str) for p in self.phases)
        ):
            raise ValueError("phases must be 'all' or a non-empty list")
        split = self.layout == "split"
        if split and self.items:
            raise ValueError("a split slide lists its items under its two columns")
        if split and len(self.columns) != 2:
            raise ValueError("split layout needs exactly two columns")
        if not split and self.columns:
            raise ValueError("only the split layout shows columns")
        return self


class SlidesFileSchema(_StrictModel):
    defaults: SlideDefaultsSchema = Field(default_factory=SlideDefaultsSchema)
    slides: list[SlideSchema] = Field(default_factory=list)


class ScheduleEntrySchema(_StrictModel):
    key: str
    time: Any
    day_offset: Any = 0
    type: Literal["play", "break", "highlight"]
    game: str = ""
    label: str = ""
    title: BilingualText
    note: BilingualText | None = None

    @field_validator("key")
    @classmethod
    def _slug_key(cls, value: str) -> str:
        if not SCHEDULE_KEY_RE.fullmatch(value):
            raise ValueError(f"key missing or not a lowercase slug: {value!r}")
        return value

    @field_validator("time")
    @classmethod
    def _quoted_time(cls, value: Any) -> str:
        return _check_quoted_time(value)

    @field_validator("day_offset")
    @classmethod
    def _valid_offset(cls, value: Any) -> int:
        return _check_day_offset(value)


class ScheduleFileSchema(_StrictModel):
    entries: list[ScheduleEntrySchema] = Field(default_factory=list)


class AnnouncementTemplateSchema(_StrictModel):
    key: str
    level: Literal["info", "warning", "urgent"]
    takeover: bool = False
    text: BilingualText

    @field_validator("key")
    @classmethod
    def _non_empty_key(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("every template needs a key")
        return value

    @model_validator(mode="after")
    def _text_fits_column(self) -> AnnouncementTemplateSchema:
        for lang in LANGS:
            if len(getattr(self.text, lang)) > MAX_ANNOUNCEMENT_CHARS:
                raise ValueError(f"text.{lang}: at most {MAX_ANNOUNCEMENT_CHARS} characters")
        return self


class AnnouncementsFileSchema(_StrictModel):
    templates: list[AnnouncementTemplateSchema] = Field(default_factory=list)


class PhaseSchema(_StrictModel):
    key: str
    starts: Any
    day_offset: Any = 0
    hu: Any = None
    en: Any = None

    @field_validator("key")
    @classmethod
    def _non_empty_key(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("every phase needs a key")
        return value

    @field_validator("starts")
    @classmethod
    def _quoted_start(cls, value: Any) -> str:
        return _check_quoted_time(value)

    @field_validator("day_offset")
    @classmethod
    def _valid_offset(cls, value: Any) -> int:
        return _check_day_offset(value)

    @model_validator(mode="after")
    def _bilingual_names(self) -> PhaseSchema:
        BilingualText(hu=self.hu, en=self.en)
        return self


class TransitStopSchema(_StrictModel):
    mode: str
    stop: str
    distance_m: int = Field(ge=0)
    lines: list[str] = Field(default_factory=list)
    night_lines: list[str] = Field(default_factory=list)


class EventDetailsSchema(_StrictModel):
    name: str | None = None
    tagline: str = ""
    starts_at: str | None = None
    ends_at: str | None = None
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                ZoneInfo(value)
            except (KeyError, ValueError) as error:
                raise ValueError(f"unknown IANA time zone {value!r}") from error
        return value

    @model_validator(mode="after")
    def _ends_after_start(self) -> EventDetailsSchema:
        if self.starts_at is not None or self.ends_at is not None:
            if not self.starts_at or not self.ends_at:
                raise ValueError("starts_at and ends_at must both be set")
            try:
                start = datetime.fromisoformat(self.starts_at)
                end = datetime.fromisoformat(self.ends_at)
            except ValueError as error:
                raise ValueError(f"invalid ISO datetime: {error}") from error
            if start.tzinfo is None or end.tzinfo is None:
                raise ValueError("starts_at and ends_at must include a timezone offset")
            if end <= start:
                raise ValueError("ends_at must be after starts_at")
        return self


class VenueSchema(_StrictModel):
    name: str = ""
    address: str = ""
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    transit: list[TransitStopSchema] = Field(default_factory=list)


class EventFileSchema(_StrictModel):
    phases: list[PhaseSchema]
    event: EventDetailsSchema
    venue: VenueSchema
    wifi: dict[str, Any]
    links: dict[str, str]
    organizers: list[Annotated[str, Field(min_length=1)]] = Field(default_factory=list)


class GameColorSchema(_StrictModel):
    bg: str = "#777777"
    text: str = "#000000"

    @field_validator("bg", "text")
    @classmethod
    def _hex_color(cls, value: str) -> str:
        if not HEX_COLOR_RE.fullmatch(value):
            raise ValueError(f"expected a six digit hex colour like #aa0000, found {value!r}")
        return value


class GameSchema(_StrictModel):
    slug: str
    name: str
    short: str = ""
    hosted: bool = False
    tournament: bool = False
    projectile_keys: list[str] = Field(default_factory=list)
    color: GameColorSchema = Field(default_factory=GameColorSchema)

    @field_validator("slug")
    @classmethod
    def _non_empty_slug(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("slug missing")
        return value

    @field_validator("name")
    @classmethod
    def _non_empty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name is required")
        return value


class GamesFileSchema(_StrictModel):
    games: list[GameSchema] = Field(default_factory=list)


def _validate[M: BaseModel](schema: type[M], data: object, prefix: str) -> M:
    if not isinstance(data, dict):
        raise LintError(f"{prefix}: expected a mapping")
    try:
        return schema.model_validate(data)
    except ValidationError as error:
        raise LintError(_format_validation_error(prefix, error)) from error


def lint_slides(slides: dict, phases: Iterable[str]) -> None:
    phase_keys = set(phases)
    parsed = _validate(SlidesFileSchema, slides, "slides.yaml")
    seen: set[str] = set()
    for slide in parsed.slides:
        if slide.id in seen:
            raise LintError(f"slides.yaml: duplicated slide id {slide.id!r}")
        seen.add(slide.id)
        if slide.phases != "all":
            unknown = set(slide.phases) - phase_keys
            if unknown:
                raise LintError(f"slides.yaml:{slide.id}: unknown phases {sorted(unknown)}")


def lint_schedule(schedule: dict, games: Iterable[str]) -> None:
    game_slugs = set(games)
    parsed = _validate(ScheduleFileSchema, schedule, "schedule.yaml")
    keys: set[str] = set()
    previous: tuple[int, str] | None = None
    for index, entry in enumerate(parsed.entries):
        where = f"schedule.yaml:entries[{index}]"
        if entry.key in keys:
            raise LintError(f"{where}: duplicated key {entry.key!r}")
        keys.add(entry.key)
        if entry.game and entry.game not in game_slugs:
            raise LintError(f"{where}: unknown game slug {entry.game!r}")
        hours, minutes = entry.time.split(":")
        # Zero-padded, so that the comparison below reads 9:00 as earlier than 10:00.
        moment = (entry.day_offset, f"{int(hours):02d}:{minutes}")
        if previous is not None and moment < previous:
            raise LintError(
                f"{where}: {entry.time} on day {moment[0]} is before the entry above it; "
                "a slot after midnight needs day_offset: 1"
            )
        previous = moment


def lint_announcements(announcements: dict) -> None:
    parsed = _validate(AnnouncementsFileSchema, announcements, "announcements.yaml")
    seen: set[str] = set()
    for template in parsed.templates:
        if template.key in seen:
            raise LintError(f"announcements.yaml: duplicated key {template.key!r}")
        seen.add(template.key)


def lint_event(event: dict) -> None:
    if not isinstance(event, dict):
        raise LintError("event.yaml: expected a mapping")
    for key in ("event", "venue", "wifi", "links", "phases"):
        if key not in event:
            raise LintError(f"event.yaml: missing top-level key {key!r}")
    parsed = _validate(EventFileSchema, event, "event.yaml")
    seen: set[str] = set()
    for phase in parsed.phases:
        if phase.key in seen:
            raise LintError(f"event.yaml: duplicated phase key {phase.key!r}")
        seen.add(phase.key)


def lint_games(games: dict) -> None:
    parsed = _validate(GamesFileSchema, games, "games.yaml")
    seen: set[str] = set()
    for game in parsed.games:
        if game.slug in seen:
            raise LintError(f"games.yaml: duplicated slug {game.slug!r}")
        seen.add(game.slug)


def lint_all(event: dict, slides: dict, schedule: dict, games: dict, announcements: dict) -> None:
    lint_event(event)
    lint_games(games)
    lint_slides(slides, (phase["key"] for phase in event["phases"]))
    lint_schedule(schedule, (game["slug"] for game in games["games"]))
    lint_announcements(announcements)
