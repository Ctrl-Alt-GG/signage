"""Content import forms and their permission checks in the admin."""

from decimal import DecimalException

import yaml
from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.translation import gettext_lazy as _

from signage.content import lint
from signage.content.safe_yaml import load_yaml


class YamlImportForm(forms.Form):
    file = forms.FileField(label=_("YAML file"))
    overwrite = forms.BooleanField(
        required=False,
        initial=False,
        label=_("Overwrite rows edited in the admin, and bring back rows deleted there"),
    )
    prune = forms.BooleanField(
        required=False,
        initial=False,
        label=_("Remove seeded rows that are not in this file"),
        help_text=_(
            "Only for a complete file. Rows created or edited in the admin are never removed."
        ),
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]
        # The parser reads the whole file into memory, and more than that for a file
        # built to expand.
        if upload.size > settings.SIGNAGE_IMPORT_MAX_BYTES:
            raise ValidationError(_("The file is too large to be one of the content files."))
        return upload


class YamlImportMixin:
    """Adds an "Import from YAML" button and view to a model admin. Subclasses set
    `yaml_loader` to a function taking the parsed document and returning a Report, and
    `yaml_linter` to the content lint for that file, which runs before anything is saved."""

    yaml_loader = None
    yaml_linter = None
    yaml_name = ""
    change_list_template = "admin/signage/change_list_with_import.html"

    def can_import(self, request) -> bool:
        """An import creates rows and replaces them, so it takes the rights to do both."""
        return self.has_add_permission(request) and self.has_change_permission(request)

    def get_urls(self):
        urls = super().get_urls()
        info = self.model._meta.app_label, self.model._meta.model_name
        custom = [
            path(
                "import-yaml/",
                self.admin_site.admin_view(self.import_yaml_view),
                name="{}_{}_import_yaml".format(*info),
            )
        ]
        return [*custom, *urls]

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        if self.can_import(request):
            info = self.model._meta.app_label, self.model._meta.model_name
            extra_context["import_yaml_url"] = reverse("admin:{}_{}_import_yaml".format(*info))
            extra_context["import_yaml_name"] = self.yaml_name
        return super().changelist_view(request, extra_context=extra_context)

    def import_yaml_view(self, request):
        if not self.can_import(request):
            raise PermissionDenied
        form = YamlImportForm(request.POST or None, request.FILES or None)
        preview_report = None
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["prune"] and not self.has_delete_permission(request):
                raise PermissionDenied
            upload = form.cleaned_data["file"]
            dry_run = "preview" in request.POST
            try:
                text = upload.read().decode("utf-8")
                lint.lint_text(text, upload.name)
                data = load_yaml(text) or {}
                if not isinstance(data, dict):
                    raise lint.LintError(_("the top level must be a mapping"))
                self.lint_yaml(data)
                if dry_run:
                    with transaction.atomic():
                        preview_report = self.run_yaml_loader(
                            data,
                            overwrite=form.cleaned_data["overwrite"],
                            prune=form.cleaned_data["prune"],
                        )
                        transaction.set_rollback(True)
                else:
                    report = self.run_yaml_loader(
                        data,
                        overwrite=form.cleaned_data["overwrite"],
                        prune=form.cleaned_data["prune"],
                    )
            except (
                lint.LintError,
                yaml.YAMLError,
                ValidationError,
                UnicodeDecodeError,
                # A file of another shape than the lint expects, and what the database
                # refuses. The loaders run in a transaction, so nothing is half saved.
                AttributeError,
                KeyError,
                TypeError,
                ValueError,
                DecimalException,
                DatabaseError,
            ) as error:
                form.add_error("file", _("Import failed: %(error)s") % {"error": error})
            else:
                if not dry_run:
                    messages.success(request, report.summary())
                    for item in report.removed:
                        messages.warning(request, _("Removed %(item)s") % {"item": item})
                    for item in report.skipped:
                        messages.warning(request, _("Skipped %(item)s") % {"item": item})
                    for warning in report.warnings:
                        messages.warning(request, warning)
                    info = self.model._meta.app_label, self.model._meta.model_name
                    return redirect("admin:{}_{}_changelist".format(*info))
        context = {
            **self.admin_site.each_context(request),
            "form": form,
            "preview_report": preview_report,
            "opts": self.model._meta,
            "title": _("Import %(name)s from YAML") % {"name": self.yaml_name},
        }
        return TemplateResponse(request, "admin/signage/import_yaml.html", context)

    def run_yaml_loader(self, data, *, overwrite, prune):
        return type(self).yaml_loader(data, overwrite=overwrite, prune=prune)

    def lint_yaml(self, data):
        linter = type(self).yaml_linter
        if linter is not None:
            linter(data)
