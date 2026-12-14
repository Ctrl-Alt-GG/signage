"""Publish and preview a filled announcement with the same bar guidance."""

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from signage.announcements import Filling, publish
from signage.models import LANGS, Announcement, AnnouncementTemplate, Event, Screen


class AnnouncementFromTemplateForm(forms.Form):
    duration_minutes = forms.TypedChoiceField(
        label=_("Show it for"),
        coerce=int,
        choices=(
            (2, _("2 minutes")),
            (5, _("5 minutes")),
            (10, _("10 minutes")),
            (15, _("15 minutes")),
            (30, _("30 minutes")),
            (60, _("60 minutes")),
            (0, _("until ended in the list")),
        ),
        initial=10,
    )
    screens = forms.ModelMultipleChoiceField(
        queryset=Screen.objects.filter(enabled=True),
        required=False,
        help_text=_("Leave empty for every screen."),
    )

    def __init__(self, *args, placeholders=(), **kwargs):
        super().__init__(*args, **kwargs)
        # The values come first: they are what the organizer is here to type.
        fields = {
            f"ph_{name}": forms.CharField(label=f"{{{name}}}", max_length=120)
            for name in placeholders
        }
        self.fields = {**fields, **self.fields}

    def values(self, placeholders) -> dict[str, str]:
        return {name: self.cleaned_data[f"ph_{name}"] for name in placeholders}


def _browser_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def bar_note(announcement: Announcement) -> str:
    """Match barPages after language fallback, using JavaScript string lengths."""
    hu, en = (announcement.text("text", lang) for lang in LANGS)
    if announcement.takeover or hu == en or max(map(_browser_length, (hu, en))) <= 70:
        return ""
    return _("Long for the bar. The languages alternate every eight seconds.")


class PublishAnnouncementMixin:
    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["can_publish"] = self.has_add_permission(request)
        return super().changelist_view(request, extra_context=extra_context)

    def get_urls(self):
        custom = [
            path(
                "from-template/",
                self.admin_site.admin_view(self.from_template_view),
                name="signage_announcement_from_template",
            )
        ]
        return [*custom, *super().get_urls()]

    def from_template_view(self, request):
        """Publish an announcement from a template in two steps: choose the template, then
        fill in what it asks for, look at the text as the screens will show it, and publish.

        Choosing is a link, so the second step starts with an empty form and nothing in it
        is marked as wrong before the organizer has typed anything."""
        if not self.has_add_permission(request):
            raise PermissionDenied
        raw_id = request.POST.get("template") or request.GET.get("template") or ""
        try:
            template_id = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(raw_id)
        except ValidationError:
            template = None
        else:
            template = AnnouncementTemplate.objects.filter(pk=template_id).first()
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": _("New announcement from a template"),
            "template": template,
        }
        if template is None:
            templates = list(AnnouncementTemplate.objects.all())
            context["templates"] = templates
            context["takeover_templates"] = [row for row in templates if row.takeover]
            context["bar_templates"] = [row for row in templates if not row.takeover]
            return TemplateResponse(
                request, "admin/signage/announcement_from_template.html", context
            )

        # What the event already knows is filled in, in each language. The organizer is
        # asked for the rest.
        filling = Filling.of(template, Event.get_solo())
        form = AnnouncementFromTemplateForm(
            request.POST if request.method == "POST" else None, placeholders=filling.asked
        )
        preview = None
        if request.method == "POST" and form.is_valid():
            try:
                announcement = filling.compose(
                    form.values(filling.asked),
                    timezone.now(),
                    form.cleaned_data["duration_minutes"],
                    request.user,
                )
            except ValidationError as error:
                # The texts are not fields of this form: they are made from the template
                # and what was typed. So the form as a whole says which one is wrong.
                labels = {"text_hu": "HU", "text_en": "EN"}
                for field, problems in error.message_dict.items():
                    for problem in problems:
                        form.add_error(None, f"{labels.get(field, field)}: {problem}")
            else:
                note = bar_note(announcement)
                if "publish" in request.POST:
                    if note:
                        messages.warning(request, note)
                    publish(announcement, form.cleaned_data["screens"])
                    messages.success(request, _("Announcement is live."))
                    return redirect("admin:signage_announcement_changelist")
                preview = [
                    {
                        "lang": lang.upper(),
                        "text": announcement.text("text", lang),
                        "length": _browser_length(announcement.text("text", lang)),
                        "note": note if lang == "hu" else "",
                    }
                    for lang in LANGS
                ]
        context.update(
            form=form,
            preview=preview,
            from_event=[
                {"name": name, "values": [filling.known[lang][name] for lang in LANGS]}
                for name in filling.from_event
            ],
        )
        return TemplateResponse(request, "admin/signage/announcement_from_template.html", context)
