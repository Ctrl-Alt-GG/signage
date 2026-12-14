"""Rows that two writers can change at the same time: organizers in the admin, and the YAML
import that runs on every start. Both read a row with a lock before they decide on it, so
neither writes over a change it has not seen; an admin page also refuses a change made over
one that was saved after the page was opened (see `ConcurrentEditMixin`)."""

from __future__ import annotations

from django import forms
from django.contrib.admin.utils import flatten_fieldsets
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import models, router, transaction
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext_lazy as _


def row_version(row: models.Model) -> str:
    """Identifies what a row holds, as stored: its fields and many-to-many relations. Any
    change to them, by anyone, gives another version."""
    meta = row._meta
    parts = [f"{field.attname}={field.value_to_string(row)}" for field in meta.concrete_fields]
    for field in meta.many_to_many:
        keys = sorted(str(obj.pk) for obj in getattr(row, field.name).all())
        parts.append(f"{field.name}={','.join(keys)}")
    return salted_hmac(meta.label, repr(parts), algorithm="sha256").hexdigest()[:24]


def locked[M: models.Model](queryset: models.QuerySet[M]) -> M | None:
    """The row of `queryset` as stored now, locked until the transaction ends: a writer that
    got there first has finished, and a later one waits."""
    return queryset.select_for_update().first()


CHANGED_MEANWHILE = _(
    "Someone else, or the content import, changed this since you opened the page, and saving "
    "would undo it. Open the page again to see the change, then make yours."
)


class RowVersionForm(forms.ModelForm):
    """Remembers what its row held when the page was opened, and refuses to save over a change
    made since. The row stays locked from that check until the change is saved."""

    row_version = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk is not None:
            self.fields["row_version"].initial = row_version(self.instance)

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk is not None:
            current = locked(type(self.instance)._default_manager.filter(pk=self.instance.pk))
            if current is None or row_version(current) != cleaned.get("row_version"):
                raise ValidationError(CHANGED_MEANWHILE, code="changed")
        return cleaned


class ConcurrentEditMixin:
    """For rows that organizers, and the content import that runs on every start, change at
    the same time: the change page refuses to save over a change it has not seen."""

    def get_form(self, request, obj=None, change=False, **kwargs):
        if obj is not None and self.has_change_permission(request, obj):
            base = kwargs.get("form") or self.form
            kwargs["form"] = type(f"RowVersioned{base.__name__}", (RowVersionForm, base), {})
        return super().get_form(request, obj, change=change, **kwargs)

    def get_fieldsets(self, request, obj=None):
        fieldsets = list(super().get_fieldsets(request, obj))
        if (
            obj is None
            or not self.has_change_permission(request, obj)
            or "row_version" in flatten_fieldsets(fieldsets)
        ):
            return fieldsets
        return [*fieldsets, (None, {"fields": ("row_version",), "classes": ("hidden",)})]

    change_list_template = "admin/signage/change_list_with_import.html"

    def get_queryset(self, request):
        relations = [field.name for field in self.model._meta.many_to_many]
        return super().get_queryset(request).prefetch_related(*relations)

    def get_changelist_formset(self, request, **kwargs):
        return super().get_changelist_formset(request, formset=VersionedList, **kwargs)

    def changelist_view(self, request, extra_context=None):
        # Django's own list transaction starts after validation, too late to take the locks.
        if request.method == "POST" and "_save" in request.POST:
            with transaction.atomic(using=router.db_for_write(self.model)):
                return super().changelist_view(request, extra_context)
        return super().changelist_view(request, extra_context)


class VersionedList(forms.BaseModelFormSet):
    """Measure intent against what was rendered. An untouched stale row is not an edit."""

    conflict = False

    def add_fields(self, form, index):
        super().add_fields(form, index)
        meta = self.model._meta
        row = form.instance
        # The formset already loaded the instances by ID. The signed ID and locked
        # comparison below replace ModelChoiceField's separate query for every row.
        form.fields[meta.pk.name] = forms.CharField(widget=forms.HiddenInput, initial=row.pk)
        form.fields["row_version"] = forms.CharField(widget=forms.HiddenInput)
        if not self.is_bound:
            original = {name: str(getattr(row, name)) for name in form._meta.fields}
            form.initial["row_version"] = signing.dumps(
                [str(row.pk), row_version(row), original], salt=meta.label
            )
            return

        token = self.data.get(form.add_prefix("row_version"), "")
        try:
            pk, version, original = signing.loads(token, salt=meta.label)
        except signing.BadSignature:
            self.conflict = True
            return
        if pk != self.data.get(form.add_prefix(meta.pk.name)) or set(original) != set(
            form._meta.fields
        ):
            self.conflict = True
            return
        form.original_version = version
        form.initial.update({name: form.fields[name].to_python(v) for name, v in original.items()})
        form.initial.update({meta.pk.name: pk, "row_version": token})
        form.empty_permitted = True

    def full_clean(self):
        if self.is_bound:
            changed = [form for form in self.forms if form.has_changed()]
            ids = [form.instance.pk for form in changed if not form.instance._state.adding]
            if len(set(ids)) != len(changed):
                self.conflict = True
            if ids and not self.conflict:
                locked_rows = (
                    self.get_queryset().filter(pk__in=ids).order_by("pk").select_for_update()
                )
                current = {row.pk: row for row in locked_rows}
                for form in changed:
                    row = current.get(form.instance.pk)
                    if row is None or row_version(row) != form.original_version:
                        self.conflict = True
                        break
                    form.instance = row
        super().full_clean()

    def clean(self):
        if self.conflict:
            raise ValidationError(CHANGED_MEANWHILE, code="changed")
        super().clean()
