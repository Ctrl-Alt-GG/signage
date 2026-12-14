"""The Django admin is the only management UI. Everything organizers change at the event
is here: the event facts, the phase, slides, the schedule, announcements, screens, the
background artwork and the upstream connections."""

from __future__ import annotations

from collections import Counter
from typing import ClassVar

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.views.main import ChangeList
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.db.models.functions import ExtractHour, ExtractMinute
from django.forms.models import BaseInlineFormSet
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from solo.admin import SingletonModelAdmin

from signage.admin_announcements import PublishAnnouncementMixin, bar_note
from signage.admin_import import YamlImportMixin
from signage.concurrency import ConcurrentEditMixin, locked
from signage.content import lint
from signage.content import loader as content_loader
from signage.integrations.registry import CLIENTS
from signage.links import display_url
from signage.models import (
    LANGS,
    Announcement,
    AnnouncementTemplate,
    DisplaySettings,
    Event,
    Game,
    Integration,
    Origin,
    Phase,
    RemovedSeed,
    ScheduleEntry,
    Screen,
    ScreenSlide,
    Slide,
    SlideItem,
)
from signage.rendering.overview import overview_data
from signage.rendering.phases import resolve_phase

# About how much of a slide's body the display shows before it cuts off the rest: three
# lines at the body's type size, in the width each layout gives it (frontend/src/layouts),
# at an average glyph width of 0.55 em. The other layouts show no body.
BODY_COMFORTABLE_LENGTH = {
    Slide.Layout.HERO: 170,
    Slide.Layout.COUNTDOWN: 190,
    Slide.Layout.CREDENTIALS: 180,
}


class AdminOwnedMixin(ConcurrentEditMixin):
    """What an organizer does here is theirs. A row saved here carries the admin origin, so
    a later YAML import leaves it alone. A row deleted here is remembered as deleted, so
    the import that runs on every start does not bring it back."""

    def save_model(self, request, obj, form, change):
        obj.origin = Origin.ADMIN
        if not change:
            RemovedSeed.forget(type(obj), obj.seed_key)
        super().save_model(request, obj, form, change)

    def delete_model(self, request, obj):
        RemovedSeed.remember(obj)
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for row in queryset:
            RemovedSeed.remember(row)
        super().delete_queryset(request, queryset)


def _slides_linter(data):
    lint.lint_slides(data, Phase.objects.values_list("key", flat=True))


def _schedule_linter(data):
    lint.lint_schedule(data, Game.objects.values_list("slug", flat=True))


class EventForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = ("wifi_ssid", "wifi_password")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("wifi_ssid", "wifi_password"):
            if name in self.fields:
                self.fields[name].strip = False


@admin.register(Event)
class EventAdmin(ConcurrentEditMixin, YamlImportMixin, SingletonModelAdmin):
    form = EventForm
    yaml_loader = staticmethod(content_loader.load_event)
    yaml_linter = staticmethod(lint.lint_event)
    yaml_name = "event.yaml"
    change_list_template = None
    change_form_template = "admin/signage/event_change_form.html"
    fieldsets = (
        (
            _("Event"),
            {"fields": ("name", "tagline", "starts_at", "ends_at", "timezone", "origin")},
        ),
        (
            _("Phase"),
            {
                "fields": ("phase_mode", "current_phase", "resolved_phase"),
                "description": _(
                    "Manual mode shows the chosen phase. Auto mode follows the clock using "
                    "the phase start times."
                ),
            },
        ),
        (
            _("Venue"),
            {
                "fields": (
                    "venue_name",
                    "venue_address",
                    ("venue_lat", "venue_lng"),
                    ("entrance_note_hu", "entrance_note_en"),
                    ("parking_hu", "parking_en"),
                    ("assembly_point_hu", "assembly_point_en"),
                )
            },
        ),
        (
            _("Wi-Fi"),
            {
                "fields": (
                    "wifi_ssid",
                    "wifi_password",
                    "wifi_security",
                    ("wifi_note_hu", "wifi_note_en"),
                )
            },
        ),
        (_("Contact and links"), {"fields": ("email", "organizers", "links")}),
    )
    readonly_fields = ("resolved_phase", "origin")

    def save_model(self, request, obj, form, change):
        # The import that runs on every start leaves an event saved here alone.
        obj.origin = Origin.ADMIN
        super().save_model(request, obj, form, change)

    @admin.display(description=_("Phase in force now"))
    def resolved_phase(self, obj):
        phase = resolve_phase(obj, timezone.now()) if obj.pk else None
        return phase.key if phase else "-"

    def can_import(self, request) -> bool:
        # There is one event, which is changed and never added. Its file also holds the
        # phases, which the import creates and replaces.
        return self.has_change_permission(request) and request.user.has_perms(
            ("signage.add_phase", "signage.change_phase", "signage.delete_phase")
        )

    def get_urls(self):
        info = self.model._meta.app_label, self.model._meta.model_name
        custom = [
            path(
                "set-phase/<slug:key>/",
                self.admin_site.admin_view(self.set_phase_view),
                name="{}_{}_set_phase".format(*info),
            ),
        ]
        return [*custom, *super().get_urls()]

    def set_phase_view(self, request, key: str):
        if not self.has_change_permission(request):
            raise PermissionDenied
        if request.method == "POST":
            if key == "auto":
                with transaction.atomic():
                    event = locked(Event.objects.filter(pk=Event.get_solo().pk))
                    assert event is not None
                    event.phase_mode = Event.PhaseMode.AUTO
                    event.save(update_fields=["phase_mode", "version"])
                messages.success(request, _("Phase mode set to automatic (from the clock)."))
            elif phase := Phase.objects.filter(key=key).first():
                with transaction.atomic():
                    event = locked(Event.objects.filter(pk=Event.get_solo().pk))
                    assert event is not None
                    event.phase_mode = Event.PhaseMode.MANUAL
                    event.current_phase = phase
                    event.save(update_fields=["phase_mode", "current_phase", "version"])
                messages.success(request, _("Phase set to %(key)s") % {"key": key})
        next_url = request.POST.get("next", "")
        if next_url.startswith("/admin/"):
            return redirect(next_url)
        return redirect("admin:signage_event_change")

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra_context = extra_context or {}
        if self.has_change_permission(request):
            extra_context["phases"] = Phase.objects.order_by("order")
        if self.can_import(request):
            extra_context["import_yaml_url"] = reverse("admin:signage_event_import_yaml")
        return super().change_view(request, object_id, form_url, extra_context=extra_context)


@admin.register(DisplaySettings)
class DisplaySettingsAdmin(SingletonModelAdmin):
    fieldsets = (
        (_("Background"), {"fields": ("background", "background_preview")}),
        (_("Screens"), {"fields": ("default_screen_slug",)}),
        (
            _("Stage geometry"),
            {
                "classes": ("collapse",),
                "fields": (
                    ("stage_width", "stage_height"),
                    ("safe_x", "safe_y"),
                    ("safe_width", "safe_height"),
                ),
            },
        ),
    )
    readonly_fields = ("background_preview",)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.safe_height < 564 or obj.safe_width < 1728:
            messages.warning(
                request,
                _(
                    "The seeded slides with an announcement bar need a safe area of "
                    "1728 by 564 pixels. Check the preview before showing a bar."
                ),
            )

    @admin.display(description=_("Preview"))
    def background_preview(self, obj):
        url = reverse("signage-api:background") + f"?v={obj.background_version}"
        return format_html('<img src="{}" alt="" class="signage-preview">', url)


@admin.register(Phase)
class PhaseAdmin(AdminOwnedMixin, admin.ModelAdmin):
    list_display = ("key", "name_hu", "name_en", "starts", "day_offset", "order", "origin")
    list_editable = ("starts", "day_offset", "order")
    readonly_fields = ("origin",)
    ordering = ("order",)


@admin.register(Game)
class GameAdmin(AdminOwnedMixin, YamlImportMixin, admin.ModelAdmin):
    yaml_loader = staticmethod(content_loader.load_games)
    yaml_linter = staticmethod(lint.lint_games)
    yaml_name = "games.yaml"
    list_display = ("name", "slug", "short", "hosted", "tournament", "swatch", "origin")
    readonly_fields = ("origin",)
    list_editable = ("hosted", "tournament")
    search_fields = ("name", "slug", "short")
    list_filter = ("hosted", "tournament")

    @admin.display(description=_("Colour"))
    def swatch(self, obj):
        # The colours go in SVG attributes: the admin's CSP refuses style attributes, and
        # every game has its own.
        width = 24 + 8 * len(obj.short)
        return format_html(
            '<svg class="signage-swatch" width="{}" height="22" role="img" aria-label="{}">'
            '<rect width="100%" height="100%" rx="11" fill="{}"/>'
            '<text x="50%" y="15" text-anchor="middle" fill="{}">{}</text></svg>',
            width,
            obj.short,
            obj.color_bg,
            obj.color_text,
            obj.short,
        )


class ScheduleEntryChangeList(ChangeList):
    def get_results(self, request):
        super().get_results(request)
        # Every row's time is on the event's days: the event is read once per page.
        event = Event.get_solo()
        for entry in self.result_list:
            entry.local_start_at = entry.starts_at(event)


@admin.register(ScheduleEntry)
class ScheduleEntryAdmin(AdminOwnedMixin, YamlImportMixin, admin.ModelAdmin):
    yaml_loader = staticmethod(content_loader.load_schedule)
    yaml_linter = staticmethod(_schedule_linter)
    yaml_name = "schedule.yaml"
    list_display = ("local_start", "type", "label", "title_hu", "title_en", "game", "origin")
    list_editable = ("type",)
    list_filter = ("type", "day_offset", "game")
    search_fields = ("key", "title_hu", "title_en", "label")
    ordering = ("day_offset", "time", "order")
    readonly_fields = ("origin",)
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("time", "day_offset"),
                    "type",
                    ("game", "label"),
                    "order",
                    "key",
                    "origin",
                )
            },
        ),
        (_("Text"), {"fields": (("title_hu", "title_en"), ("note_hu", "note_en"))}),
    )

    def get_queryset(self, request):
        # Minutes since the start of the first day, which is the order the entries happen
        # in. Sorting the column by the time alone would put 01:00 after midnight first.
        minutes = F("day_offset") * 1440 + ExtractHour("time") * 60 + ExtractMinute("time")
        return super().get_queryset(request).annotate(happens_at=minutes)

    def get_changelist(self, request, **kwargs):
        return ScheduleEntryChangeList

    @admin.display(description=_("Starts"), ordering="happens_at")
    def local_start(self, obj):
        return date_format(obj.local_start_at, "D H:i")


class SlideItemFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        counts: Counter[int] = Counter(
            form.cleaned_data.get("column") or 1
            for form in self.forms
            if getattr(form, "cleaned_data", None) and not form.cleaned_data.get("DELETE")
        )
        # The layouts show this much and would leave out the rest without a word. The YAML
        # import checks the same (lint.item_limits).
        columns, maximum = lint.item_limits(self.instance.layout)
        if set(counts) - columns:
            raise ValidationError(
                _("Only the split layout shows a second column. Put these items in column 1.")
            )
        if any(count > maximum for count in counts.values()):
            raise ValidationError(
                _("A slide shows at most %(max)d items per column. Move the rest to another slide.")
                % {"max": maximum}
            )


class SlideItemInline(admin.TabularInline):
    model = SlideItem
    formset = SlideItemFormSet
    extra = 0
    fields = ("column", "order", "text_hu", "text_en", "icon")
    ordering = ("column", "order")


class ScreenSlideInline(admin.TabularInline):
    model = ScreenSlide
    extra = 0
    autocomplete_fields = ("slide",)
    ordering = ("order",)


class SlideChangeList(ChangeList):
    def get_results(self, request):
        super().get_results(request)
        # The previews open on the default screen, read once per page.
        url = display_url(DisplaySettings.get_solo().default_screen_slug)
        for slide in self.result_list:
            slide.preview_url = url


@admin.register(Slide)
class SlideAdmin(AdminOwnedMixin, YamlImportMixin, admin.ModelAdmin):
    yaml_loader = staticmethod(content_loader.load_slides)
    yaml_linter = staticmethod(_slides_linter)
    yaml_name = "slides.yaml"
    list_display = (
        "key",
        "layout",
        "source",
        "phase_list",
        "enabled",
        "priority",
        "duration_seconds",
        "bilingual_mode",
        "origin",
        "preview_links",
    )
    list_editable = ("enabled", "priority", "duration_seconds")
    list_filter = (
        "layout",
        "source",
        "enabled",
        "bilingual_mode",
        "all_phases",
        "phases",
        "origin",
    )
    search_fields = ("key", "title_hu", "title_en", "body_hu", "body_en")
    filter_horizontal = ("phases",)
    inlines = (SlideItemInline,)
    actions = ("enable_slides", "disable_slides")
    fieldsets = (
        (None, {"fields": ("key", "layout", "source", "enabled", "origin")}),
        (
            _("Rotation"),
            {
                "fields": (
                    ("all_phases", "phases"),
                    ("duration_seconds", "bilingual_mode", "priority", "order"),
                    ("valid_from", "valid_until"),
                )
            },
        ),
        (
            _("Text"),
            {
                "description": _(
                    "Names in braces are filled in from the event: %(names)s. A slide with a "
                    "value that is not set yet stays off the screens."
                )
                % {"names": ", ".join(f"{{{name}}}" for name in lint.EVENT_PLACEHOLDERS)},
                "fields": (
                    ("kicker_hu", "kicker_en"),
                    ("title_hu", "title_en"),
                    ("body_hu", "body_en"),
                    ("footer_hu", "footer_en"),
                    ("empty_hu", "empty_en"),
                ),
            },
        ),
        (
            _("Split columns"),
            {
                "classes": ("collapse",),
                "fields": (
                    ("column1_title_hu", "column1_title_en"),
                    ("column2_title_hu", "column2_title_en"),
                ),
            },
        ),
        (_("Link and QR"), {"fields": ("link_url", ("link_label_hu", "link_label_en"), "link_qr")}),
        (_("Advanced"), {"classes": ("collapse",), "fields": ("labels", "notes")}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("phases")

    def get_readonly_fields(self, request, obj=None):
        return ("key", "origin") if obj else ("origin",)

    @admin.display(description=_("Phases"))
    def phase_list(self, obj):
        return "all" if obj.all_phases else ", ".join(p.key for p in obj.phases.all())

    def get_changelist(self, request, **kwargs):
        return SlideChangeList

    @admin.display(description=_("Preview"))
    def preview_links(self, obj):
        return format_html(
            '<a href="{}?preview={}&amp;lang=both" target="_blank">Stacked</a> | '
            '<a href="{}?preview={}&amp;lang=both&amp;bar=1" target="_blank">+ Bar</a> | '
            '<a href="{}?preview={}&amp;lang=hu" target="_blank">HU</a> | '
            '<a href="{}?preview={}&amp;lang=en" target="_blank">EN</a>',
            obj.preview_url,
            obj.key,
            obj.preview_url,
            obj.key,
            obj.preview_url,
            obj.key,
            obj.preview_url,
            obj.key,
        )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        limit = BODY_COMFORTABLE_LENGTH.get(obj.layout)
        for lang in LANGS:
            body = getattr(obj, f"body_{lang}")
            if limit and len(body) > limit:
                message = _(
                    "%(lang)s: the body has %(length)d characters. The %(layout)s layout shows "
                    "about %(limit)d, three lines, and cuts off the rest."
                )
                values = {"lang": lang.upper(), "length": len(body), "layout": obj.layout}
                messages.warning(request, message % {**values, "limit": limit})

    # Both are an organizer's decision about the slide, like ticking the box in the list,
    # so the slide becomes theirs and a later import does not turn it back.
    @admin.action(description=_("Enable selected slides"), permissions=["change"])
    def enable_slides(self, request, queryset):
        queryset.update(enabled=True, origin=Origin.ADMIN, version=F("version") + 1)

    @admin.action(description=_("Disable selected slides"), permissions=["change"])
    def disable_slides(self, request, queryset):
        queryset.update(enabled=False, origin=Origin.ADMIN, version=F("version") + 1)


@admin.register(Screen)
class ScreenAdmin(ConcurrentEditMixin, admin.ModelAdmin):
    list_display = ("slug", "name", "enabled", "refresh_seconds", "language_mode", "open_link")
    list_editable = ("enabled", "refresh_seconds", "language_mode")
    inlines = (ScreenSlideInline,)
    prepopulated_fields: ClassVar[dict] = {"slug": ("name",)}

    @admin.display(description=_("Display"))
    def open_link(self, obj):
        url = display_url(obj.slug)
        return format_html('<a href="{}" target="_blank">{}</a>', url, url)


@admin.register(AnnouncementTemplate)
class AnnouncementTemplateAdmin(AdminOwnedMixin, YamlImportMixin, admin.ModelAdmin):
    yaml_loader = staticmethod(content_loader.load_announcements)
    yaml_linter = staticmethod(lint.lint_announcements)
    yaml_name = "announcements.yaml"
    list_display = ("key", "level", "takeover", "text_hu", "placeholder_list", "origin")
    readonly_fields = ("origin",)
    list_filter = ("level", "takeover")

    @admin.display(description=_("Placeholders"))
    def placeholder_list(self, obj):
        return ", ".join(obj.placeholders) or "-"


@admin.register(RemovedSeed)
class RemovedSeedAdmin(admin.ModelAdmin):
    """The seeded rows that were deleted here. Deleting an entry lets the next import
    bring its row back."""

    list_display = ("model", "key", "removed_at")
    list_filter = ("model",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Announcement)
class AnnouncementAdmin(PublishAnnouncementMixin, admin.ModelAdmin):
    list_display = (
        "text_hu",
        "level",
        "takeover",
        "active_now",
        "starts_at",
        "ends_at",
        "enabled",
        "end_action",
    )
    list_filter = ("level", "takeover", "enabled")
    filter_horizontal = ("screens",)
    actions = ("end_now",)
    change_list_template = "admin/signage/announcement_change_list.html"
    fieldsets = (
        (None, {"fields": (("text_hu", "text_en"), ("level", "takeover"), "enabled")}),
        (_("Window"), {"fields": (("starts_at", "ends_at"), "screens", "template")}),
    )

    def get_urls(self):
        custom = [
            path(
                "<int:pk>/end-now/",
                self.admin_site.admin_view(self.end_one_view),
                name="signage_announcement_end_now",
            ),
        ]
        return [*custom, *super().get_urls()]

    def end_one_view(self, request, pk: int):
        if not self.has_change_permission(request):
            raise PermissionDenied
        if request.method == "POST":
            announcement = Announcement.objects.filter(pk=pk).first()
            if announcement is not None:
                now = timezone.now()
                if announcement.starts_at < now:
                    announcement.ends_at = now
                    announcement.save(update_fields=["ends_at", "updated_at"])
                else:
                    announcement.enabled = False
                    announcement.save(update_fields=["enabled", "updated_at"])
                messages.success(request, _("Announcement ended."))
        next_url = request.POST.get("next", "")
        if next_url.startswith("/admin/"):
            return redirect(next_url)
        return redirect("admin:signage_announcement_changelist")

    @admin.display(boolean=True, description=_("Active"))
    def active_now(self, obj):
        return obj.is_active()

    @admin.display(description=_("Control"))
    def end_action(self, obj):
        if not obj.is_active():
            return "-"
        return format_html(
            '<button type="submit" class="button signage-inline-btn" formmethod="post" '
            'formnovalidate formaction="{}">{}</button>',
            reverse("admin:signage_announcement_end_now", args=[obj.pk]),
            _("End now"),
        )

    @admin.action(description=_("End now"), permissions=["change"])
    def end_now(self, request, queryset):
        now = timezone.now()
        queryset.filter(starts_at__lt=now).update(ends_at=now)
        # One that hasn't started can't end before it starts: it is turned off instead.
        queryset.filter(starts_at__gte=now).update(enabled=False)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        if note := bar_note(obj):
            messages.warning(request, note)


INTEGRATION_FIELDS = (
    "kind",
    "enabled",
    "base_url",
    "auth_type",
    "username",
    "password",
    "token",
    "header_name",
    "verify_tls",
    "connect_timeout",
    "read_timeout",
    "cache_seconds",
    "tournament_id",
    "mirror_announcement",
)
SECRET_FIELDS = ("password", "token")


class SecretInput(forms.PasswordInput):
    """A field for a stored secret. The stored value is never written into the page, where
    anyone looking at the screen or its source could read it; what is typed replaces it.
    `new-password` keeps the browser from offering the organizer's own login here, which
    saving would store as the upstream's."""

    def __init__(self):
        super().__init__(render_value=False, attrs={"autocomplete": "new-password"})


class IntegrationForm(forms.ModelForm):
    clear_password = forms.BooleanField(required=False, label=_("Clear stored password"))
    clear_token = forms.BooleanField(required=False, label=_("Clear stored token"))

    class Meta:
        model = Integration
        fields = INTEGRATION_FIELDS
        widgets: ClassVar[dict] = {
            "username": forms.TextInput(attrs={"autocomplete": "off"}),
            "password": SecretInput(),
            "token": SecretInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in SECRET_FIELDS:
            if name in self.fields and getattr(self.instance, name):
                self.fields[name].help_text = _(
                    "A value is stored. Leave this empty to keep it, or type a new one."
                )

    def clean(self):
        cleaned = super().clean()
        for name in SECRET_FIELDS:
            if cleaned.get(f"clear_{name}"):
                cleaned[name] = ""
            # Empty means "as it was", so that saving another field keeps the secret.
            elif name in cleaned and not cleaned[name]:
                cleaned[name] = getattr(self.instance, name)
        return cleaned


class IntegrationListForm(forms.ModelForm):
    def add_error(self, field, error):
        # Enabling a connection may require a field only the detail form can edit.
        if field is None and hasattr(error, "error_dict"):
            error = ValidationError(error.messages)
        super().add_error(field, error)


@admin.register(Integration)
class IntegrationAdmin(ConcurrentEditMixin, admin.ModelAdmin):
    form = IntegrationForm

    def get_changelist_form(self, request, **kwargs):
        return super().get_changelist_form(request, form=IntegrationListForm, **kwargs)

    list_display = ("kind", "enabled", "base_url", "auth_type", "cache_seconds", "freshness")
    list_editable = ("enabled",)
    fieldsets = (
        (None, {"fields": ("kind", "enabled", "base_url")}),
        (
            _("Authentication"),
            {
                "fields": (
                    "auth_type",
                    ("username", "password", "clear_password"),
                    ("token", "clear_token", "header_name"),
                )
            },
        ),
        (
            _("Connection"),
            {
                "fields": (
                    "verify_tls",
                    ("connect_timeout", "read_timeout"),
                    "cache_seconds",
                )
            },
        ),
        (_("Options"), {"fields": ("tournament_id", "mirror_announcement")}),
    )

    def get_fieldsets(self, request, obj=None):
        # Whoever adds a row types its secrets, as does whoever may change it.
        if obj is None or self.has_change_permission(request, obj):
            return super().get_fieldsets(request, obj)
        # Someone who may only look sees every field as text. Not the secrets: for those
        # they see whether one is set.
        states = {"password": "password_state", "token": "token_state"}
        hidden = {"clear_password", "clear_token"}

        def without_secrets(fields):
            result = []
            for field in fields:
                if isinstance(field, tuple):
                    result.append(without_secrets(field))
                elif field not in hidden:
                    result.append(states.get(field, field))
            return tuple(result)

        return tuple(
            (name, {**options, "fields": without_secrets(options["fields"])})
            for name, options in self.fieldsets
        )

    def get_readonly_fields(self, request, obj=None):
        return ("kind", "password_state", "token_state") if obj else ()

    @admin.display(description=_("Password"))
    def password_state(self, obj):
        return _("set") if obj.password else _("not set")

    @admin.display(description=_("Token"))
    def token_state(self, obj):
        return _("set") if obj.token else _("not set")

    def get_urls(self):
        custom = [
            path(
                "<int:pk>/refresh/",
                self.admin_site.admin_view(self.refresh_view),
                name="signage_integration_refresh",
            ),
        ]
        return [*custom, *super().get_urls()]

    def refresh_view(self, request, pk: int):
        if not self.has_change_permission(request):
            raise PermissionDenied
        if request.method == "POST":
            row = Integration.objects.filter(pk=pk).first()
            if row is not None:
                client = CLIENTS[row.kind](row)
                cache.delete(client.cache_key)
                cache.delete(f"{client.cache_key}:failed")
                result = client.fetch()
                if result.ok and not result.stale:
                    messages.success(
                        request, _("Refreshed %(kind)s.") % {"kind": row.get_kind_display()}
                    )
                else:
                    messages.warning(
                        request,
                        _("%(kind)s refresh returned: %(error)s")
                        % {"kind": row.get_kind_display(), "error": result.error or _("stale")},
                    )
        next_url = request.POST.get("next", "")
        if next_url.startswith("/admin/"):
            return redirect(next_url)
        return redirect("admin:signage_overview")

    def has_add_permission(self, request):
        # One row per kind. A missing one may be added again by whoever may add rows.
        return super().has_add_permission(request) and (
            Integration.objects.count() < len(Integration.Kind)
        )

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("Last fetch"))
    def freshness(self, obj):
        status = CLIENTS[obj.kind](obj).status()
        if not obj.enabled:
            return _("disabled")
        if not status["enabled"]:
            return _("not configured")
        if status["last_fetch"] is None:
            return status["error"] or _("never")
        return timezone.localtime(status["last_fetch"]).strftime("%H:%M:%S") + (
            "" if status["fresh"] else _(" (stale)")
        )


def overview(request):
    user = request.user
    context = {
        **admin.site.each_context(request),
        "title": _("Signage overview"),
        "can_change_event": user.has_perm("signage.change_event"),
        "can_add_announcement": user.has_perm("signage.add_announcement"),
        "can_change_announcement": user.has_perm("signage.change_announcement"),
        "can_change_integration": user.has_perm("signage.change_integration"),
        **overview_data(timezone.now()),
    }
    return render(request, "admin/signage/overview.html", context)
