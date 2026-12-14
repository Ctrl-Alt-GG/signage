"""Import content/*.yaml into the database. Idempotent: existing rows are matched by
their key (slide id, schedule key, game slug, phase key, template key) and only updated
while they still carry the seed origin, or when `overwrite` is requested.

The import runs on every start of the stack, so it has to leave an organizer's decisions
alone. A row edited in the admin keeps its values. A row deleted in the admin stays
deleted. With `prune`, a row that came from the YAML and is no longer in it is removed;
rows created or edited in the admin never are.
"""

from __future__ import annotations

from collections import Counter
from copy import copy
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path

from django.db import transaction
from django.utils.dateparse import parse_datetime

from signage.concurrency import locked
from signage.content import lint
from signage.content.safe_yaml import load_yaml
from signage.models import (
    LANGS,
    AnnouncementTemplate,
    DisplaySettings,
    Event,
    Game,
    Origin,
    Phase,
    RemovedSeed,
    ScheduleEntry,
    Slide,
    SlideItem,
)

FILES = {
    "event": "event.yaml",
    "games": "games.yaml",
    "schedule": "schedule.yaml",
    "slides": "slides.yaml",
    "announcements": "announcements.yaml",
}


@dataclass
class Report:
    created: int = 0
    updated: int = 0
    removed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def merge(self, other: Report) -> None:
        self.created += other.created
        self.updated += other.updated
        self.removed.extend(other.removed)
        self.skipped.extend(other.skipped)
        self.warnings.extend(other.warnings)

    def summary(self) -> str:
        text = f"{self.created} created, {self.updated} updated"
        if self.removed:
            text += f", {len(self.removed)} removed (no longer in the YAML)"
        if self.skipped:
            text += f", {len(self.skipped)} skipped (edited or deleted in the admin)"
        return text


def read_yaml(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    lint.lint_text(text, str(path))
    data = load_yaml(text) or {}
    if not isinstance(data, dict):
        raise lint.LintError(f"{path}: top level must be a mapping")
    return data


def read_content_dir(directory: Path) -> dict[str, dict]:
    data = {key: read_yaml(directory / name) for key, name in FILES.items()}
    lint.lint_all(
        data["event"], data["slides"], data["schedule"], data["games"], data["announcements"]
    )
    return data


def _parse_time(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def _aware(value: str) -> datetime:
    parsed = parse_datetime(value)
    if parsed is None or parsed.tzinfo is None:
        raise lint.LintError(f"event.yaml: {value!r} is not an ISO datetime with an offset")
    return parsed


def _coordinate(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value)).quantize(Decimal("0.0000001"))


def _bilingual(data: dict, key: str) -> dict[str, str]:
    value = data.get(key) or {}
    return {lang: value.get(lang, "") for lang in LANGS}


def _was_removed(model, key: str, report: Report, label: str, *, overwrite: bool) -> bool:
    """Whether an organizer deleted this row, which a plain import respects. An import
    that overwrites brings the row back and forgets the deletion."""
    if key not in RemovedSeed.keys_for(model):
        return False
    if overwrite:
        RemovedSeed.forget(model, key)
        return False
    report.skipped.append(f"{label} (deleted in the admin)")
    return True


def _locked_rows(model, keys: set[str], *, prune: bool):
    """Lock in the same order as an admin list save, independent of file or screen order."""
    rows = model.objects.order_by("pk").select_for_update()
    if not prune:
        rows = rows.filter(**{f"{model.seed_key_field}__in": keys})
    if model is Slide:
        rows = rows.prefetch_related("phases", "items")
    return {row.seed_key: row for row in rows}


def _changed_fields(row, before) -> list[str]:
    return [
        field.name
        for field in row._meta.concrete_fields
        if field.value_from_object(row) != field.value_from_object(before)
    ]


def _seed_row(model, rows, report: Report, label: str, key: str, values: dict, *, overwrite: bool):
    """Only eligible parents allow child edits. Validate a copy even when nothing changes."""
    existing = rows.get(key)
    if existing is not None and existing.origin == Origin.ADMIN and not overwrite:
        report.skipped.append(label)
        return None, False
    if existing is None and _was_removed(model, key, report, label, overwrite=overwrite):
        return None, False
    row = copy(existing) if existing else model(**{model.seed_key_field: key})
    for attr, value in values.items():
        setattr(row, attr, value)
    row.origin = Origin.SEED
    row.full_clean()
    if existing is None:
        row.save()
        report.created += 1
    elif changed := _changed_fields(row, existing):
        row.save(update_fields=[*changed, "updated_at", "version"])
        report.updated += 1
    else:
        return row, False
    return row, True


def _prune(model, report: Report, label: str, keys: set[str], *, prune: bool) -> None:
    """Remove the rows that came from the YAML and have left it. The YAML is what such a
    row is; one that an organizer created or edited is theirs and stays."""
    if not prune:
        return
    field_name = model.seed_key_field
    gone = model.objects.filter(origin=Origin.SEED).exclude(**{f"{field_name}__in": keys})
    for row in gone:
        report.removed.append(f"{label} {row.seed_key}")
    if gone:
        gone.delete()


@transaction.atomic
def load_event(data: dict, *, overwrite: bool = False, prune: bool = False) -> Report:
    report = Report()
    is_new = not Event.objects.exists()
    event = locked(Event.objects.filter(pk=Event.get_solo().pk))
    assert event is not None
    if event.origin != Origin.ADMIN or overwrite:
        original = event
        event = copy(event)
        ev, venue, wifi = data["event"], data["venue"], data["wifi"]
        event.name = ev["name"]
        event.tagline = ev.get("tagline", "")
        event.starts_at = _aware(ev["starts_at"])
        event.ends_at = _aware(ev["ends_at"])
        event.timezone = ev.get("timezone", "Europe/Budapest")
        event.venue_name = venue["name"]
        event.venue_address = venue["address"]
        event.venue_lat = _coordinate(venue.get("lat"))
        event.venue_lng = _coordinate(venue.get("lng"))
        for key in ("entrance_note", "parking", "assembly_point"):
            for lang, text in _bilingual(venue, key).items():
                setattr(event, f"{key}_{lang}", text)
        event.wifi_ssid = wifi.get("ssid", "")
        event.wifi_password = wifi.get("password", "")
        event.wifi_security = wifi.get("security", "WPA")
        for lang, text in _bilingual(wifi, "note").items():
            setattr(event, f"wifi_note_{lang}", text)
        event.links = dict(data.get("links", {}))
        event.email = data.get("links", {}).get("email", "")
        event.organizers = list(data.get("organizers", []))
        event.origin = Origin.SEED
        event.full_clean()
        changed = _changed_fields(event, original)
        if changed:
            event.save(update_fields=[*changed, "version"])
        report.created += int(is_new)
        report.updated += int(bool(changed) and not is_new)
    else:
        report.skipped.append("event (use --overwrite to replace the admin values)")

    keys = {phase["key"] for phase in data["phases"]}
    rows = _locked_rows(Phase, keys, prune=prune)
    for order, phase in enumerate(data["phases"]):
        _seed_row(
            Phase,
            rows,
            report,
            f"phase {phase['key']}",
            phase["key"],
            {
                "name_hu": phase["hu"],
                "name_en": phase["en"],
                "starts": _parse_time(phase["starts"]),
                "day_offset": int(phase.get("day_offset", 0)),
                "order": order,
            },
            overwrite=overwrite,
        )
    _prune(Phase, report, "phase", keys, prune=prune)
    event.refresh_from_db()
    if event.current_phase is None:
        event.current_phase = Phase.objects.order_by("order").first()
        if event.current_phase:
            event.save(update_fields=["current_phase", "version"])
    DisplaySettings.get_solo()
    return report


@transaction.atomic
def load_games(data: dict, *, overwrite: bool = False, prune: bool = False) -> Report:
    report = Report()
    keys = {game["slug"] for game in data["games"]}
    rows = _locked_rows(Game, keys, prune=prune)
    for game in data["games"]:
        color = game.get("color") or {}
        _seed_row(
            Game,
            rows,
            report,
            f"game {game['slug']}",
            game["slug"],
            {
                "name": game["name"],
                "short": game.get("short") or game["name"],
                "hosted": bool(game.get("hosted", False)),
                "tournament": bool(game.get("tournament", False)),
                "projectile_keys": list(game.get("projectile_keys", [])),
                "color_bg": color.get("bg", "#777777"),
                "color_text": color.get("text", "#000000"),
            },
            overwrite=overwrite,
        )
    _prune(Game, report, "game", keys, prune=prune)
    return report


@transaction.atomic
def load_schedule(data: dict, *, overwrite: bool = False, prune: bool = False) -> Report:
    report = Report()
    games = {g.slug: g for g in Game.objects.all()}
    keys = {entry["key"] for entry in data["entries"]}
    rows = _locked_rows(ScheduleEntry, keys, prune=prune)
    for order, entry in enumerate(data["entries"]):
        title = _bilingual(entry, "title")
        note = _bilingual(entry, "note")
        _seed_row(
            ScheduleEntry,
            rows,
            report,
            f"schedule {entry['key']}",
            entry["key"],
            {
                "time": _parse_time(entry["time"]),
                "day_offset": int(entry.get("day_offset", 0)),
                "type": entry["type"],
                "game": games.get(entry.get("game") or ""),
                "label": entry.get("label") or "",
                "title_hu": title["hu"],
                "title_en": title["en"],
                "note_hu": note["hu"],
                "note_en": note["en"],
                "order": order,
            },
            overwrite=overwrite,
        )
    _prune(ScheduleEntry, report, "schedule", keys, prune=prune)
    return report


def _slide_defaults(data: dict, defaults: dict, order: int) -> dict:
    values: dict = {
        "layout": data["layout"],
        "source": data.get("source", "static"),
        "all_phases": data.get("phases") == "all",
        "duration_seconds": int(data.get("duration_seconds", defaults.get("duration_seconds", 15))),
        "bilingual_mode": data.get("bilingual_mode", defaults.get("bilingual_mode", "stacked")),
        "priority": int(data.get("priority", defaults.get("priority", 50))),
        "order": order,
        "notes": (data.get("notes") or "").strip(),
        "labels": {},
    }
    for key in ("kicker", "title", "body", "footer", "empty"):
        for lang, text in _bilingual(data, key).items():
            values[f"{key}_{lang}"] = text
    columns = data.get("columns", [])
    for index in (1, 2):
        column = columns[index - 1] if len(columns) >= index else {}
        for lang, text in _bilingual(column, "title").items():
            values[f"column{index}_title_{lang}"] = text
    for group in ("columns_labels", "sections"):
        for key, value in (data.get(group) or {}).items():
            values["labels"][key] = {lang: value[lang] for lang in LANGS}
    link = data.get("link") or {}
    values["link_url"] = link.get("url", "")
    values["link_qr"] = bool(link.get("qr", False))
    for lang, text in _bilingual(link, "label").items():
        values[f"link_label_{lang}"] = text
    return values


def _slide_items(slide: Slide, data: dict) -> list[SlideItem]:
    groups = [(1, data), *enumerate(data.get("columns", [])[:2], start=1)]
    rows = [
        SlideItem(
            slide=slide,
            column=column,
            order=order,
            text_hu=item["hu"],
            text_en=item["en"],
            icon=item.get("icon", ""),
        )
        for column, group in groups
        for order, item in enumerate(group.get("items", []))
    ]
    for row in rows:
        row.full_clean(exclude=["slide"])
    # As the admin checks it (lint.item_limits), whatever called the loader.
    columns, maximum = lint.item_limits(slide.layout)
    counts = Counter(row.column for row in rows)
    if set(counts) - columns or any(count > maximum for count in counts.values()):
        raise lint.LintError(f"slide {slide.key}: its items don't fit the {slide.layout} layout")
    return rows


def _item_values(items):
    return [(i.column, i.order, i.text_hu, i.text_en, i.icon) for i in items]


@transaction.atomic
def load_slides(data: dict, *, overwrite: bool = False, prune: bool = False) -> Report:
    report = Report()
    defaults = data.get("defaults", {})
    phases = {p.key: p for p in Phase.objects.all()}
    keys = {slide["id"] for slide in data["slides"]}
    rows = _locked_rows(Slide, keys, prune=prune)
    for order, slide_data in enumerate(data["slides"]):
        key = slide_data["id"]
        slide, saved = _seed_row(
            Slide,
            rows,
            report,
            f"slide {key}",
            key,
            _slide_defaults(slide_data, defaults, order),
            overwrite=overwrite,
        )
        if slide is None:
            continue
        wanted = set() if slide.all_phases else set(slide_data["phases"])
        if missing := wanted - phases.keys():
            report.warnings.append(
                f"slide {key}: phases deleted in the admin are omitted: "
                f"{', '.join(sorted(missing))}"
            )
        wanted &= phases.keys()
        items = _slide_items(slide, slide_data)
        change_phases = wanted != ({p.key for p in slide.phases.all()} if key in rows else set())
        change_items = _item_values(items) != (
            _item_values(slide.items.all()) if key in rows else []
        )
        if not saved and (change_items or change_phases):
            # Bump the parent slide's revision when only its items or phases changed.
            slide.save(update_fields=["updated_at", "version"])
            report.updated += 1
        if change_phases:
            slide.phases.set([phases[k] for k in sorted(wanted)])
        if change_items:
            if key in rows:
                slide.items.all().delete()
            SlideItem.objects.bulk_create(items)
    _prune(Slide, report, "slide", keys, prune=prune)
    return report


@transaction.atomic
def load_announcements(data: dict, *, overwrite: bool = False, prune: bool = False) -> Report:
    report = Report()
    keys = {template["key"] for template in data["templates"]}
    rows = _locked_rows(AnnouncementTemplate, keys, prune=prune)
    for template in data["templates"]:
        text = _bilingual(template, "text")
        _seed_row(
            AnnouncementTemplate,
            rows,
            report,
            f"template {template['key']}",
            template["key"],
            {
                "level": template["level"],
                "takeover": bool(template.get("takeover", False)),
                "text_hu": text["hu"],
                "text_en": text["en"],
            },
            overwrite=overwrite,
        )
    _prune(AnnouncementTemplate, report, "template", keys, prune=prune)
    return report


LOADERS = {
    "event": load_event,
    "games": load_games,
    "schedule": load_schedule,
    "slides": load_slides,
    "announcements": load_announcements,
}


@transaction.atomic
def load_all(
    directory: Path,
    *,
    only: set[str] | None = None,
    overwrite: bool = False,
    prune: bool = True,
) -> Report:
    """Load the content directory, which is the whole of the seeded content: what has left
    its files is removed from the database unless `prune` is turned off."""
    data = read_content_dir(directory)
    wanted = only or set(FILES)
    report = Report()
    # In this order: the schedule refers to games, and slides to phases.
    for name, loader in LOADERS.items():
        if name in wanted:
            report.merge(loader(data[name], overwrite=overwrite, prune=prune))
    return report
