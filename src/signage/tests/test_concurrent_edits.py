"""An organizer's change page refuses to save over a change made since it was opened, by
another organizer or by the content import."""

import re

from django.urls import reverse

from signage.concurrency import CHANGED_MEANWHILE
from signage.models import Event, Origin, Slide


def opened_version(page) -> str:
    return re.search(r'name="row_version" value="([^"]+)"', page.content.decode())[1]


def slide_form(slide: Slide, version: str, **changes) -> dict:
    return {
        "row_version": version,
        "layout": slide.layout,
        "source": slide.source,
        "enabled": "on",
        "all_phases": "on",
        "duration_seconds": str(slide.duration_seconds),
        "bilingual_mode": slide.bilingual_mode,
        "priority": str(slide.priority),
        "order": str(slide.order),
        "title_hu": slide.title_hu,
        "title_en": slide.title_en,
        "labels": "{}",
        "items-TOTAL_FORMS": "0",
        "items-INITIAL_FORMS": "0",
        "items-MIN_NUM_FORMS": "0",
        "items-MAX_NUM_FORMS": "1000",
        **changes,
    }


def test_a_change_made_since_the_page_was_opened_is_not_saved_over(admin_client, content):
    url = reverse("admin:signage_slide_change", args=["house_rules"])
    version = opened_version(admin_client.get(url))
    # Another organizer saves the same slide meanwhile.
    other = Slide.objects.get(pk="house_rules")
    other.title_hu = "A másik szervező címe"
    other.save()

    slide = Slide.objects.get(pk="house_rules")
    response = admin_client.post(url, slide_form(slide, version, title_hu="Az én címem"))
    assert response.status_code == 200
    assert str(CHANGED_MEANWHILE) in response.content.decode()
    assert Slide.objects.get(pk="house_rules").title_hu == "A másik szervező címe"


def test_a_page_opened_after_the_last_change_saves(admin_client, content):
    url = reverse("admin:signage_slide_change", args=["house_rules"])
    version = opened_version(admin_client.get(url))
    slide = Slide.objects.get(pk="house_rules")
    response = admin_client.post(url, slide_form(slide, version, title_hu="Az én címem"))
    assert response.status_code == 302
    saved = Slide.objects.get(pk="house_rules")
    assert (saved.title_hu, saved.origin) == ("Az én címem", Origin.ADMIN)


def test_the_event_page_also_refuses_to_undo_a_change_made_meanwhile(admin_client, event):
    url = reverse("admin:signage_event_change")
    page = admin_client.get(url)
    version = opened_version(page)
    event.tagline = "Changed meanwhile"
    event.save()
    form = {name: value for name, value in page.context["adminform"].form.initial.items()}
    form = {key: "" if value is None else value for key, value in form.items()}
    form.update(row_version=version, name="Ctrl-Alt-GG", tagline="Mine")
    response = admin_client.post(url, form)
    assert response.status_code == 200
    assert str(CHANGED_MEANWHILE) in response.content.decode()
    assert Event.objects.get(pk=event.pk).tagline == "Changed meanwhile"


def open_list(client, model="slide"):
    url = reverse(f"admin:signage_{model}_changelist")
    page = client.get(url)
    formset = page.context["cl"].formset
    data = {"_save": "Save"}
    prefixes = {}
    for form in [formset.management_form, *formset.forms]:
        if form is not formset.management_form:
            prefixes[form.instance.pk] = form.prefix + "-"
        for field in form:
            value = field.value()
            if isinstance(value, bool):
                if not value:
                    continue
                value = "on"
            if field.name == "row_version":
                assert str(field) in page.content.decode()
            data[field.html_name] = str(value)
    return url, data, prefixes


def test_stale_list_rejects_the_entire_edit_without_rebasing_on_retry(admin_client, content):
    url, data, prefixes = open_list(admin_client)
    assert data[prefixes["house_rules"] + "duration_seconds"] == "18"
    other = Slide.objects.get(pk="house_rules")
    other.duration_seconds = 29
    other.save()
    data[prefixes["house_rules"] + "priority"] = "33"
    data[prefixes["welcome"] + "priority"] = "34"
    for _ in range(2):
        response = admin_client.post(url, data)
        body = response.content.decode()
        assert response.status_code == 200 and str(CHANGED_MEANWHILE) in body
        # Submitted edits remain visible in the table so the organizer can copy them.
        assert 'value="34"' in body
        assert Slide.objects.get(pk="house_rules").duration_seconds == 29
        assert Slide.objects.filter(pk__in=["house_rules", "welcome"], origin="seed").count() == 2


def test_untouched_stale_list_row_is_ignored_when_saving_other_rows(admin_client, content):
    url, data, prefixes = open_list(admin_client)
    other = Slide.objects.get(pk="house_rules")
    other.duration_seconds = 29
    other.save()
    del data[prefixes["welcome"] + "enabled"]
    data[prefixes["start_here"] + "priority"] = "37"
    assert admin_client.post(url, data).status_code == 302
    assert Slide.objects.get(pk="house_rules").duration_seconds == 29
    assert Slide.objects.get(pk="house_rules").origin == Origin.SEED
    assert not Slide.objects.get(pk="welcome").enabled
    assert Slide.objects.get(pk="start_here").priority == 37
    assert Slide.objects.filter(origin=Origin.ADMIN).count() == 2


def test_deleted_tampered_and_invalid_edits_are_refused(admin_client, content):
    url, data, prefixes = open_list(admin_client)
    row = prefixes["welcome"]
    data[row + "priority"] = "33"
    token = row + "row_version"
    for value in ("", "bad", data[prefixes["wifi"] + "row_version"]):
        response = admin_client.post(url, {**data, token: value})
        assert str(CHANGED_MEANWHILE) in response.content.decode()
    assert admin_client.post(url, {**data, row + "duration_seconds": "0"}).status_code == 200
    assert Slide.objects.get(pk="welcome").origin == Origin.SEED
    Slide.objects.filter(pk="welcome").delete()
    response = admin_client.post(url, data)
    assert str(CHANGED_MEANWHILE) in response.content.decode()
    assert not Slide.objects.filter(pk="welcome").exists()


def test_detail_and_list_changes_invalidate_each_other(admin_client, content):
    detail = reverse("admin:signage_slide_change", args=["house_rules"])
    opened = opened_version(admin_client.get(detail))
    url, data, prefixes = open_list(admin_client)
    data[prefixes["house_rules"] + "priority"] = "37"
    assert admin_client.post(url, data).status_code == 302
    slide = Slide.objects.get(pk="house_rules")
    assert admin_client.post(detail, slide_form(slide, opened)).status_code == 200
    url, data, prefixes = open_list(admin_client)
    current = opened_version(admin_client.get(detail))
    assert (
        admin_client.post(detail, slide_form(slide, current, title_en="New rules")).status_code
        == 302
    )
    data[prefixes["house_rules"] + "priority"] = "38"
    assert admin_client.post(url, data).status_code == 200
    assert Slide.objects.get(pk="house_rules").priority == 37


def test_each_editable_list_checks_original_values(
    admin_client, content, django_assert_max_num_queries
):
    from signage.models import Game, Integration, Phase, ScheduleEntry, Screen

    Integration.objects.filter(kind="streams").update(password="secret-never-rendered")
    for model, field, value in [
        (Phase, "order", "88"),
        (Game, "hosted", "on"),
        (ScheduleEntry, "type", "highlight"),
        (Screen, "refresh_seconds", "42"),
        (Integration, "enabled", "on"),
        (Slide, "priority", "33"),
    ]:
        with django_assert_max_num_queries(20):
            url, data, prefixes = open_list(admin_client, model._meta.model_name)
        assert "secret-never-rendered" not in str(data)
        with django_assert_max_num_queries(22):
            assert admin_client.post(url, data).status_code == 302
        pk = next(pk for pk, p in prefixes.items() if data.get(p + field) != value)
        row = model.objects.get(pk=pk)
        row.save()
        data[prefixes[pk] + field] = value
        response = admin_client.post(url, data)
        assert str(CHANGED_MEANWHILE) in response.content.decode(), model


def test_list_versioning_preserves_none_without_marking_untouched_rows_changed():
    from django import forms

    from signage.concurrency import _restore_initial, _serialize_initial

    assert _serialize_initial(None) is None
    field = forms.CharField(required=False)
    restored = _restore_initial(field, _serialize_initial(None))
    assert restored is None
    assert not field.has_changed(restored, "")
