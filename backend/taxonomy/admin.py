from django.contrib import admin

from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy

from .models import (
    DatasetAlias,
    Category,
    EscoDatasetRelease,
    EscoISCOGroup,
    EscoOccupation,
    EscoOccupationSkillRelation,
    EscoSkill,
    LocalOccupationEscoMapping,
    LocalSkillEscoMapping,
    SkillAlias,
    SkillTag,
    Subcategory,
    UnmatchedSkillTerm,
)


# Finds entries that are still shown in English.
MISSING_NEPALI_NAME = ("name_ne", admin.EmptyFieldListFilter)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "name_ne", "created_at")
    list_filter = (MISSING_NEPALI_NAME,)
    search_fields = ("name",)
    ordering = ("name",)
    readonly_fields = ("created_at",)


@admin.register(Subcategory)
class SubcategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "name_ne", "category", "created_at")
    list_filter = ("category", MISSING_NEPALI_NAME)
    search_fields = ("name", "category__name")
    ordering = ("category__name", "name")
    list_select_related = ("category",)
    autocomplete_fields = ("category",)
    readonly_fields = ("created_at",)


class SkillAliasInline(admin.TabularInline):
    """Lets an admin inspect and add aliases while viewing a skill,
    without duplicating SkillAlias's own standalone admin page (which
    stays useful for searching/filtering aliases across all skills)."""

    model = SkillAlias
    extra = 0
    fields = ("phrase", "language")


@admin.register(SkillTag)
class SkillTagAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "name_ne",
        "subcategory",
        "is_active",
        "created_at",
    )

    list_filter = (
        "is_active",
        "subcategory__category",
        "subcategory",
        MISSING_NEPALI_NAME,
    )

    search_fields = (
        "name",
        "subcategory__name",
        "subcategory__category__name",
    )

    ordering = ("subcategory__name", "name")

    list_select_related = ("subcategory", "subcategory__category")

    autocomplete_fields = ("subcategory",)

    readonly_fields = ("created_at",)

    inlines = [SkillAliasInline]


@admin.register(SkillAlias)
class SkillAliasAdmin(admin.ModelAdmin):
    list_display = ("phrase", "skill", "language", "created_at")
    list_filter = ("language",)
    search_fields = ("phrase", "skill__name")
    ordering = ("phrase",)
    list_select_related = ("skill",)
    autocomplete_fields = ("skill",)
    readonly_fields = ("created_at",)


@admin.action(description=gettext_lazy("Resolve using best candidate and create alias"))
def resolve_using_best_candidate(modeladmin, request, queryset):
    resolved = 0
    conflicts = 0

    for term in queryset.filter(best_candidate__isnull=False):
        existing_alias = SkillAlias.objects.filter(
            phrase__iexact=term.normalized_term
        ).first()

        if (
            existing_alias is not None
            and existing_alias.skill_id != term.best_candidate_id
        ):
            # Do not claim the term was resolved to one skill when the
            # normalization service will continue resolving that phrase to a
            # different existing alias. Leave it pending for explicit review.
            conflicts += 1
            continue

        if existing_alias is None:
            SkillAlias.objects.create(
                phrase=term.normalized_term,
                skill=term.best_candidate,
            )

        term.resolved_skill = term.best_candidate
        term.status = UnmatchedSkillTerm.Status.RESOLVED
        term.resolved_by = request.user
        term.save(update_fields=["resolved_skill", "status", "resolved_by", "updated_at"])
        resolved += 1

    message = _("Resolved %(count)d term(s).") % {"count": resolved}
    if conflicts:
        message += " " + _(
            "Skipped %(count)d alias conflict(s); those terms remain "
            "pending for review."
        ) % {"count": conflicts}
    modeladmin.message_user(request, message)


@admin.action(description=gettext_lazy("Reject selected unmatched terms"))
def reject_unmatched_terms(modeladmin, request, queryset):
    updated = queryset.filter(status=UnmatchedSkillTerm.Status.PENDING).update(
        status=UnmatchedSkillTerm.Status.REJECTED,
        resolved_by=request.user,
        resolved_skill=None,  # An earlier approval no longer holds.
        rejected_at=timezone.now(),
    )
    modeladmin.message_user(
        request, _("Rejected %(count)d term(s).") % {"count": updated}
    )


@admin.register(UnmatchedSkillTerm)
class UnmatchedSkillTermAdmin(admin.ModelAdmin):
    list_display = (
        "normalized_term",
        "occurrence_count",
        "best_candidate",
        "best_candidate_score",
        "status",
        "updated_at",
    )

    list_filter = ("status",)

    search_fields = ("raw_term", "normalized_term")

    date_hierarchy = "updated_at"

    list_select_related = ("best_candidate", "resolved_skill", "submitted_by", "resolved_by")

    autocomplete_fields = ("best_candidate", "resolved_skill")

    readonly_fields = (
        "raw_term",
        "normalized_term",
        "occurrence_count",
        "best_candidate",
        "best_candidate_score",
        "submitted_by",
        "rejected_at",
        "created_at",
        "updated_at",
    )

    actions = [resolve_using_best_candidate, reject_unmatched_terms]


class ImportedEscoAdmin(admin.ModelAdmin):
    """Imported source concepts are inspected here and changed by re-import only."""

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)


@admin.register(DatasetAlias)
class DatasetAliasAdmin(ImportedEscoAdmin):
    """Read only: a changed record could give a rollback an alias it does not own."""

    list_display = ("entry_id", "phrase", "skill", "status", "alias", "reason", "updated_at")
    list_filter = ("dataset", "status")
    search_fields = ("entry_id", "phrase", "skill__name", "alias__phrase")
    list_select_related = ("skill", "alias__skill")


@admin.register(EscoDatasetRelease)
class EscoDatasetReleaseAdmin(ImportedEscoAdmin):
    list_display = ("version", "language", "source_name", "imported_at")
    search_fields = ("version", "source_name")


@admin.register(EscoISCOGroup)
class EscoISCOGroupAdmin(ImportedEscoAdmin):
    list_display = ("code", "preferred_label", "release", "status")
    list_filter = ("release", "status")
    search_fields = ("code", "preferred_label", "concept_uri")
    list_select_related = ("release",)


@admin.register(EscoOccupation)
class EscoOccupationAdmin(ImportedEscoAdmin):
    list_display = ("preferred_label", "isco_group", "release", "status")
    list_filter = ("release", "status", "isco_group")
    search_fields = ("preferred_label", "concept_uri", "code", "labels__label")
    list_select_related = ("release", "isco_group")


@admin.register(EscoSkill)
class EscoSkillAdmin(ImportedEscoAdmin):
    list_display = ("preferred_label", "skill_type", "reuse_level", "release", "status")
    list_filter = ("release", "skill_type", "reuse_level", "status")
    search_fields = ("preferred_label", "concept_uri", "labels__label")
    list_select_related = ("release",)


@admin.register(EscoOccupationSkillRelation)
class EscoOccupationSkillRelationAdmin(ImportedEscoAdmin):
    list_display = ("occupation", "skill", "relation_type", "skill_type", "release")
    list_filter = ("release", "relation_type", "skill_type")
    search_fields = ("occupation__preferred_label", "skill__preferred_label")
    list_select_related = ("occupation", "skill", "release")


@admin.action(description=gettext_lazy("Approve selected ESCO mappings"))
def approve_esco_mappings(modeladmin, request, queryset):
    updated = queryset.exclude(status=LocalSkillEscoMapping.Status.REJECTED).update(
        status=LocalSkillEscoMapping.Status.APPROVED,
        reviewed_by=request.user,
        reviewed_at=timezone.now(),
    )
    modeladmin.message_user(
        request, _("Approved %(count)d mapping(s).") % {"count": updated}
    )


@admin.action(description=gettext_lazy("Reject selected ESCO mappings"))
def reject_esco_mappings(modeladmin, request, queryset):
    updated = queryset.update(
        status=LocalSkillEscoMapping.Status.REJECTED,
        reviewed_by=request.user,
        reviewed_at=timezone.now(),
    )
    modeladmin.message_user(
        request, _("Rejected %(count)d mapping(s).") % {"count": updated}
    )


@admin.register(LocalSkillEscoMapping)
class LocalSkillEscoMappingAdmin(admin.ModelAdmin):
    list_display = ("local_skill", "esco_skill", "mapping_type", "status", "suggestion_source", "updated_at")
    list_filter = ("status", "mapping_type", "suggestion_source", "match_method", "esco_skill__skill_type")
    search_fields = ("local_skill__name", "esco_skill__preferred_label", "evidence")
    list_select_related = ("local_skill", "esco_skill", "reviewed_by")
    autocomplete_fields = ("local_skill", "esco_skill")
    readonly_fields = ("match_method", "evidence", "created_at", "updated_at", "reviewed_by", "reviewed_at")
    actions = (approve_esco_mappings, reject_esco_mappings)


@admin.register(LocalOccupationEscoMapping)
class LocalOccupationEscoMappingAdmin(admin.ModelAdmin):
    list_display = ("local_subcategory", "esco_occupation", "status", "match_method", "updated_at")
    list_filter = ("status", "match_method")
    search_fields = ("local_subcategory__name", "esco_occupation__preferred_label", "evidence")
    list_select_related = ("local_subcategory", "esco_occupation", "reviewed_by")
    autocomplete_fields = ("local_subcategory", "esco_occupation")
    readonly_fields = ("match_method", "evidence", "created_at", "updated_at", "reviewed_by", "reviewed_at")
    actions = (approve_esco_mappings, reject_esco_mappings)
