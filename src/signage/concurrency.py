"""Optimistic concurrency for the Django admin, built on django-concurrency's
AutoIncVersionField.

Every versioned model stores an integer `version` column that django-concurrency checks
and increments atomically on save(). Change pages and editable lists embed a signed token
of that revision; when a save arrives for an older revision, the row is locked in order,
the stale write is rejected, and the organizer keeps their typed form values to review."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

from concurrency.api import get_revision_of_object
from concurrency.exceptions import RecordModifiedError
from django import forms
from django.contrib.admin.utils import flatten_fieldsets
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.forms.models import BaseModelFormSet
from django.utils.translation import gettext_lazy as _

CHANGED_MEANWHILE = _(
    "This changed after you opened the page. Copy any edits you want to keep, reload the "
    "page to see the latest version, and save again."
)


def _salt(model: type[models.Model], pk: object) -> str:
    return f"version:{model._meta.label_lower}:{pk}"


def row_version(row: models.Model) -> str:
    """Signed token binding a row's primary key to its current django-concurrency revision."""
    revision = get_revision_of_object(row)
    return signing.Signer(salt=_salt(type(row), row.pk)).sign(str(revision))


def parse_row_version(model: type[models.Model], pk: object, token: object) -> int | None:
    if not isinstance(token, str) or not token:
        return None
    try:
        return int(signing.Signer(salt=_salt(model, pk)).unsign(token))
    except (signing.BadSignature, ValueError):
        return None


def locked[M: models.Model](queryset: models.QuerySet[M]) -> M | None:
    return queryset.select_for_update().first()


def _serialize_initial(value: object) -> object:
    """JSON-safe encoding of a field's DB value, keeping None as None (never 'None')."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    return value


def _restore_initial(field: forms.Field, raw: object) -> object:
    if raw is None:
        return None
    if isinstance(field, forms.ModelChoiceField):
        return raw
    return field.to_python(raw)


class VersionedFormMixin(forms.ModelForm):
    """Checks the signed revision token against the locked database row before saving."""

    row_version = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk is not None:
            self.fields["row_version"].initial = row_version(self.instance)

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk is not None:
            expected = parse_row_version(
                type(self.instance), self.instance.pk, cleaned.get("row_version")
            )
            current = locked(type(self.instance).objects.filter(pk=self.instance.pk))
            if current is None or expected is None or get_revision_of_object(current) != expected:
                raise ValidationError(CHANGED_MEANWHILE)
            self.instance.version = get_revision_of_object(current)
        return cleaned


class VersionedListFormSet(BaseModelFormSet):
    """Checks the django-concurrency revision of every edited row in an editable changelist.

    Untouched rows that changed in the database are ignored. Conflicting rows are tagged
    with `form.conflict = True` and `form.current_row` so the template can keep the
    organizer's typed edits visible and highlight only the rows that changed elsewhere."""

    def __init__(self, *args, **kwargs):
        self.conflict = False
        self.conflicts: list[dict[str, object]] = []
        super().__init__(*args, **kwargs)

    def add_fields(self, form, index):
        super().add_fields(form, index)
        meta = self.model._meta
        editable = [name for name in form.fields if name not in (meta.pk.name, "DELETE")]
        form.fields[meta.pk.name] = forms.CharField(
            widget=forms.HiddenInput, initial=form.instance.pk
        )
        form.fields["row_version"] = forms.CharField(widget=forms.HiddenInput, required=False)
        form.conflict = False
        form.current_row = None
        if not self.is_bound:
            row = form.instance
            original = {
                name: _serialize_initial(meta.get_field(name).value_from_object(row))
                for name in editable
            }
            form.initial["row_version"] = signing.dumps(
                [str(row.pk), get_revision_of_object(row), original], salt=meta.label
            )
            return

        token = self.data.get(form.add_prefix("row_version"), "")
        try:
            pk, version, original = signing.loads(token, salt=meta.label)
            assert isinstance(version, int) and isinstance(original, dict)
            assert set(original) == set(editable)
            submitted_pk = str(self.data.get(form.add_prefix(meta.pk.name), ""))
            assert submitted_pk == pk
        except (signing.BadSignature, AssertionError, TypeError, ValueError):
            form.original_pk, form.original_version, form.original_valid = None, None, False
            return

        form.original_pk, form.original_version, form.original_valid = pk, version, True
        for name, value in original.items():
            form.initial[name] = _restore_initial(form.fields[name], value)
        form.initial.update({meta.pk.name: pk, "row_version": token})
        # Skip per-row model/constraint validation on untouched rows in editable lists.
        form.empty_permitted = True

    def full_clean(self):
        if self.is_bound:
            edited = [form for form in self.forms if not form.original_valid or form.has_changed()]
            if any(not form.original_valid for form in edited):
                self.conflict = True
                for form in edited:
                    if not form.original_valid:
                        form.conflict = True
            elif edited:
                pks = sorted({form.original_pk for form in edited})
                rows = {
                    str(row.pk): row
                    for row in self.model.objects.filter(pk__in=pks)
                    .order_by("pk")
                    .select_for_update()
                }
                conflicts: list[dict[str, object]] = []
                for form in edited:
                    row = rows.get(form.original_pk)
                    if row is None or get_revision_of_object(row) != form.original_version:
                        form.conflict = True
                        form.current_row = row
                        conflicts.append(
                            {
                                "pk": form.original_pk,
                                "deleted": row is None,
                                "row": row,
                                "label": str(row) if row is not None else str(form.original_pk),
                            }
                        )
                    else:
                        form.instance = row
                if conflicts:
                    self.conflict = True
                    self.conflicts = conflicts
        super().full_clean()

    def clean(self):
        if self.conflict:
            raise ValidationError(CHANGED_MEANWHILE, code="changed")
        super().clean()


class ConcurrentEditMixin:
    """ModelAdmin mixin wiring VersionedFormMixin and VersionedListFormSet."""

    change_list_template = "admin/signage/change_list_with_import.html"

    def get_exclude(self, request, obj=None):
        exclude = list(super().get_exclude(request, obj) or ())
        if "version" not in exclude:
            exclude.append("version")
        return exclude

    def get_form(self, request, obj=None, change=False, **kwargs):
        base = kwargs.get("form", self.form)
        if not issubclass(base, VersionedFormMixin):
            kwargs["form"] = type(f"Versioned{base.__name__}", (VersionedFormMixin, base), {})
        return super().get_form(request, obj, change=change, **kwargs)

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if (
            obj is None
            or not self.has_change_permission(request, obj)
            or "row_version" in flatten_fieldsets(fieldsets)
        ):
            return fieldsets
        return [*fieldsets, (None, {"fields": ("row_version",), "classes": ("hidden",)})]

    def get_changelist_formset(self, request, **kwargs):
        kwargs.setdefault("formset", VersionedListFormSet)
        return super().get_changelist_formset(request, **kwargs)

    def save_model(self, request, obj, form, change):
        try:
            super().save_model(request, obj, form, change)
        except RecordModifiedError as error:
            raise ValidationError(CHANGED_MEANWHILE) from error

    def changelist_view(self, request, extra_context=None):
        if request.method == "POST" and "_save" in request.POST:
            with transaction.atomic():
                return super().changelist_view(request, extra_context)
        return super().changelist_view(request, extra_context)
