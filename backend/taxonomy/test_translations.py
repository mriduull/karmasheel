"""Nepali display names: loading them, returning them, and keeping them out of matching."""

import json
import re
from io import StringIO
from tempfile import NamedTemporaryFile

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from config.api_messages import message, skill_reference
from jobs.models import JobPost
from profiles.models import EmployerProfile, WorkerProfile
from taxonomy.embeddings.corpus import build_local_skill_corpus, corpus_content_hash
from taxonomy.management.commands.seed_taxonomy import DEFAULT_DATA_FILE, load_taxonomy_data
from taxonomy.models import Category, SkillAlias, SkillTag, Subcategory
from taxonomy.services import SkillMatcher, normalize_skill_phrase
from taxonomy.test_semantic_integration import Provider, SemanticIndexTestCase, skill
from taxonomy.translations import DEFAULT_TRANSLATIONS_FILE, read_translations, with_nepali_names

User = get_user_model()
MODELS = (Category, Subcategory, SkillTag)


def names(model):
    return dict(model.objects.values_list("pk", "name_ne"))


class TranslationFileTests(TestCase):
    """The versioned file itself."""

    @classmethod
    def setUpTestData(cls):
        cls.data = json.loads(DEFAULT_TRANSLATIONS_FILE.read_text(encoding="utf-8"))
        cls.translations = read_translations(DEFAULT_TRANSLATIONS_FILE)

    def test_covers_exactly_the_seeded_taxonomy(self):
        expected = {model: set() for model in MODELS}
        for category in load_taxonomy_data(DEFAULT_DATA_FILE):
            expected[Category].add((category["name"],))
            for subcategory in category["subcategories"]:
                path = (category["name"], subcategory["name"])
                expected[Subcategory].add(path)
                expected[SkillTag].update((*path, item["name"]) for item in subcategory["skills"])

        for model in MODELS:
            with self.subTest(model.__name__):
                self.assertEqual({path for path, _ in self.translations[model].values()}, expected[model])
        self.assertEqual([len(expected[model]) for model in MODELS], [15, 61, 376])

    def test_every_name_is_nepali_and_distinct(self):
        for model in MODELS:
            found = [name for _, name in self.translations[model].values()]
            self.assertEqual(len(found), len(set(found)), "Two entries would look the same.")
            for name in found:
                self.assertRegex(name, re.compile("[\u0900-\u097f]"))

    def test_is_marked_as_a_draft(self):
        self.assertEqual(self.data["status"], "draft")


class LoadTranslationsTests(TestCase):
    def setUp(self):
        self.construction = Category.objects.create(name="Construction")
        self.vehicles = Category.objects.create(name="Vehicles")
        self.masonry = Subcategory.objects.create(category=self.construction, name="Masonry")
        self.body_work = Subcategory.objects.create(category=self.vehicles, name="Body Work")
        # The same skill name in two trades.
        self.wall = SkillTag.objects.create(subcategory=self.masonry, name="Finishing")
        self.car = SkillTag.objects.create(subcategory=self.body_work, name="Finishing", is_active=False)
        SkillAlias.objects.create(skill=self.wall, phrase="wall finishing")

    def data(self):
        return {"categories": [
            {"name": "construction", "name_ne": "निर्माण", "subcategories": [
                {"name": "Masonry", "name_ne": "डकर्मीको काम", "skills": [
                    {"name": " finishing ", "name_ne": "भित्ताको  फिनिसिङ"}]}]},
            {"name": "Vehicles", "name_ne": "गाडी", "subcategories": [
                {"name": "Body Work", "name_ne": "गाडीको बडी", "skills": [
                    {"name": "Finishing", "name_ne": "गाडीको फिनिसिङ"}]}]},
        ]}

    def load(self, data=None, *args):
        output = StringIO()
        with NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as file:
            json.dump(self.data() if data is None else data, file)
            file.flush()
            call_command("load_taxonomy_translations", *args, file=file.name, stdout=output)
        return output.getvalue()

    def test_same_skill_name_in_two_trades_gets_its_own_translation(self):
        output = self.load()

        self.assertEqual(names(SkillTag), {self.wall.pk: "भित्ताको फिनिसिङ", self.car.pk: "गाडीको फिनिसिङ"})
        self.assertIn("Coverage: 6 of 6", output)

    def test_only_the_nepali_names_change(self):
        def rest():
            return [
                [{k: v for k, v in row.items() if k != "name_ne"} for row in model.objects.order_by("pk").values()]
                for model in (*MODELS, SkillAlias)
            ]

        before = rest()
        self.load()
        self.assertEqual(rest(), before)

    def test_second_run_changes_nothing(self):
        self.load()
        before = [names(model) for model in MODELS]
        with self.assertNumQueries(5):  # A savepoint and one read per level.
            output = self.load()
        self.assertEqual([names(model) for model in MODELS], before)
        self.assertIn("Skills: 2 of 2 have a Nepali name (0 added, 0 replaced, 2 unchanged", output)

    def test_dry_run_reports_without_saving(self):
        output = self.load(None, "--dry-run")
        self.assertIn("nothing was saved", output)
        self.assertIn("(2 added", output)
        self.assertEqual(set(names(SkillTag).values()), {""})

    def test_edited_names_are_kept_unless_replacing(self):
        SkillTag.objects.filter(pk=self.wall.pk).update(name_ne="मेरो नाम")

        output = self.load()
        self.assertEqual(names(SkillTag)[self.wall.pk], "मेरो नाम")
        self.assertEqual(names(SkillTag)[self.car.pk], "गाडीको फिनिसिङ")
        self.assertIn("1 kept as edited", output)
        self.assertIn("  Construction > Masonry > Finishing", output)

        self.assertIn("1 replaced", self.load(None, "--replace"))
        self.assertEqual(names(SkillTag)[self.wall.pk], "भित्ताको फिनिसिङ")

    def test_reports_entries_that_exist_on_one_side_only(self):
        SkillTag.objects.create(subcategory=self.masonry, name="Pointing")
        data = self.data()
        data["categories"][0]["subcategories"][0]["skills"].append({"name": "Gone", "name_ne": "छैन"})

        output = self.load(data)
        self.assertRegex(output, r"No Nepali name[^\n]*:\n  Construction > Masonry > Pointing\n")
        self.assertRegex(output, r"not in the taxonomy:\n  construction > Masonry > Gone\n")
        self.assertIn("Coverage: 6 of 7", output)

    def test_an_empty_translation_is_missing_and_erases_nothing(self):
        SkillTag.objects.filter(pk=self.wall.pk).update(name_ne="मेरो नाम")
        data = self.data()
        for category in data["categories"]:
            category["subcategories"][0]["skills"][0]["name_ne"] = " "

        output = self.load(data, "--replace")
        self.assertEqual(names(SkillTag), {self.wall.pk: "मेरो नाम", self.car.pk: ""})
        self.assertIn("  Vehicles > Body Work > Finishing", output)

    def test_refuses_unclear_files_and_saves_nothing(self):
        duplicate = self.data()
        duplicate["categories"][1]["subcategories"][0]["skills"].append({"name": "FINISHING", "name_ne": "अर्को"})
        too_long = self.data()
        too_long["categories"][1]["name_ne"] = "क" * 151
        unnamed = self.data()
        unnamed["categories"][1]["subcategories"][0]["skills"] = ["Finishing"]
        for data, problem in (
            (duplicate, "Listed more than once: Vehicles > Body Work > FINISHING"),
            (too_long, "too long: Vehicles"),
            (unnamed, "needs a 'name'"),
            ({}, "must be a list"),
            ([], "must be a list"),
        ):
            with self.subTest(problem), self.assertRaisesRegex(CommandError, problem):
                self.load(data)
        with self.assertRaisesRegex(CommandError, "Cannot read"):
            call_command("load_taxonomy_translations", file="/does/not/exist.json", stdout=StringIO())
        self.assertEqual(set(names(Category).values()), {""})

    def test_refuses_a_path_that_fits_several_entries(self):
        # SQLite and PostgreSQL compare these as different names; a reader would not.
        other = SkillTag.objects.create(subcategory=self.masonry, name="Straße")
        same = SkillTag.objects.create(subcategory=self.masonry, name="Strasse")
        data = self.data()
        data["categories"][0]["subcategories"][0]["skills"].append({"name": "Strasse", "name_ne": "सडक"})

        with self.assertRaisesRegex(CommandError, f"several entries: IDs {other.pk}, {same.pk}"):
            self.load(data)
        self.assertEqual(set(names(Category).values()), {""})


class SeededTaxonomyTests(TestCase):
    """The real taxonomy and file: complete coverage, and no effect on matching."""

    def snapshot(self):
        matcher = SkillMatcher()
        phrases = (
            "House Wiring", "ghar wiring", "wiring house", "hous wiring", "pipe", "cooking",
            *SkillTag.objects.order_by("pk").values_list("name", flat=True)[::12],
        )
        results = [normalize_skill_phrase(phrase, record_unmatched=False, matcher=matcher) for phrase in phrases]
        return {
            "corpus": corpus_content_hash(build_local_skill_corpus()),
            "matches": [(r.skill, r.method, r.confidence, r.candidate) for r in results],
            "suggestions": [matcher.suggestions(phrase) for phrase in phrases],
            "search": [list(matcher.search(phrase)) for phrase in phrases],
        }

    def test_full_coverage_without_changing_matching_or_the_corpus(self):
        call_command("seed_taxonomy", stdout=StringIO())
        before = self.snapshot()
        output = StringIO()
        call_command("load_taxonomy_translations", stdout=output)

        self.assertIn("Coverage: 452 of 452", output.getvalue())
        self.assertNotIn(">", output.getvalue())
        self.assertEqual(self.snapshot(), before)

        # A Nepali name is not an alias: people can search by it, but it assigns nothing.
        for name in ("घरमा बिजुलीको तार जडान", "पाइप जडान", "नेपाली खाना पकाउने"):
            self.assertTrue(SkillTag.objects.filter(name_ne=name).exists())
            self.assertIsNone(normalize_skill_phrase(name, record_unmatched=False).skill)
            self.assertIn(name, [skill.name_ne for skill in SkillMatcher().search(name)])

        # Seeding again keeps them.
        call_command("seed_taxonomy", stdout=StringIO())
        self.assertFalse(SkillTag.objects.filter(name_ne="").exists())


class SemanticIndexTests(SemanticIndexTestCase):
    def test_an_existing_index_and_the_provider_request_stay_the_same(self):
        phrase = "नेपाली खाना पकाउन"

        def run():
            provider = Provider(
                [skill(phrase, "cook Nepali food")], choices={phrase: ("Nepali Cuisine Cooking", "equivalent")}
            )
            return self.analyze("म नेपाली खाना पकाउन सक्छु", provider), provider.batches

        before = run()
        for model in MODELS:
            for row in model.objects.all():
                model.objects.filter(pk=row.pk).update(name_ne=f"नेपाली खाना {row.pk}")
        after = run()

        self.assertEqual(after[0]["semantic_retrieval"], "used")  # A stale index would be "unavailable".
        self.assertEqual(after, before)
        self.assertEqual(len(after[1]), 1)
        self.assertNotIn("name_ne", str(after))


class ApiTests(APITestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Construction", name_ne="निर्माण")
        self.subcategory = Subcategory.objects.create(category=self.category, name="Electrical", name_ne="बिजुलीको काम")
        self.wiring = SkillTag.objects.create(subcategory=self.subcategory, name="House Wiring", name_ne="घरको तार जडान")
        self.repair = SkillTag.objects.create(subcategory=self.subcategory, name="Fan Repair")
        self.employer = EmployerProfile.objects.create(
            user=User.objects.create_user("boss", password="x", role="EMPLOYER", phone_number="9800000001"),
            verification_status=EmployerProfile.VerificationStatus.VERIFIED,
        )
        self.worker = WorkerProfile.objects.create(
            user=User.objects.create_user("hand", password="x", role="WORKER", phone_number="9800000002")
        )
        self.worker.skills.add(self.wiring)
        self.job = JobPost.objects.create(
            employer=self.employer, category=self.category, subcategory=self.subcategory, title="Job",
            description="d", address="a", latitude="27.7", longitude="85.3", wage_amount="1000",
        )
        self.job.required_skills.set([self.wiring, self.repair])
        self.summary = {
            "id": self.wiring.pk, "name": "House Wiring", "name_ne": "घरको तार जडान",
            "category": "Construction", "category_ne": "निर्माण",
            "subcategory": "Electrical", "subcategory_ne": "बिजुलीको काम",
        }
        self.job_names = {
            "category_name": "Construction", "category_name_ne": "निर्माण",
            "subcategory_name": "Electrical", "subcategory_name_ne": "बिजुलीको काम",
        }

    def get(self, url, user=None):
        self.client.force_authenticate(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def test_taxonomy_endpoints(self):
        self.assertEqual(self.get("/api/taxonomy/categories/")[0]["name_ne"], "निर्माण")
        self.assertEqual(self.get("/api/taxonomy/subcategories/")[0]["name_ne"], "बिजुलीको काम")
        skills = {row["name"]: row["name_ne"] for row in self.get("/api/taxonomy/skills/")}
        self.assertEqual(skills, {"House Wiring": "घरको तार जडान", "Fan Repair": ""})
        [tree] = self.get("/api/taxonomy/tree/")
        self.assertEqual(tree["name_ne"], "निर्माण")
        self.assertEqual(tree["subcategories"][0]["name_ne"], "बिजुलीको काम")
        self.assertEqual(tree["subcategories"][0]["skills"][1]["name_ne"], "घरको तार जडान")

    def test_profiles_jobs_and_recommendations(self):
        worker, employer, job = self.worker.user, self.employer.user, self.job.pk
        self.assertEqual(self.get("/api/profiles/worker/me/", worker)["skills"], [self.summary])

        for url, user in ((f"/api/jobs/{job}/", employer), (f"/api/jobs/{job}/", None)):
            body = self.get(url, user)
            self.assertLessEqual(self.job_names.items(), body.items())
            self.assertIn(self.summary, body["required_skills"])
        self.assertEqual(self.get(f"/api/jobs/{job}/candidates/", employer)[0]["skills"], [self.summary])

        [match] = self.get("/api/recommendations/jobs/", worker)
        self.assertLessEqual(self.job_names.items(), match["job"].items())
        self.assertEqual(match["skill"]["matched_required_skills"], [self.summary])
        [match] = self.get(f"/api/recommendations/jobs/{job}/workers/", employer)
        self.assertEqual(match["worker"]["skills"], [self.summary])

    def test_job_inference(self):
        response = self.client.post(
            "/api/taxonomy/infer-job-category/",
            {"title": "", "description": "", "required_skills": ["House Wiring", "wiring work"]},
            format="json",
        ).json()
        self.assertLessEqual(self.job_names.items(), response.items())
        [term] = response["matched_terms"]
        self.assertEqual((term["skill_name"], term["skill_name_ne"]), ("House Wiring", "घरको तार जडान"))
        self.assertLessEqual(self.summary.items(), term["suggestions"][0].items())

    def test_analysis_names_local_skills_but_not_esco_labels(self):
        analysis = {
            "local_skill_suggestions": [{"id": self.wiring.pk, "name": "House Wiring"}],
            "local_skill_review_suggestions": [{"id": 999999, "name": "Deleted"}],
            "esco_skill_suggestions": [{"concept_uri": "u", "preferred_label": "House Wiring"}],
        }
        result = with_nepali_names(analysis)
        self.assertEqual(result["local_skill_suggestions"][0]["name_ne"], "घरको तार जडान")
        self.assertEqual(result["local_skill_suggestions"][0]["subcategory_ne"], "बिजुलीको काम")
        self.assertEqual(result["local_skill_review_suggestions"][0]["name_ne"], "")
        self.assertEqual(result["esco_skill_suggestions"], analysis["esco_skill_suggestions"])
        self.assertNotIn("name_ne", analysis["local_skill_suggestions"][0])
        self.assertEqual(with_nepali_names({"x": 1}), {"x": 1})

    def test_message_parameters(self):
        self.assertEqual(skill_reference(self.wiring)["name_ne"], "घरको तार जडान")
        self.assertEqual(skill_reference(self.repair), {"id": self.repair.pk, "name": "Fan Repair"})
        text = message("match_missing_required_skills", skills=[skill_reference(self.wiring)])
        self.assertEqual(text, "Missing required skill(s): House Wiring.")

    def test_admin_can_edit_and_find_untranslated_entries(self):
        self.client.force_authenticate(None)
        self.client.force_login(User.objects.create_superuser("root", password="x", phone_number="9800000009"))
        url = reverse("admin:taxonomy_skilltag_changelist")
        page = self.client.get(url, {"name_ne__isempty": 1})
        self.assertContains(page, "Fan Repair")
        self.assertNotContains(page, "घरको तार जडान")

        response = self.client.post(
            reverse("admin:taxonomy_skilltag_change", args=[self.repair.pk]),
            {
                "subcategory": self.subcategory.pk, "name": "Fan Repair", "name_ne": " पङ्खा  मर्मत ", "is_active": "on",
                "aliases-TOTAL_FORMS": 0, "aliases-INITIAL_FORMS": 0,
            },
        )
        self.assertRedirects(response, url)
        self.repair.refresh_from_db()
        self.assertEqual((self.repair.name, self.repair.name_ne), ("Fan Repair", "पङ्खा मर्मत"))


class MigrationTests(TransactionTestCase):
    def test_earlier_rejections_are_kept(self):
        def migrate(name):
            executor = MigrationExecutor(connection)
            executor.migrate([("taxonomy", name)])
            return executor.loader.project_state([("taxonomy", name), ("accounts", accounts)]).apps

        graph = MigrationExecutor(connection).loader.graph
        latest, accounts = graph.leaf_nodes("taxonomy"), graph.leaf_nodes("accounts")[0][1]
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        old = migrate("0009_dataset_alias")
        user = old.get_model("accounts", "User").objects.create(username="boss", phone_number="9800000001")
        tag = old.get_model("taxonomy", "SkillTag").objects.create(name="Task", subcategory=old.get_model(
            "taxonomy", "Subcategory").objects.create(name="Trade", category=old.get_model(
                "taxonomy", "Category").objects.create(name="Work")))
        for term, values in {
            "rejected": {"status": "REJECTED", "resolved_skill": tag},
            "reopened": {"status": "PENDING", "resolved_by": user},
            "new": {"status": "PENDING"},
            "resolved": {"status": "RESOLVED", "resolved_skill": tag, "resolved_by": user},
        }.items():
            old.get_model("taxonomy", "UnmatchedSkillTerm").objects.create(raw_term=term, normalized_term=term, **values)
        rows = migrate("0010_unmatched_term_rejected_at").get_model("taxonomy", "UnmatchedSkillTerm").objects
        self.assertEqual(
            {row.normalized_term: (row.status, row.rejected_at is not None, row.resolved_skill_id) for row in rows.all()},
            {"rejected": ("REJECTED", True, None), "reopened": ("PENDING", True, None),
             "new": ("PENDING", False, None), "resolved": ("RESOLVED", False, tag.pk)},
        )

    def test_forward_and_reverse_keep_every_row(self):
        def migrate(name):
            executor = MigrationExecutor(connection)
            executor.migrate([("taxonomy", name)])
            return executor.loader.project_state([("taxonomy", name)]).apps

        latest = MigrationExecutor(connection).loader.graph.leaf_nodes("taxonomy")
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))

        def rows(apps):
            return [
                [{k: v for k, v in row.items() if k != "name_ne"}
                 for row in apps.get_model("taxonomy", name).objects.order_by("pk").values()]
                for name in ("Category", "Subcategory", "SkillTag", "SkillAlias")
            ]

        old = migrate("0006_normalize_taxonomy_labels")
        category = old.get_model("taxonomy", "Category").objects.create(name="Work")
        subcategory = old.get_model("taxonomy", "Subcategory").objects.create(category=category, name="Trade")
        tag = old.get_model("taxonomy", "SkillTag").objects.create(subcategory=subcategory, name="Task")
        old.get_model("taxonomy", "SkillAlias").objects.create(skill=tag, phrase="kaam")
        before = rows(old)

        new = migrate("0007_nepali_display_names")
        self.assertEqual(rows(new), before)
        self.assertEqual(new.get_model("taxonomy", "SkillTag").objects.get().name_ne, "")
        new.get_model("taxonomy", "SkillTag").objects.update(name_ne="काम")
        self.assertEqual(rows(migrate("0006_normalize_taxonomy_labels")), before)
