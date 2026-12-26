from django import forms
from django.contrib import admin
from django.core.files.uploadedfile import UploadedFile
from django.utils.translation import gettext as _, gettext_lazy

from config.admin_language import translate_message

from .models import EmployerProfile, WorkerProfile
from .photo_storage import discard_rolled_back_photos
from .photos import InvalidPhoto, PhotoProcessingBusy, normalize_photo_upload


class WorkerProfileAdminForm(forms.ModelForm):
    """Process photos like the API does when staff upload them."""

    class Meta:
        model = WorkerProfile
        fields = "__all__"

    def clean_profile_photo(self):
        photo = self.cleaned_data.get("profile_photo")
        # An unchanged photo is the stored file and a cleared one is False.
        if isinstance(photo, UploadedFile):
            try:
                return normalize_photo_upload(photo)
            except InvalidPhoto as exc:
                raise forms.ValidationError(translate_message(exc.args[0])) from exc
            except PhotoProcessingBusy as exc:
                raise forms.ValidationError(
                    _("Photos are busy right now. Try again in a few seconds.")
                ) from exc
        return photo


@admin.register(WorkerProfile)
class WorkerProfileAdmin(admin.ModelAdmin):
    form = WorkerProfileAdminForm

    list_display = (
        "user",
        "address",
        "profile_photo",
        "is_available",
        "experience_years",
        "expected_wage",
        "preferred_travel_radius_km",
        "created_at",
    )

    list_filter = ("is_available",)

    search_fields = (
        "user__username",
        "user__email",
        "user__phone_number",
        "address",
    )

    ordering = ("-created_at",)

    date_hierarchy = "created_at"

    list_select_related = ("user",)

    autocomplete_fields = ("user", "skills")

    readonly_fields = ("created_at", "updated_at")

    def changeform_view(self, request, *args, **kwargs):
        # The transaction can still roll back after the photo has been written.
        if request.method != "POST":
            return super().changeform_view(request, *args, **kwargs)
        with discard_rolled_back_photos(self.model):
            return super().changeform_view(request, *args, **kwargs)

    fieldsets = (
        (gettext_lazy("Account"), {"fields": ("user",)}),
        (gettext_lazy("Profile"), {"fields": ("profile_photo",)}),
        (gettext_lazy("Location"), {"fields": ("address", "latitude", "longitude")}),
        (
            gettext_lazy("Work profile"),
            {
                "fields": (
                    "skills",
                    "experience_years",
                    "is_available",
                    "expected_wage",
                    "preferred_travel_radius_km",
                    "transport_preference",
                )
            },
        ),
        (gettext_lazy("Timestamps"), {"fields": ("created_at", "updated_at")}),
    )


@admin.action(description=gettext_lazy("Mark selected employers as verified"))
def mark_verified(modeladmin, request, queryset):
    updated = queryset.update(verification_status=EmployerProfile.VerificationStatus.VERIFIED)
    modeladmin.message_user(
        request, _("Marked %(count)d employer(s) as verified.") % {"count": updated}
    )


@admin.action(description=gettext_lazy("Mark selected employers as pending review"))
def mark_pending(modeladmin, request, queryset):
    updated = queryset.update(verification_status=EmployerProfile.VerificationStatus.PENDING)
    modeladmin.message_user(
        request, _("Marked %(count)d employer(s) as pending review.") % {"count": updated}
    )


@admin.action(description=gettext_lazy("Mark selected employers as rejected"))
def mark_rejected(modeladmin, request, queryset):
    updated = queryset.update(verification_status=EmployerProfile.VerificationStatus.REJECTED)
    modeladmin.message_user(
        request, _("Marked %(count)d employer(s) as rejected.") % {"count": updated}
    )


@admin.register(EmployerProfile)
class EmployerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "organization_name",
        "address",
        "pan_vat_number",
        "verification_status",
        "created_at",
    )

    list_filter = ("verification_status",)

    def get_changelist_formset(self, request, **kwargs):
        """Name the boxes in the list, which only have a column heading above them."""
        formset = super().get_changelist_formset(request, **kwargs)
        for field in formset.form.base_fields.values():
            field.widget.attrs["aria-label"] = field.label
        return formset

    list_editable = (
        "organization_name",
        "address",
        "pan_vat_number",
        "verification_status",
    )

    search_fields = (
        "organization_name",
        "user__username",
        "user__email",
        "user__phone_number",
        "pan_vat_number",
    )

    ordering = ("-created_at",)

    date_hierarchy = "created_at"

    list_select_related = ("user",)

    autocomplete_fields = ("user",)

    readonly_fields = ("created_at", "updated_at")

    fieldsets = (
        (gettext_lazy("Account"), {"fields": ("user", "organization_name")}),
        (gettext_lazy("Location"), {"fields": ("address", "latitude", "longitude")}),
        (gettext_lazy("Verification"), {"fields": ("pan_vat_number", "verification_status")}),
        (gettext_lazy("Timestamps"), {"fields": ("created_at", "updated_at")}),
    )

    actions = [mark_verified, mark_pending, mark_rejected]
