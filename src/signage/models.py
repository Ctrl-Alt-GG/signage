"""Content and configuration models. Everything an organizer touches lives here and is
edited through the Django admin; `manage.py loadcontent` only seeds it from content/*.yaml."""

from __future__ import annotations

import hashlib
import ipaddress
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from concurrency.fields import AutoIncVersionField
from defusedxml import DefusedXmlException
from defusedxml import ElementTree as DefusedET
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models, transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from solo.models import SingletonModel

from signage.content import lint
from signage.content.lint import EVENT_PLACEHOLDERS, PLACEHOLDER_RE, unknown_placeholders

LANGS = ("hu", "en")
HEX_COLOR = RegexValidator(r"^#[0-9a-fA-F]{6}$", _("Use a six digit hex colour like #aa0000."))
# Days after the event's first day, as the YAML lint allows them (lint.require_day_offset).
DAY_OFFSET = [MinValueValidator(0), MaxValueValidator(7)]


def check(name: str, condition: Q, message: str) -> models.CheckConstraint:
    """An invariant the database keeps, whoever writes: the admin, the import, a bulk update
    or a script. The forms check the same with messages on their fields, and a field with an
    error of its own isn't checked again here."""
    return models.CheckConstraint(
        condition=condition, name=f"signage_{name}", violation_error_message=message
    )


def between(field: str, low: float, high: float) -> Q:
    return Q(**{f"{field}__gte": low, f"{field}__lte": high})


def a_day_from_now():
    return timezone.now() + timedelta(days=1)


def unknown_placeholder_message(names: list[str]) -> str:
    return _("Unknown placeholder: %(names)s. The event provides: %(known)s.") % {
        "names": ", ".join(f"{{{name}}}" for name in names),
        "known": ", ".join(EVENT_PLACEHOLDERS),
    }


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Versioned(models.Model):
    """Optimistic concurrency revision incremented automatically by django-concurrency."""

    version = AutoIncVersionField()

    class Meta:
        abstract = True


class Bilingual:
    """Helpers for models with `<field>_hu` and `<field>_en` columns."""

    def text(self, field: str, lang: str) -> str:
        value = getattr(self, f"{field}_{lang}", "") or ""
        return value or getattr(self, f"{field}_hu", "") or ""

    def pair(self, field: str) -> dict[str, str]:
        return {lang: getattr(self, f"{field}_{lang}", "") or "" for lang in LANGS}


class Origin(models.TextChoices):
    SEED = "seed", _("Seeded from YAML")
    ADMIN = "admin", _("Edited in the admin")


class SeedOwned(models.Model):
    """Rows `loadcontent` creates. Once saved in the admin they carry the admin origin and a
    later import leaves them alone unless overwrite is requested."""

    origin = models.CharField(max_length=5, choices=Origin, default=Origin.SEED)
    # The field the YAML import matches a row on.
    seed_key_field = "key"

    class Meta:
        abstract = True

    @property
    def seed_key(self) -> str:
        return str(getattr(self, self.seed_key_field))


class RemovedSeed(models.Model):
    """A seeded row that an organizer deleted in the admin. The import runs on every start
    and would bring the row straight back; this remembers the decision. Deleting the entry,
    or importing with overwrite, lets the row return."""

    model = models.CharField(max_length=60)
    key = models.CharField(max_length=100)
    removed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("model", "key")
        constraints = (
            models.UniqueConstraint(fields=("model", "key"), name="signage_removedseed_unique"),
        )
        verbose_name = _("Removed seed row")

    def __str__(self) -> str:
        return f"{self.model} {self.key}"

    @classmethod
    def remember(cls, row: SeedOwned) -> None:
        cls.objects.get_or_create(model=row._meta.model_name, key=row.seed_key)

    @classmethod
    def forget(cls, model: type[SeedOwned], key: str) -> None:
        cls.objects.filter(model=model._meta.model_name, key=key).delete()

    @classmethod
    def keys_for(cls, model: type[SeedOwned]) -> set[str]:
        return set(cls.objects.filter(model=model._meta.model_name).values_list("key", flat=True))


class Phase(TimeStamped, Versioned, SeedOwned, Bilingual):
    key = models.SlugField(unique=True)
    name_hu = models.CharField(max_length=60)
    name_en = models.CharField(max_length=60)
    starts = models.TimeField(help_text=_("Local wall-clock time when this phase begins."))
    day_offset = models.SmallIntegerField(
        default=0,
        validators=DAY_OFFSET,
        help_text=_("0 on the event's first day, 1 after midnight."),
    )
    order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ("order", "day_offset", "starts")
        constraints = (
            check("phase_day_offset", between("day_offset", 0, 7), _("A day from 0 to 7.")),
        )

    def __str__(self) -> str:
        return self.key

    def boundary(self, event: Event) -> datetime:
        tz = event.tz
        first_day = event.starts_at.astimezone(tz).date()
        local = datetime.combine(first_day + timedelta(days=self.day_offset), self.starts)
        return local.replace(tzinfo=tz)


class Event(Versioned, SingletonModel, Bilingual):
    class PhaseMode(models.TextChoices):
        MANUAL = "manual", _("Manual")
        AUTO = "auto", _("From the clock")

    name = models.CharField(max_length=100, default="Ctrl-Alt-GG")
    tagline = models.CharField(max_length=100, blank=True, default="GL&HF, IRL.")
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(default=a_day_from_now)
    timezone = models.CharField(max_length=60, default="Europe/Budapest")

    venue_name = models.CharField(max_length=120, blank=True)
    venue_address = models.CharField(max_length=200, blank=True)
    venue_lat = models.DecimalField(max_digits=10, decimal_places=7, null=True, blank=True)
    venue_lng = models.DecimalField(max_digits=10, decimal_places=7, null=True, blank=True)
    entrance_note_hu = models.TextField(blank=True)
    entrance_note_en = models.TextField(blank=True)
    parking_hu = models.TextField(blank=True)
    parking_en = models.TextField(blank=True)
    assembly_point_hu = models.CharField(max_length=200, blank=True)
    assembly_point_en = models.CharField(max_length=200, blank=True)

    wifi_ssid = models.CharField(max_length=64, blank=True)
    wifi_password = models.CharField(max_length=128, blank=True)
    wifi_security = models.CharField(
        max_length=6,
        choices=[("WPA", "WPA/WPA2/WPA3"), ("WEP", "WEP"), ("nopass", _("Open"))],
        default="WPA",
    )
    wifi_note_hu = models.CharField(max_length=200, blank=True)
    wifi_note_en = models.CharField(max_length=200, blank=True)

    links = models.JSONField(default=dict, blank=True, help_text=_("Mapping of key to URL."))
    email = models.EmailField(blank=True)
    organizers = models.JSONField(default=list, blank=True, help_text=_("List of names."))

    phase_mode = models.CharField(max_length=6, choices=PhaseMode, default=PhaseMode.MANUAL)
    current_phase = models.ForeignKey(
        Phase, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # As for the seeded rows: once the event is saved in the admin, the import that runs on
    # every start leaves it alone unless overwrite is requested.
    origin = models.CharField(max_length=5, choices=Origin, default=Origin.SEED)

    class Meta:
        verbose_name = _("Event")
        constraints = (
            check(
                "event_ends_after_start",
                Q(ends_at__gt=F("starts_at")),
                _("The event must end after it starts."),
            ),
        )

    def __str__(self) -> str:
        return self.name

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def clean(self) -> None:
        super().clean()
        try:
            ZoneInfo(self.timezone)
        except (KeyError, ValueError) as error:
            raise ValidationError({"timezone": _("Unknown IANA time zone.")}) from error
        if self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": _("The event must end after it starts.")})
        if not isinstance(self.links, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in self.links.items()
        ):
            raise ValidationError({"links": _("Links must map string keys to URL strings.")})
        if not isinstance(self.organizers, list):
            raise ValidationError({"organizers": _("Organizers must be a list of names.")})

    def placeholder_values(self, lang: str) -> dict[str, str]:
        """What slides and announcement templates get for the names in `EVENT_PLACEHOLDERS`."""
        local_start = self.starts_at.astimezone(self.tz)
        if lang == "hu":
            date_text = local_start.strftime("%Y. %m. %d.")
        else:
            date_text = f"{local_start.day} {local_start.strftime('%B %Y')}"
        return {
            "wifi_ssid": self.wifi_ssid,
            "wifi_password": self.wifi_password,
            "wifi_note": self.text("wifi_note", lang),
            "venue_name": self.venue_name,
            "venue_address": self.venue_address,
            "starts_at_time": local_start.strftime("%H:%M"),
            "starts_at_date": date_text,
            "assembly_point": self.text("assembly_point", lang),
            "email": self.email,
        }


FORBIDDEN_SVG_TAGS = frozenset({"script", "foreignobject", "iframe", "object", "embed", "applet"})
EXTERNAL_URL_ATTRS = frozenset({"href", "src", "action", "formaction", "poster", "data"})
CSS_EXTERNAL_URL_RE = re.compile(r"url\s*\(\s*['\"]?\s*(?:https?:|//|javascript:|vbscript:)", re.I)


def _local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1].lower()


def _validate_svg(upload) -> None:
    name = getattr(upload, "name", "") or ""
    if not name.lower().endswith(".svg"):
        raise ValidationError(_("The background must be an SVG file."))
    limit = getattr(settings, "SIGNAGE_BACKGROUND_MAX_BYTES", 2_000_000)
    raw = upload.read(limit + 1)
    upload.seek(0)
    if len(raw) > limit:
        raise ValidationError(
            _("The background SVG must be at most %(mb)s MB.") % {"mb": round(limit / 1_000_000, 1)}
        )
    try:
        root = DefusedET.fromstring(
            raw, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (DefusedXmlException, ET.ParseError, UnicodeDecodeError, ValueError) as error:
        raise ValidationError(_("The file is not a valid, safe SVG document.")) from error
    if _local_name(root.tag) != "svg":
        raise ValidationError(_("The file does not look like an SVG document."))
    for element in root.iter():
        if _local_name(element.tag) in FORBIDDEN_SVG_TAGS:
            raise ValidationError(
                _("The background SVG may not contain <%(tag)s> elements.")
                % {"tag": _local_name(element.tag)}
            )
        for attr, value in element.attrib.items():
            local_attr = _local_name(attr)
            if local_attr.startswith("on"):
                raise ValidationError(_("The background SVG may not contain event handlers."))
            lowered = value.strip().lower()
            if any(bad in lowered for bad in ("javascript:", "vbscript:", "data:text/html")):
                raise ValidationError(_("The background SVG contains an active URL."))
            if local_attr in EXTERNAL_URL_ATTRS and lowered.startswith(
                ("http://", "https://", "//")
            ):
                raise ValidationError(_("The background SVG may not load external resources."))
            if CSS_EXTERNAL_URL_RE.search(value):
                raise ValidationError(_("The background SVG may not load external resources."))


# The display scales the stage to the screen, so a stage or safe area without a size would
# scale without bound. These are far below anything a screen has, and above zero.
MIN_STAGE_SIDE = MinValueValidator(160)
MIN_SAFE_SIDE = MinValueValidator(80)


class DisplaySettings(SingletonModel):
    background = models.FileField(
        upload_to="background/",
        blank=True,
        validators=[_validate_svg],
        help_text=_("1920x1080 SVG (at most 2 MB). Leave empty to use the bundled artwork."),
    )
    default_screen_slug = models.SlugField(default="main")
    stage_width = models.PositiveSmallIntegerField(default=1920, validators=[MIN_STAGE_SIDE])
    stage_height = models.PositiveSmallIntegerField(default=1080, validators=[MIN_STAGE_SIDE])
    safe_x = models.PositiveSmallIntegerField(default=96)
    safe_y = models.PositiveSmallIntegerField(default=204)
    safe_width = models.PositiveSmallIntegerField(default=1728, validators=[MIN_SAFE_SIDE])
    safe_height = models.PositiveSmallIntegerField(default=564, validators=[MIN_SAFE_SIDE])

    class Meta:
        verbose_name = _("Display settings")
        constraints = (
            check(
                "display_stage_size",
                Q(stage_width__gte=160, stage_height__gte=160),
                _("The stage needs a size."),
            ),
            check(
                "display_safe_area_on_stage",
                Q(
                    safe_width__gte=80,
                    safe_height__gte=80,
                    safe_width__lte=F("stage_width") - F("safe_x"),
                    safe_height__lte=F("stage_height") - F("safe_y"),
                ),
                _("The safe area has to be on the stage."),
            ),
        )

    def __str__(self) -> str:
        return "Display settings"

    def clean(self) -> None:
        super().clean()
        if self.safe_x + self.safe_width > self.stage_width:
            raise ValidationError({"safe_width": _("The safe area is wider than the stage.")})
        if self.safe_y + self.safe_height > self.stage_height:
            raise ValidationError({"safe_height": _("The safe area is taller than the stage.")})

    def save(self, *args, **kwargs):
        old_name = ""
        if self.pk:
            old_name = (
                DisplaySettings.objects.filter(pk=self.pk)
                .values_list("background", flat=True)
                .first()
                or ""
            )
        super().save(*args, **kwargs)
        new_name = self.background.name if self.background else ""
        if old_name and old_name != new_name:
            storage = self.background.storage
            transaction.on_commit(lambda: storage.delete(old_name))

    @property
    def background_version(self) -> str:
        """Content hash of the active background artwork so screens refetch on any replacement."""
        if not self.background:
            return "bundled"
        try:
            with self.background.storage.open(self.background.name, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()[:16]
        except OSError:
            return "bundled"
        return digest


class Game(TimeStamped, Versioned, SeedOwned):
    seed_key_field = "slug"

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=100)
    short = models.CharField(max_length=40)
    hosted = models.BooleanField(default=False)
    tournament = models.BooleanField(default=False)
    projectile_keys = models.JSONField(
        default=list, blank=True, help_text=_("Game keys the Projectile server list uses.")
    )
    color_bg = models.CharField(max_length=7, default="#777777", validators=[HEX_COLOR])
    color_text = models.CharField(max_length=7, default="#000000", validators=[HEX_COLOR])

    class Meta:
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if not isinstance(self.projectile_keys, list) or not all(
            isinstance(k, str) for k in self.projectile_keys
        ):
            raise ValidationError({"projectile_keys": _("Must be a list of strings.")})


class ScheduleEntry(TimeStamped, Versioned, SeedOwned, Bilingual):
    class Type(models.TextChoices):
        PLAY = "play", _("Play")
        BREAK = "break", _("Break")
        HIGHLIGHT = "highlight", _("Highlight")

    key = models.SlugField(
        max_length=60,
        unique=True,
        blank=True,
        help_text=_("Stable id the YAML import matches on. Left empty, one is generated."),
    )
    time = models.TimeField()
    day_offset = models.SmallIntegerField(default=0, validators=DAY_OFFSET)
    type = models.CharField(max_length=9, choices=Type, default=Type.PLAY)
    game = models.ForeignKey(Game, null=True, blank=True, on_delete=models.SET_NULL)
    label = models.CharField(max_length=60, blank=True)
    title_hu = models.CharField(max_length=120)
    title_en = models.CharField(max_length=120)
    note_hu = models.CharField(max_length=200, blank=True)
    note_en = models.CharField(max_length=200, blank=True)
    order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ("day_offset", "time", "order")
        verbose_name_plural = _("Schedule entries")
        constraints = (
            check("schedule_day_offset", between("day_offset", 0, 7), _("A day from 0 to 7.")),
        )

    def __str__(self) -> str:
        return f"{self.time:%H:%M} {self.title_hu}"

    def save(self, *args, **kwargs):
        if not self.key:
            self.key = f"entry-{uuid.uuid4().hex[:10]}"
        super().save(*args, **kwargs)

    def starts_at(self, event: Event) -> datetime:
        first_day = event.starts_at.astimezone(event.tz).date()
        local = datetime.combine(first_day + timedelta(days=self.day_offset), self.time)
        return local.replace(tzinfo=event.tz)


class Slide(TimeStamped, Versioned, SeedOwned, Bilingual):
    class Layout(models.TextChoices):
        HERO = "hero", "hero"
        LIST = "list", "list"
        SPLIT = "split", "split"
        QR = "qr", "qr"
        CREDENTIALS = "credentials", "credentials"
        NOW_NEXT = "now_next", "now_next"
        SCHEDULE = "schedule", "schedule"
        SERVERS = "servers", "servers"
        TOURNAMENT = "tournament", "tournament"
        STREAMS = "streams", "streams"
        COUNTDOWN = "countdown", "countdown"

    class Source(models.TextChoices):
        STATIC = "static", _("Static text")
        SCHEDULE = "live:schedule", _("Live: schedule")
        CLOCK = "live:clock", _("Live: clock")
        PROJECTILE = "live:projectile", _("Live: Projectile servers")
        BRACKET = "live:bracket", _("Live: Bracket tournament")
        STREAMS = "live:streams", _("Live: Streams")

    class BilingualMode(models.TextChoices):
        ALTERNATE = "alternate", _("Hungarian pass, then English pass")
        STACKED = "stacked", _("Both languages on one pass")

    # Everything that may hold a {placeholder}.
    TEXT_FIELDS = (
        "kicker",
        "title",
        "body",
        "footer",
        "empty",
        "column1_title",
        "column2_title",
        "link_label",
    )

    key = models.SlugField(primary_key=True, max_length=60)
    layout = models.CharField(max_length=12, choices=Layout)
    source = models.CharField(max_length=16, choices=Source, default=Source.STATIC)
    all_phases = models.BooleanField(default=False)
    phases = models.ManyToManyField(Phase, blank=True, related_name="slides")
    duration_seconds = models.PositiveSmallIntegerField(
        default=15, validators=[MinValueValidator(5), MaxValueValidator(120)]
    )
    bilingual_mode = models.CharField(
        max_length=9, choices=BilingualMode, default=BilingualMode.STACKED
    )
    priority = models.SmallIntegerField(
        default=50, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    order = models.SmallIntegerField(default=0)
    enabled = models.BooleanField(default=True)
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)

    kicker_hu = models.CharField(max_length=80, blank=True)
    kicker_en = models.CharField(max_length=80, blank=True)
    title_hu = models.CharField(max_length=120)
    title_en = models.CharField(max_length=120, blank=True)
    body_hu = models.TextField(blank=True)
    body_en = models.TextField(blank=True)
    footer_hu = models.CharField(max_length=200, blank=True)
    footer_en = models.CharField(max_length=200, blank=True)
    empty_hu = models.CharField(max_length=200, blank=True)
    empty_en = models.CharField(max_length=200, blank=True)
    column1_title_hu = models.CharField(max_length=80, blank=True)
    column1_title_en = models.CharField(max_length=80, blank=True)
    column2_title_hu = models.CharField(max_length=80, blank=True)
    column2_title_en = models.CharField(max_length=80, blank=True)
    labels = models.JSONField(
        default=dict, blank=True, help_text=_("Section or column labels, bilingual, by key.")
    )
    link_url = models.CharField(
        max_length=500, blank=True, help_text=_("URL for the QR code. `wifi` encodes the Wi-Fi.")
    )
    link_label_hu = models.CharField(max_length=120, blank=True)
    link_label_en = models.CharField(max_length=120, blank=True)
    link_qr = models.BooleanField(default=False)
    notes = models.TextField(blank=True, help_text=_("Author notes. Never shown."))

    class Meta:
        ordering = ("-priority", "order", "key")
        constraints = (
            check(
                "slide_timing",
                between("duration_seconds", 5, 120) & between("priority", 0, 100),
                _("A slide shows for 5 to 120 seconds, with a priority from 0 to 100."),
            ),
            check(
                "slide_valid_window",
                Q(valid_from__isnull=True)
                | Q(valid_until__isnull=True)
                | Q(valid_until__gt=F("valid_from")),
                _("A slide has to be valid until after it is valid from."),
            ),
        )

    def __str__(self) -> str:
        return self.key

    @property
    def is_live(self) -> bool:
        return self.source != self.Source.STATIC

    def clean(self) -> None:
        super().clean()
        if self.layout == self.Layout.SPLIT and not (
            self.column1_title_hu and self.column2_title_hu
        ):
            raise ValidationError(_("A split slide needs both column titles."))
        wanted = lint.LAYOUT_SOURCES.get(self.layout)
        if wanted and self.source != wanted:
            raise ValidationError(
                {
                    "source": _(
                        "The %(layout)s layout shows %(wanted)s data. Choose that source, "
                        "or a layout that shows %(source)s."
                    )
                    % {"layout": self.layout, "wanted": wanted, "source": self.source}
                }
            )
        if self.valid_from and self.valid_until and self.valid_until <= self.valid_from:
            raise ValidationError({"valid_until": _("Must be after valid from.")})
        if not isinstance(self.labels, dict):
            raise ValidationError({"labels": _("Labels must be a mapping.")})
        for key, value in self.labels.items():
            if not isinstance(value, dict) or not all(isinstance(value.get(x), str) for x in LANGS):
                raise ValidationError(
                    {"labels": _("Label %(key)s needs hu and en.") % {"key": key}}
                )
        errors = {}
        for field in self.TEXT_FIELDS:
            for lang in LANGS:
                name = f"{field}_{lang}"
                if unknown := unknown_placeholders(getattr(self, name)):
                    errors[name] = unknown_placeholder_message(unknown)
        if errors:
            raise ValidationError(errors)

    def in_phase(self, phase: Phase | None) -> bool:
        if self.all_phases or phase is None:
            return True
        # Not a filter: the phases are prefetched when the rotation is built.
        return any(candidate.pk == phase.pk for candidate in self.phases.all())

    def is_valid_at(self, now: datetime) -> bool:
        if self.valid_from and now < self.valid_from:
            return False
        return not (self.valid_until and now >= self.valid_until)


class SlideItem(models.Model):
    slide = models.ForeignKey(Slide, on_delete=models.CASCADE, related_name="items")
    column = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(2)]
    )
    order = models.SmallIntegerField(default=0)
    text_hu = models.CharField(max_length=240)
    text_en = models.CharField(max_length=240)
    icon = models.CharField(max_length=40, blank=True, help_text=_("Lucide icon name."))

    class Meta:
        ordering = ("column", "order", "id")
        constraints = (check("slideitem_column", between("column", 1, 2), _("Column 1 or 2.")),)

    def __str__(self) -> str:
        return self.text_hu[:40]

    def clean(self) -> None:
        super().clean()
        errors = {
            name: unknown_placeholder_message(unknown)
            for name in ("text_hu", "text_en")
            if (unknown := unknown_placeholders(getattr(self, name)))
        }
        if errors:
            raise ValidationError(errors)


class Screen(TimeStamped, Versioned):
    class LanguageMode(models.TextChoices):
        SLIDE = "slide", _("Follow each slide")
        HU = "hu", "Magyar"
        EN = "en", "English"

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=80)
    enabled = models.BooleanField(default=True)
    refresh_seconds = models.PositiveSmallIntegerField(
        default=20, validators=[MinValueValidator(5), MaxValueValidator(600)]
    )
    language_mode = models.CharField(max_length=5, choices=LanguageMode, default=LanguageMode.SLIDE)
    show_clock = models.BooleanField(default=True)
    show_progress = models.BooleanField(default=True)
    slides = models.ManyToManyField(
        Slide,
        through="ScreenSlide",
        blank=True,
        related_name="screens",
        help_text=_("Leave empty to show every slide of the current phase."),
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ("slug",)
        constraints = (
            check(
                "screen_refresh",
                between("refresh_seconds", 5, 600),
                _("A screen asks for news every 5 to 600 seconds."),
            ),
        )

    def __str__(self) -> str:
        return self.name


class ScreenSlide(models.Model):
    screen = models.ForeignKey(Screen, on_delete=models.CASCADE)
    slide = models.ForeignKey(Slide, on_delete=models.CASCADE)
    order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ("order", "id")
        unique_together = (("screen", "slide"),)

    def __str__(self) -> str:
        return f"{self.screen_id}:{self.slide_id}"


class AnnouncementTemplate(TimeStamped, Versioned, SeedOwned, Bilingual):
    class Level(models.TextChoices):
        INFO = "info", _("Info")
        WARNING = "warning", _("Warning")
        URGENT = "urgent", _("Urgent")

    key = models.SlugField(unique=True)
    level = models.CharField(max_length=7, choices=Level, default=Level.INFO)
    takeover = models.BooleanField(default=False)
    text_hu = models.CharField(max_length=300)
    text_en = models.CharField(max_length=300)

    class Meta:
        ordering = ("key",)

    def __str__(self) -> str:
        return self.key

    @property
    def placeholders(self) -> list[str]:
        found: list[str] = []
        for text in (self.text_hu, self.text_en):
            for name in PLACEHOLDER_RE.findall(text):
                if name not in found:
                    found.append(name)
        return found


class Announcement(TimeStamped, Bilingual):
    Level = AnnouncementTemplate.Level

    text_hu = models.CharField(max_length=300)
    text_en = models.CharField(max_length=300)
    level = models.CharField(max_length=7, choices=Level, default=Level.INFO)
    takeover = models.BooleanField(
        default=False, help_text=_("Replace the rotation while active instead of showing a bar.")
    )
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(null=True, blank=True, help_text=_("Empty means until ended."))
    enabled = models.BooleanField(default=True)
    screens = models.ManyToManyField(
        Screen, blank=True, related_name="announcements", help_text=_("Empty means every screen.")
    )
    template = models.ForeignKey(
        AnnouncementTemplate, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_by = models.ForeignKey(
        "auth.User", null=True, blank=True, on_delete=models.SET_NULL, editable=False
    )

    class Meta:
        ordering = ("-starts_at",)
        constraints = (
            check(
                "announcement_ends_after_start",
                Q(ends_at__isnull=True) | Q(ends_at__gt=F("starts_at")),
                _("The announcement must end after it starts."),
            ),
        )

    def __str__(self) -> str:
        return self.text_hu[:60]

    def clean(self) -> None:
        super().clean()
        # It would be saved as enabled and never show.
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": _("The announcement must end after it starts.")})

    def is_active(self, now: datetime | None = None) -> bool:
        now = now or timezone.now()
        if not self.enabled or self.starts_at > now:
            return False
        return self.ends_at is None or self.ends_at > now


# What one upstream may take, connecting and reading together. One bundle can ask three
# systems in turn, within the time gunicorn gives a request (src/config/gunicorn.py).
MAX_UPSTREAM_SECONDS = 10


def is_forbidden_upstream_ip(raw: str) -> bool:
    """Block loopback, link-local (cloud metadata), multicast and unspecified targets while
    allowing RFC1918 LAN and Docker service networks."""
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return (
        address.is_loopback
        or address.is_link_local
        or address.is_unspecified
        or address.is_multicast
    )


def validate_upstream_url(value: str) -> None:
    """An http or https address. Unlike a public URL it may name a host without a dot: the
    upstream systems are often reached by a name that only exists on the venue network.
    Loopback, link-local and unspecified addresses are rejected."""
    try:
        parts = urlsplit(value)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0
    except ValueError:
        valid = False
    if not valid or any(character.isspace() for character in value):
        raise ValidationError(_("Enter an address that starts with http:// or https://."))
    host = (parts.hostname or "").lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost") or is_forbidden_upstream_ip(host):
        raise ValidationError(
            _("Loopback, link-local and unspecified addresses cannot be used as upstream URLs.")
        )


class Integration(TimeStamped, Versioned):
    """Connection settings for one upstream system. One row per kind, created by the
    initial migration; organizers fill in the URL and credentials in the admin."""

    class Kind(models.TextChoices):
        PROJECTILE = "projectile", _("Projectile game server list")
        BRACKET = "bracket", _("Bracket tournament system")
        STREAMS = "streams", _("Streams directory")

    class Auth(models.TextChoices):
        NONE = "none", _("No authentication")
        BASIC = "basic", _("HTTP Basic (username and password)")
        BEARER = "bearer", _("Bearer token")
        HEADER = "header", _("Custom header")

    kind = models.CharField(max_length=10, choices=Kind, unique=True)
    enabled = models.BooleanField(default=False)
    base_url = models.CharField(
        max_length=200,
        blank=True,
        validators=[validate_upstream_url],
        help_text=_(
            "API root without a trailing slash: the system's public HTTPS address, for example "
            "https://streams.ctrl-alt-gg.hu/api/v1. An address inside the Docker network only "
            "works once the other system serves it there (see the README)."
        ),
    )
    auth_type = models.CharField(
        max_length=6,
        choices=Auth,
        default=Auth.NONE,
        help_text=_(
            "Bracket needs none: a tournament with its Details page on is public. A Bracket "
            "login token expires, after 12 hours by default."
        ),
    )
    username = models.CharField(max_length=120, blank=True)
    password = models.CharField(max_length=240, blank=True)
    token = models.CharField(max_length=500, blank=True)
    header_name = models.CharField(max_length=60, blank=True, default="Authorization")
    verify_tls = models.BooleanField(default=True)
    # Every screen waits for these when an upstream is slow, so they stay short.
    connect_timeout = models.FloatField(
        default=2.0, validators=[MinValueValidator(0.1), MaxValueValidator(MAX_UPSTREAM_SECONDS)]
    )
    read_timeout = models.FloatField(
        default=4.0, validators=[MinValueValidator(0.1), MaxValueValidator(MAX_UPSTREAM_SECONDS)]
    )
    cache_seconds = models.PositiveSmallIntegerField(
        default=15, validators=[MinValueValidator(1), MaxValueValidator(600)]
    )
    tournament_id = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=_(
            "Bracket only, and required for it: the number in the tournament's address in "
            "Bracket, as in /tournaments/12. The screens show this tournament and no other."
        ),
    )
    mirror_announcement = models.BooleanField(
        default=False, help_text=_("Projectile only. Show its announcement as an info bar.")
    )

    class Meta:
        ordering = ("kind",)
        constraints = (
            check(
                "integration_upstream_time",
                Q(
                    connect_timeout__gte=0.1,
                    read_timeout__gte=0.1,
                    connect_timeout__lte=MAX_UPSTREAM_SECONDS - F("read_timeout"),
                ),
                _("Connecting and reading may take %(max)d seconds together at most.")
                % {"max": MAX_UPSTREAM_SECONDS},
            ),
            check(
                "integration_cache_seconds",
                between("cache_seconds", 1, 600),
                _("Answers are kept for 1 to 600 seconds."),
            ),
        )

    def __str__(self) -> str:
        return self.get_kind_display()

    @property
    def is_configured(self) -> bool:
        if not (self.enabled and self.base_url):
            return False
        # Which tournament goes on the venue's screens is never left to a guess.
        return self.kind != self.Kind.BRACKET or self.tournament_id is not None

    def clean(self) -> None:
        super().clean()
        if self.base_url.endswith("/"):
            self.base_url = self.base_url.rstrip("/")
        if self.auth_type == self.Auth.BASIC and not (self.username and self.password):
            raise ValidationError(_("Basic authentication needs a username and a password."))
        if self.auth_type in (self.Auth.BEARER, self.Auth.HEADER) and not self.token:
            raise ValidationError({"token": _("This authentication type needs a token.")})
        if self.kind == self.Kind.BRACKET and self.enabled and self.tournament_id is None:
            raise ValidationError(
                {"tournament_id": _("Choose the tournament the screens should show.")}
            )
        if (self.connect_timeout or 0) + (self.read_timeout or 0) > MAX_UPSTREAM_SECONDS:
            raise ValidationError(
                {
                    "read_timeout": _(
                        "Connecting and reading may take %(max)d seconds together at most: "
                        "screens wait for a slow system, and one bundle asks up to three."
                    )
                    % {"max": MAX_UPSTREAM_SECONDS}
                }
            )

    @property
    def fingerprint(self) -> str:
        """Identifies what is being asked of the upstream. Cached answers are kept under it,
        so an answer from before the address, the tournament or the login changed is never
        served for the new settings."""
        parts = (
            self.base_url,
            self.auth_type,
            self.username,
            self.password,
            self.token,
            self.header_name,
            str(self.verify_tls),
            str(self.tournament_id),
        )
        return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]

    def auth_headers(self) -> dict[str, str]:
        if self.auth_type == self.Auth.BEARER:
            return {"Authorization": f"Bearer {self.token}"}
        if self.auth_type == self.Auth.HEADER:
            return {self.header_name or "Authorization": self.token}
        return {}

    def basic_auth(self) -> tuple[str, str] | None:
        if self.auth_type == self.Auth.BASIC:
            return (self.username, self.password)
        return None
