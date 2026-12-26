from django.contrib import admin
from django.utils.translation import gettext_lazy

from .models import JobPost


@admin.register(JobPost)
class JobPostAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "employer",
        "category",
        "subcategory",
        "status",
        "work_type",
        "wage_type",
        "wage_amount",
        "application_deadline",
        "created_at",
    )

    list_filter = ("status", "work_type", "wage_type", "category", "subcategory")

    search_fields = (
        "title",
        "description",
        "employer__organization_name",
        "employer__user__username",
    )

    ordering = ("-created_at",)

    date_hierarchy = "created_at"

    list_select_related = ("employer", "employer__user", "category", "subcategory")

    autocomplete_fields = (
        "employer",
        "category",
        "subcategory",
        "required_skills",
        "preferred_skills",
    )

    readonly_fields = ("created_at", "updated_at")

    fieldsets = (
        (gettext_lazy("Ownership"), {"fields": ("employer", "title", "status")}),
        (gettext_lazy("Category"), {"fields": ("category", "subcategory", "required_skills", "preferred_skills")}),
        (gettext_lazy("Description"), {"fields": ("description",)}),
        (gettext_lazy("Location"), {"fields": ("address", "latitude", "longitude")}),
        (
            gettext_lazy("Terms"),
            {
                "fields": (
                    "required_experience_years",
                    "wage_type",
                    "wage_amount",
                    "work_type",
                    "scheduled_datetime",
                    "duration_days",
                    "number_of_workers_required",
                    "application_deadline",
                )
            },
        ),
        (gettext_lazy("Timestamps"), {"fields": ("created_at", "updated_at")}),
    )
