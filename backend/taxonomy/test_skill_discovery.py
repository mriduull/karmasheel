"""Worker skill preview, confirmation and taxonomy integrity."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework.test import APITestCase

from profiles.models import WorkerProfile

from .models import Category, SkillAlias, SkillTag, Subcategory, UnmatchedSkillTerm
from .services import SkillMatcher, normalize_skill_phrase, preprocess_skill_phrase


class SkillDiscoveryTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Construction")
        cls.trade = Subcategory.objects.create(category=cls.category, name="Electrical")
        cls.skill = SkillTag.objects.create(subcategory=cls.trade, name="House Wiring")
        SkillAlias.objects.create(skill=cls.skill, phrase="Ghar Wiring")
        SkillAlias.objects.create(skill=cls.skill, phrase="Home Wiring")
        cls.other = SkillTag.objects.create(subcategory=cls.trade, name="Electrical Panel Wiring")
        SkillAlias.objects.create(skill=cls.other, phrase="Panel Wiring")
        cls.worker = get_user_model().objects.create_user(
            username="worker", phone_number="9800000012", role="WORKER",
        )
        cls.profile = WorkerProfile.objects.create(user=cls.worker)
        cls.worker_url = reverse("profiles:worker_me")

    def preview(self, *terms):
        response = self.client.post(
            reverse("taxonomy:infer_job_category"), {"required_skills": terms}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_both_examples_preview_and_save_the_same_active_id(self):
        phrases = ["wiring ghar", "wiring at house", "WIRING—at THE   House!", "wiring ghar ko"]
        with self.assertNumQueries(2):
            preview = self.preview(*phrases)
        self.assertEqual([row["term"] for row in preview["matched_terms"]], phrases)
        for row in preview["matched_terms"]:
            self.assertEqual(row["skill_id"], self.skill.pk)
            self.assertEqual(row["method"], "token_match")
            self.assertTrue(row["is_confident_match"])
            self.assertEqual(row["confidence"], 100)
            self.assertEqual([s["id"] for s in row["suggestions"]], [self.skill.pk, self.other.pk])
            self.assertEqual(row["suggestions"][1]["category"], self.category.name)
        self.client.force_authenticate(self.worker)
        response = self.client.patch(self.worker_url, {"skill_input": phrases}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([s["id"] for s in response.data["skills"]], [self.skill.pk])
        self.assertEqual(response.data["unmatched_terms"], [])
        self.assertFalse(UnmatchedSkillTerm.objects.exists())

    def test_full_preview_batch_does_not_repeat_taxonomy_queries_or_record_unknowns(self):
        with self.assertNumQueries(2):
            data = self.preview("Ghar Wiring", "House Wiring", *[f"unlikely input {n}" for n in range(18)])
        self.assertEqual([row["method"] for row in data["matched_terms"]], ["exact_alias", "exact_name"])
        self.assertTrue(all(len(row["suggestions"]) == 2 for row in data["matched_terms"]))
        self.assertEqual(data["suggested_terms"], [])
        self.assertFalse(UnmatchedSkillTerm.objects.exists())

    def test_ties_require_selection_and_never_contribute_to_category_inference(self):
        other = SkillTag.objects.create(subcategory=self.trade, name="Wiring House")
        data = self.preview("wiring at house")
        self.assertIsNone(data["category"])
        self.assertEqual(data["matched_terms"], [])
        possible = data["suggested_terms"][0]
        self.assertFalse(possible["is_confident_match"])
        self.assertEqual(
            [item["id"] for item in possible["suggestions"][:2]], [self.skill.pk, other.pk]
        )
        self.assertEqual(normalize_skill_phrase("wiring house").skill, other)
        self.client.force_authenticate(self.worker)
        response = self.client.patch(self.worker_url, {"skill_ids": [other.pk]}, format="json")
        self.assertEqual([s["id"] for s in response.data["skills"]], [other.pk])
        self.assertFalse(UnmatchedSkillTerm.objects.exists())

    def test_partial_prefix_typo_and_reversed_typo_surface_real_alternatives(self):
        SkillTag.objects.create(subcategory=self.trade, name="Ironing")
        for term in ("wir", "wiring", "wireing", "wiring ghr", "electrical wiring"):
            with self.subTest(term=term):
                data = self.preview(term)
                self.assertEqual(data["matched_terms"], [])
                row = data["suggested_terms"][0]
                self.assertIn(row["skill_id"], (self.skill.pk, self.other.pk))
                self.assertFalse(row["is_confident_match"])
                if term == "wiring ghr":
                    self.assertEqual(row["skill_id"], self.skill.pk)
                    self.assertGreater(row["confidence"], 90)

    def test_worker_can_reject_token_match_without_altering_other_selected_skills(self):
        self.client.force_authenticate(self.worker)
        self.profile.skills.add(self.other)
        response = self.client.patch(self.worker_url, {
            "skill_ids": [self.other.pk],
            "skill_review_input": ["wiring ghar", "WIRING-GHAR!"],
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([s["id"] for s in response.data["skills"]], [self.other.pk])
        term = UnmatchedSkillTerm.objects.get()
        self.assertEqual(term.raw_term, "wiring ghar")
        self.assertEqual(term.best_candidate, self.skill)
        self.assertEqual(term.occurrence_count, 1)
        self.assertEqual(term.submitted_by, self.worker)

    def test_unsafe_inputs_cannot_clear_confirmed_skills(self):
        self.client.force_authenticate(self.worker)
        self.profile.skills.add(self.skill)
        for payload in (
            {"skill_input": ["---"]}, {"skill_review_input": ["..."]},
            {"skill_ids": [2**65]}, {"skill_input": ["x" * 151]},
        ):
            with self.subTest(payload=payload):
                response = self.client.patch(self.worker_url, payload, format="json")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(list(self.profile.skills.all()), [self.skill])
        self.assertFalse(UnmatchedSkillTerm.objects.exists())

    def test_profile_and_review_writes_roll_back_together(self):
        self.client.force_authenticate(self.worker)
        self.profile.skills.add(self.skill)
        with patch("profiles.serializers.record_skill_for_review", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.client.patch(self.worker_url, {
                    "skill_ids": [self.other.pk], "skill_review_input": ["wiring ghar"]
                }, format="json")
        self.assertEqual(list(self.profile.skills.all()), [self.skill])

    def test_search_keeps_filters_and_never_combines_different_aliases(self):
        url = reverse("taxonomy:skills")
        for query in ("wiring ghar", "wiring at house", "wir gh", "ghar", "wiring_ghar"):
            response = self.client.get(url, {"search": query, "subcategory": self.trade.pk})
            self.assertEqual([row["id"] for row in response.data], [self.skill.pk])
        for query in ("ghar home", "---", "the at"):
            self.assertEqual(self.client.get(url, {"search": query}).data, [])
        self.assertEqual(self.client.get(url, {"search": "wiring", "subcategory": 999}).data, [])
        self.assertEqual(self.client.get(url, {"search": "x" * 151}).status_code, 400)
        self.assertEqual(self.client.get(url, {"subcategory": 2**65}).status_code, 400)
        self.skill.is_active = False
        self.skill.save()
        self.assertEqual(self.client.get(url, {"search": "wiring ghar"}).data, [])
        self.assertFalse(self.preview("wiring ghar")["matched_terms"])

    def test_negation_and_meaningless_queries_do_not_assign_skills(self):
        for phrase in ("can't electrical panel wiring", "not house wiring", "the at", "wire wiring wiring"):
            self.assertIsNone(normalize_skill_phrase(phrase, record_unmatched=False).skill)
        self.assertEqual(preprocess_skill_phrase("  घर-वायरिङ! "), "घर वायरिङ")

    def test_standalone_reordered_phrase_works_in_local_description_fallback(self):
        from .nlp_services import _deterministic_phrases
        for phrase in ("wiring ghar", "wiring at house"):
            matches, suppressed = _deterministic_phrases(phrase, SkillMatcher())
            self.assertEqual([row["id"] for row in matches], [self.skill.id])
            self.assertEqual(suppressed, [])
        self.assertEqual(_deterministic_phrases("not wiring at house", SkillMatcher())[0], [])

    def test_database_normalizes_spacing_and_scopes_case_insensitive_uniqueness(self):
        for model, fields in (
            (Category, {"name": " construction "}),
            (Subcategory, {"name": "ELECTRICAL", "category": self.category}),
            (SkillTag, {"name": "House   WIRING", "subcategory": self.trade}),
            (SkillAlias, {"skill": self.other, "phrase": " GHAR  wiring "}),
            (SkillAlias, {"skill": self.other, "phrase": "  "}),
        ):
            with self.subTest(model=model, fields=fields), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    model.objects.create(**fields)
        trade = Subcategory.objects.create(category=self.category, name="Events")
        skill = SkillTag.objects.create(subcategory=trade, name=" house   wiring ")
        skill.refresh_from_db()
        self.assertEqual(skill.name, "house wiring")
