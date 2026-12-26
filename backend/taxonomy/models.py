from django.conf import settings
from django.db import models
from django.db.models.functions import Lower, Trim
from django.utils import timezone


class TaxonomyLabelField(models.CharField):
    """Keep display case while normalizing spacing on ordinary and bulk writes."""

    def to_python(self, value):
        value = super().to_python(value)
        return " ".join(value.split()) if value is not None else None


def nepali_name_field():
    """A display name only: people can search by it, but it never assigns a skill or is embedded."""
    return TaxonomyLabelField(
        "Nepali name",
        max_length=150,
        blank=True,
        default="",
        help_text="Shown in the Nepali interface. If empty, the English name is shown. "
        "It does not affect skill matching.",
    )


class Category(models.Model):
    """Broad work category, such as Construction and Repair."""

    name = TaxonomyLabelField(max_length=100)

    name_ne = nepali_name_field()

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(Lower(Trim("name")), name="unique_category_label"),
            models.CheckConstraint(condition=~models.Q(name=""), name="category_name_present"),
        ]

    def __str__(self) -> str:
        return self.name


class Subcategory(models.Model):
    """Specific occupational area within a category."""

    category = models.ForeignKey(
        Category,
        on_delete=models.CASCADE,
        related_name="subcategories",
    )

    name = TaxonomyLabelField(max_length=100)

    name_ne = nepali_name_field()

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["category__name", "name"]
        constraints = [
            models.UniqueConstraint(
                "category", Lower(Trim("name")), name="unique_subcategory_label",
            ),
            models.CheckConstraint(condition=~models.Q(name=""), name="subcategory_name_present"),
        ]

    def __str__(self) -> str:
        return f"{self.category.name} - {self.name}"


class SkillTag(models.Model):
    """Standardized skill used by worker profiles and job posts."""

    subcategory = models.ForeignKey(
        Subcategory,
        on_delete=models.CASCADE,
        related_name="skills",
    )

    name = TaxonomyLabelField(max_length=100)

    name_ne = nepali_name_field()

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["subcategory__name", "name"]
        constraints = [
            models.UniqueConstraint(
                "subcategory", Lower(Trim("name")), name="unique_skill_label",
            ),
            models.CheckConstraint(condition=~models.Q(name=""), name="skill_name_present"),
        ]

    def __str__(self) -> str:
        return self.name


class SkillAlias(models.Model):
    """Alternative English, Romanized Nepali or Nepali phrase that means the same skill."""

    class Language(models.TextChoices):
        UNSPECIFIED = "UNSPECIFIED", "Unspecified"
        ENGLISH = "EN", "English"
        NE_ROMANIZED = "NE_ROMANIZED", "Romanized Nepali"
        NEPALI = "NE", "Nepali (Devanagari)"

    skill = models.ForeignKey(
        SkillTag,
        on_delete=models.CASCADE,
        related_name="aliases",
    )

    phrase = TaxonomyLabelField(max_length=150)

    language = models.CharField(
        max_length=20,
        choices=Language.choices,
        default=Language.UNSPECIFIED,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["phrase"]
        verbose_name_plural = "skill aliases"
        constraints = [
            models.UniqueConstraint(Lower(Trim("phrase")), name="unique_skill_alias_label"),
            models.CheckConstraint(condition=~models.Q(phrase=""), name="skill_alias_present"),
        ]

    def __str__(self) -> str:
        return f"{self.phrase} → {self.skill.name}"


class DatasetAlias(models.Model):
    """What became of one entry of a curated alias file.

    The entry's ID in the file identifies it, never its text. Only a CREATED record
    may point to an alias, so an alias that existed before is never owned. Whether
    an administrator changed the alias is read by comparing it with this record; a
    CREATED record without an alias means that somebody deleted it.
    """

    class Status(models.TextChoices):
        CREATED = "CREATED", "Alias created by the loader"
        EXISTING = "EXISTING", "An equal alias already existed"
        DECLINED = "DECLINED", "Not loaded: administrator decision"
        ROLLED_BACK = "ROLLED_BACK", "Alias removed by a rollback"

    dataset = models.CharField(max_length=60)
    entry_id = models.CharField(max_length=60)
    status = models.CharField(max_length=20, choices=Status.choices)
    reason = models.CharField(max_length=200, blank=True, default="")

    # As loaded. Never updated when somebody edits the alias.
    phrase = TaxonomyLabelField(max_length=150)
    skill = models.ForeignKey(SkillTag, null=True, on_delete=models.SET_NULL, related_name="+")
    load_id = models.UUIDField(null=True)

    alias = models.OneToOneField(SkillAlias, null=True, on_delete=models.SET_NULL, related_name="dataset_entry")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["dataset", "entry_id"]
        verbose_name_plural = "dataset aliases"
        constraints = [
            models.UniqueConstraint(fields=["dataset", "entry_id"], name="unique_dataset_alias_entry"),
            models.CheckConstraint(
                condition=models.Q(status="CREATED") | models.Q(alias__isnull=True),
                name="dataset_alias_owns_only_created",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="CREATED") | models.Q(load_id__isnull=False),
                name="dataset_alias_created_has_load",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.dataset} {self.entry_id}: {self.phrase}"


class UnmatchedSkillTerm(models.Model):
    """Free-text skill phrase that the normalization service could not
    confidently match, kept for admin review."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        RESOLVED = "RESOLVED", "Resolved"
        REJECTED = "REJECTED", "Rejected"

    raw_term = models.CharField(max_length=150)

    normalized_term = models.CharField(
        max_length=150,
        unique=True,
    )

    occurrence_count = models.PositiveIntegerField(default=1)

    best_candidate = models.ForeignKey(
        SkillTag,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="unmatched_candidates",
    )

    best_candidate_score = models.FloatField(null=True, blank=True)

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="unmatched_skill_terms",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )

    resolved_skill = models.ForeignKey(
        SkillTag,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_from_unmatched",
    )

    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_unmatched_terms",
    )

    # Set by a rejection and kept when a user reopens the term. Only an
    # administrator who resolves the term to a skill clears it.
    rejected_at = models.DateTimeField(null=True, blank=True, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-occurrence_count", "-updated_at"]
        indexes = [models.Index(fields=["status"])]

    def save(self, *args, update_fields=None, **kwargs):
        """Keep the decision consistent, whichever way an administrator makes it."""
        if self.status == self.Status.REJECTED:
            self.resolved_skill = None
            self.rejected_at = self.rejected_at or timezone.now()
        elif self.status == self.Status.RESOLVED and self.resolved_skill_id:
            self.rejected_at = None
        if update_fields is not None and "status" in update_fields:
            update_fields = {*update_fields, "resolved_skill", "rejected_at"}
        super().save(*args, update_fields=update_fields, **kwargs)

    def __str__(self) -> str:
        return self.normalized_term


class EscoDatasetRelease(models.Model):
    """An immutable, versioned ESCO classification import."""

    version = models.CharField(max_length=40, unique=True)
    language = models.CharField(max_length=10, default="en")
    source_name = models.CharField(max_length=255)
    source_url = models.URLField(blank=True)
    license_name = models.CharField(max_length=100, blank=True)
    license_url = models.URLField(blank=True)
    manifest = models.JSONField(default=dict)
    imported_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-version"]

    def __str__(self) -> str:
        return f"ESCO {self.version} ({self.language})"


class EscoISCOGroup(models.Model):
    release = models.ForeignKey(EscoDatasetRelease, on_delete=models.PROTECT, related_name="isco_groups")
    concept_uri = models.URLField(max_length=500)
    code = models.CharField(max_length=10)
    preferred_label = models.CharField(max_length=500)
    status = models.CharField(max_length=30)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["release", "concept_uri"], name="unique_esco_isco_uri_release"),
            models.UniqueConstraint(fields=["release", "code"], name="unique_esco_isco_code_release"),
        ]
        indexes = [models.Index(fields=["preferred_label"], name="esco_isco_label_idx")]

    def __str__(self) -> str:
        return f"{self.code} — {self.preferred_label}"


class EscoOccupation(models.Model):
    release = models.ForeignKey(EscoDatasetRelease, on_delete=models.PROTECT, related_name="occupations")
    concept_uri = models.URLField(max_length=500)
    isco_group = models.ForeignKey(EscoISCOGroup, on_delete=models.PROTECT, related_name="occupations")
    preferred_label = models.CharField(max_length=500)
    status = models.CharField(max_length=30)
    modified_at = models.DateTimeField(null=True, blank=True)
    definition = models.TextField(blank=True)
    description = models.TextField(blank=True)
    scope_note = models.TextField(blank=True)
    code = models.CharField(max_length=50, blank=True)

    class Meta:
        ordering = ["preferred_label"]
        constraints = [
            models.UniqueConstraint(fields=["release", "concept_uri"], name="unique_esco_occupation_uri_release")
        ]
        indexes = [models.Index(fields=["preferred_label"], name="esco_occ_label_idx")]

    def __str__(self) -> str:
        return self.preferred_label


class EscoSkill(models.Model):
    class SkillType(models.TextChoices):
        KNOWLEDGE = "knowledge", "Knowledge"
        SKILL_COMPETENCE = "skill/competence", "Skill/competence"
        UNSPECIFIED = "", "Unspecified"

    release = models.ForeignKey(EscoDatasetRelease, on_delete=models.PROTECT, related_name="skills")
    concept_uri = models.URLField(max_length=500)
    preferred_label = models.CharField(max_length=500)
    skill_type = models.CharField(max_length=30, choices=SkillType.choices, blank=True)
    reuse_level = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=30)
    modified_at = models.DateTimeField(null=True, blank=True)
    definition = models.TextField(blank=True)
    description = models.TextField(blank=True)
    scope_note = models.TextField(blank=True)

    class Meta:
        ordering = ["preferred_label"]
        constraints = [
            models.UniqueConstraint(fields=["release", "concept_uri"], name="unique_esco_skill_uri_release")
        ]
        indexes = [
            models.Index(fields=["preferred_label"], name="esco_skill_label_idx"),
            models.Index(fields=["skill_type"], name="esco_skill_type_idx"),
        ]

    def __str__(self) -> str:
        return self.preferred_label


class EscoOccupationLabel(models.Model):
    class Kind(models.TextChoices):
        ALTERNATIVE = "alternative", "Alternative"
        HIDDEN = "hidden", "Hidden"

    occupation = models.ForeignKey(EscoOccupation, on_delete=models.CASCADE, related_name="labels")
    language = models.CharField(max_length=10, default="en")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    label = models.CharField(max_length=500)
    normalized_label = models.CharField(max_length=500, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["occupation", "language", "kind", "normalized_label"],
                name="unique_esco_occupation_label",
            )
        ]


class EscoSkillLabel(models.Model):
    class Kind(models.TextChoices):
        ALTERNATIVE = "alternative", "Alternative"
        HIDDEN = "hidden", "Hidden"

    skill = models.ForeignKey(EscoSkill, on_delete=models.CASCADE, related_name="labels")
    language = models.CharField(max_length=10, default="en")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    label = models.CharField(max_length=500)
    normalized_label = models.CharField(max_length=500, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["skill", "language", "kind", "normalized_label"],
                name="unique_esco_skill_label",
            )
        ]


class EscoOccupationSkillRelation(models.Model):
    class RelationType(models.TextChoices):
        ESSENTIAL = "essential", "Essential"
        OPTIONAL = "optional", "Optional"

    release = models.ForeignKey(EscoDatasetRelease, on_delete=models.PROTECT, related_name="occupation_skill_relations")
    occupation = models.ForeignKey(EscoOccupation, on_delete=models.CASCADE, related_name="skill_relations")
    skill = models.ForeignKey(EscoSkill, on_delete=models.CASCADE, related_name="occupation_relations")
    relation_type = models.CharField(max_length=20, choices=RelationType.choices)
    skill_type = models.CharField(max_length=30, choices=EscoSkill.SkillType.choices, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["release", "occupation", "skill", "relation_type"],
                name="unique_esco_occupation_skill_relation",
            )
        ]
        indexes = [
            models.Index(fields=["occupation", "relation_type"], name="esco_occ_relation_idx"),
            models.Index(fields=["skill", "relation_type"], name="esco_skill_relation_idx"),
        ]


class LocalSkillEscoMapping(models.Model):
    class Status(models.TextChoices):
        SUGGESTED = "suggested", "Suggested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        AMBIGUOUS = "ambiguous", "Ambiguous"

    class MappingType(models.TextChoices):
        EQUIVALENT = "equivalent", "Equivalent"
        BROADER = "broader", "ESCO is broader"
        NARROWER = "narrower", "ESCO is narrower"
        RELATED = "related", "Related"

    class SuggestionSource(models.TextChoices):
        DETERMINISTIC = "deterministic", "Deterministic"
        GEMINI = "gemini", "Gemini"

    local_skill = models.ForeignKey(SkillTag, on_delete=models.CASCADE, related_name="esco_mappings")
    esco_skill = models.ForeignKey(EscoSkill, on_delete=models.CASCADE, related_name="local_mappings")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUGGESTED)
    mapping_type = models.CharField(max_length=20, choices=MappingType.choices, default=MappingType.EQUIVALENT)
    suggestion_source = models.CharField(
        max_length=20, choices=SuggestionSource.choices, default=SuggestionSource.DETERMINISTIC
    )
    match_method = models.CharField(max_length=30)
    evidence = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_esco_skill_mappings"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["local_skill", "esco_skill"], name="unique_local_esco_skill_mapping")
        ]
        indexes = [models.Index(fields=["status"], name="local_esco_status_idx")]

    def __str__(self) -> str:
        return f"{self.local_skill} → {self.esco_skill} ({self.status})"


class LocalOccupationEscoMapping(models.Model):
    """Reviewable mapping from a local occupational subcategory to ESCO."""

    local_subcategory = models.ForeignKey(Subcategory, on_delete=models.CASCADE, related_name="esco_mappings")
    esco_occupation = models.ForeignKey(EscoOccupation, on_delete=models.CASCADE, related_name="local_mappings")
    status = models.CharField(max_length=20, choices=LocalSkillEscoMapping.Status.choices, default=LocalSkillEscoMapping.Status.SUGGESTED)
    match_method = models.CharField(max_length=30)
    evidence = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_esco_occupation_mappings"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["local_subcategory", "esco_occupation"], name="unique_local_esco_occupation_mapping"
            )
        ]
