import csv
import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from taxonomy.esco_services import (
    occupations_for_skill,
    search_esco_occupations,
    search_esco_skills,
    skills_for_occupation,
)
from taxonomy.models import (
    Category,
    EscoDatasetRelease,
    EscoOccupation,
    EscoOccupationSkillRelation,
    EscoSkill,
    LocalSkillEscoMapping,
    SkillAlias,
    SkillTag,
    Subcategory,
)
from jobs.models import JobPost
from profiles.models import EmployerProfile, WorkerProfile


HEADERS = {
    "ISCOGroups_en.csv": ["conceptType", "conceptUri", "code", "preferredLabel", "status", "altLabels", "inScheme", "description"],
    "occupations_en.csv": ["conceptType", "conceptUri", "iscoGroup", "preferredLabel", "altLabels", "hiddenLabels", "status", "modifiedDate", "regulatedProfessionNote", "scopeNote", "definition", "inScheme", "description", "code", "naceCode"],
    "skills_en.csv": ["conceptType", "conceptUri", "skillType", "reuseLevel", "preferredLabel", "altLabels", "hiddenLabels", "status", "modifiedDate", "scopeNote", "definition", "inScheme", "description"],
    "occupationSkillRelations_en.csv": ["occupationUri", "occupationLabel", "relationType", "skillType", "skillUri", "skillLabel"],
}


def write_dataset(root, *, duplicate_skill=False, missing_skill_reference=False, two_matching_skills=False):
    rows = {
        "ISCOGroups_en.csv": [{"conceptType": "ISCOGroup", "conceptUri": "http://example.test/isco/1", "code": "1", "preferredLabel": "Test group", "status": "released"}],
        "occupations_en.csv": [{"conceptType": "Occupation", "conceptUri": "http://example.test/occupation/1", "iscoGroup": "1", "preferredLabel": "Electrician", "altLabels": "wire worker\nelectrical worker", "hiddenLabels": "sparky", "status": "released", "modifiedDate": "2025-01-01T00:00:00Z", "code": "1.1"}],
        "skills_en.csv": [{"conceptType": "KnowledgeSkillCompetence", "conceptUri": "http://example.test/skill/1", "skillType": "skill/competence", "reuseLevel": "cross-sector", "preferredLabel": "House wiring", "altLabels": "wire houses\ndomestic wiring", "hiddenLabels": "home wiring", "status": "released", "modifiedDate": "2025-01-01T00:00:00Z"}],
        "occupationSkillRelations_en.csv": [
            {"occupationUri": "http://example.test/occupation/1", "occupationLabel": "Electrician", "relationType": "essential", "skillType": "skill/competence", "skillUri": "http://example.test/skill/1", "skillLabel": "House wiring"},
            {"occupationUri": "http://example.test/occupation/1", "occupationLabel": "Electrician", "relationType": "optional", "skillType": "skill/competence", "skillUri": "http://example.test/skill/2" if two_matching_skills else "http://example.test/skill/1", "skillLabel": "Domestic wiring"},
        ],
    }
    if two_matching_skills:
        rows["skills_en.csv"].append({"conceptType": "KnowledgeSkillCompetence", "conceptUri": "http://example.test/skill/2", "skillType": "knowledge", "reuseLevel": "sector-specific", "preferredLabel": "Domestic wiring", "altLabels": "House wiring", "status": "released", "modifiedDate": "2025-01-01T00:00:00Z"})
    if duplicate_skill:
        rows["skills_en.csv"].append({**rows["skills_en.csv"][0], "preferredLabel": "Conflicting label"})
    if missing_skill_reference:
        rows["occupationSkillRelations_en.csv"][0]["skillUri"] = "http://example.test/skill/missing"
    for filename, fieldnames in HEADERS.items():
        with (root / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows[filename])


class EscoImportTests(TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "v9.9.9" / "raw"
        self.path.mkdir(parents=True)
        write_dataset(self.path)

    def tearDown(self):
        self.tempdir.cleanup()

    def import_dataset(self, **kwargs):
        output = io.StringIO()
        call_command("import_esco", dataset_path=self.path, stdout=output, **kwargs)
        return output.getvalue()

    def test_valid_import_preserves_relationship_types_and_multiline_labels(self):
        self.import_dataset()
        occupation = EscoOccupation.objects.get()
        skill = EscoSkill.objects.get()
        self.assertEqual(set(occupation.labels.values_list("label", flat=True)), {"wire worker", "electrical worker", "sparky"})
        self.assertEqual(set(skill.labels.values_list("label", flat=True)), {"wire houses", "domestic wiring", "home wiring"})
        self.assertEqual(set(EscoOccupationSkillRelation.objects.values_list("relation_type", flat=True)), {"essential", "optional"})

    def test_import_is_idempotent(self):
        self.import_dataset()
        counts = (EscoDatasetRelease.objects.count(), EscoOccupation.objects.count(), EscoSkill.objects.count(), EscoOccupationSkillRelation.objects.count())
        self.import_dataset()
        self.assertEqual(counts, (EscoDatasetRelease.objects.count(), EscoOccupation.objects.count(), EscoSkill.objects.count(), EscoOccupationSkillRelation.objects.count()))

    def test_dry_run_validates_without_writes(self):
        output = self.import_dataset(dry_run=True)
        self.assertIn("no database writes", output)
        self.assertFalse(EscoDatasetRelease.objects.exists())

    def test_conflicting_duplicate_concept_is_rejected(self):
        write_dataset(self.path, duplicate_skill=True)
        with self.assertRaisesRegex(CommandError, "conflicting duplicate concept URI"):
            self.import_dataset()

    def test_missing_relationship_reference_is_rejected(self):
        write_dataset(self.path, missing_skill_reference=True)
        with self.assertRaisesRegex(CommandError, "unknown skill URI"):
            self.import_dataset()

    def test_transaction_rolls_back_if_mapping_stage_fails(self):
        with patch("taxonomy.management.commands.import_esco.build_local_skill_mappings", side_effect=RuntimeError("stop")):
            with self.assertRaisesRegex(RuntimeError, "stop"):
                self.import_dataset()
        self.assertFalse(EscoDatasetRelease.objects.exists())
        self.assertFalse(EscoOccupation.objects.exists())

    def test_local_taxonomy_identity_is_preserved_and_exact_match_is_not_autoapproved(self):
        category = Category.objects.create(name="Construction")
        subcategory = Subcategory.objects.create(category=category, name="Electrical")
        local = SkillTag.objects.create(subcategory=subcategory, name="House wiring")
        original_pk = local.pk
        self.import_dataset()
        local.refresh_from_db()
        mapping = LocalSkillEscoMapping.objects.get(local_skill=local)
        self.assertEqual(local.pk, original_pk)
        self.assertEqual(mapping.status, LocalSkillEscoMapping.Status.SUGGESTED)

    def test_existing_worker_and_job_skill_relationships_are_preserved(self):
        category = Category.objects.create(name="Construction")
        subcategory = Subcategory.objects.create(category=category, name="Electrical")
        local = SkillTag.objects.create(subcategory=subcategory, name="House wiring")
        worker_user = get_user_model().objects.create_user(
            username="esco_worker", phone_number="9800000001", role="WORKER"
        )
        employer_user = get_user_model().objects.create_user(
            username="esco_employer", phone_number="9800000002", role="EMPLOYER"
        )
        worker = WorkerProfile.objects.create(user=worker_user)
        employer = EmployerProfile.objects.create(user=employer_user, organization_name="Test")
        worker.skills.add(local)
        job = JobPost.objects.create(
            employer=employer,
            title="Wiring job",
            category=category,
            subcategory=subcategory,
            description="Wire a house",
            address="Kathmandu",
            latitude="27.700000",
            longitude="85.300000",
            wage_amount="1000.00",
        )
        job.required_skills.add(local)
        job.preferred_skills.add(local)

        self.import_dataset()

        self.assertEqual(list(worker.skills.values_list("pk", flat=True)), [local.pk])
        self.assertEqual(list(job.required_skills.values_list("pk", flat=True)), [local.pk])
        self.assertEqual(list(job.preferred_skills.values_list("pk", flat=True)), [local.pk])

    def test_approved_mapping_is_preserved_on_reimport(self):
        category = Category.objects.create(name="Construction")
        subcategory = Subcategory.objects.create(category=category, name="Electrical")
        local = SkillTag.objects.create(subcategory=subcategory, name="House wiring")
        self.import_dataset()
        mapping = LocalSkillEscoMapping.objects.get(local_skill=local)
        mapping.status = LocalSkillEscoMapping.Status.APPROVED
        mapping.save(update_fields=["status"])
        self.import_dataset()
        mapping.refresh_from_db()
        self.assertEqual(mapping.status, LocalSkillEscoMapping.Status.APPROVED)

    def test_ambiguous_exact_labels_require_review(self):
        write_dataset(self.path, two_matching_skills=True)
        category = Category.objects.create(name="Construction")
        subcategory = Subcategory.objects.create(category=category, name="Electrical")
        local = SkillTag.objects.create(subcategory=subcategory, name="House wiring")
        self.import_dataset()
        self.assertEqual(LocalSkillEscoMapping.objects.filter(local_skill=local).count(), 2)
        self.assertEqual(set(LocalSkillEscoMapping.objects.filter(local_skill=local).values_list("status", flat=True)), {LocalSkillEscoMapping.Status.AMBIGUOUS})

    def test_verified_local_alias_can_supply_exact_mapping_evidence(self):
        category = Category.objects.create(name="Construction")
        subcategory = Subcategory.objects.create(category=category, name="Electrical")
        local = SkillTag.objects.create(subcategory=subcategory, name="Residential electrical work")
        SkillAlias.objects.create(skill=local, phrase="House wiring", language=SkillAlias.Language.ENGLISH)
        self.import_dataset()
        self.assertIn("House wiring", LocalSkillEscoMapping.objects.get(local_skill=local).evidence)

    def test_search_and_bidirectional_relationship_services(self):
        self.import_dataset()
        occupation = EscoOccupation.objects.get()
        skill = EscoSkill.objects.get()
        self.assertEqual(list(search_esco_occupations("wire worker")), [occupation])
        self.assertEqual(list(search_esco_skills("domestic wiring")), [skill])
        self.assertEqual(skills_for_occupation(occupation, relation_type="essential").get().skill, skill)
        self.assertEqual(occupations_for_skill(skill, relation_type="optional").get().occupation, occupation)
