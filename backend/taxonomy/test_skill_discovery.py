"""Worker skill preview, confirmation and taxonomy integrity."""

from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.urls import reverse
from rapidfuzz import fuzz
from rest_framework.test import APITestCase

from profiles.models import WorkerProfile

from .contextual_validation import is_unsupported_specialization
from .models import Category, SkillAlias, SkillTag, Subcategory, UnmatchedSkillTerm
from .nlp_provider import NLPProviderError
from .nlp_schemas import ExtractedSkill, MultilingualExtraction
from .nlp_services import analyze_occupational_text
from .services import (
    SkillMatcher, get_similar_skill_suggestions, normalize_skill_phrase, preprocess_skill_phrase,
)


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
        for phrase in ("wiring ghar", "wiring house"):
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

    def analyze(self, text, *skills):
        provider = Mock(spec=["extract", "disambiguate_batch"])
        provider.extract.return_value = MultilingualExtraction(language="en", skills=[
            ExtractedSkill(phrase=phrase, normalized_english=english, requirement="claimed",
                           evidence="explicit", negated=negated)
            for phrase, english, negated in skills
        ])
        provider.disambiguate_batch.return_value = Mock(selections=[])
        result = analyze_occupational_text(text, provider=provider)
        provider.extract.assert_called_once()
        return result

    def test_a_denial_kept_in_the_skill_name_still_blocks_that_skill(self):
        # The matcher refuses negated phrases, but the denied skill must stay known.
        denied = ("house wiring", "no house wiring", True)
        self.assertIsNone(normalize_skill_phrase("no house wiring", record_unmatched=False).skill)
        self.assertEqual(
            normalize_skill_phrase("no house wiring", record_unmatched=False, for_denial=True).skill, self.skill)
        with patch("taxonomy.nlp_services._deterministic_phrases", return_value=([{"id": self.skill.pk}], [])):
            result = self.analyze("I cannot do house wiring", denied)
        self.assertEqual(result["local_skill_suggestions"], [])

    def test_a_negated_ranking_is_not_reused_for_an_ordinary_lookup(self):
        matcher = SkillMatcher()
        self.assertEqual(matcher.match("no house wiring", for_denial=True).skill, self.skill)
        self.assertIsNone(matcher.match("no house wiring").skill)

    def test_a_reordered_match_from_the_provider_passes_the_equivalence_check(self):
        claim = ("Wiring house", "wiring house", False)
        with patch("taxonomy.nlp_services._deterministic_phrases", return_value=([], [])):
            accepted = self.analyze("Wiring house", claim)
            with patch("taxonomy.nlp_services._is_equivalent_name", return_value=False) as check:
                refused = self.analyze("Wiring house", claim)
        self.assertEqual([(s["id"], s["method"]) for s in accepted["local_skill_suggestions"]],
                         [(self.skill.pk, "token_match")])
        check.assert_called_once()
        self.assertEqual(refused["local_skill_suggestions"], [])

    def test_lexical_ranking_for_semantic_retrieval_ignores_the_assignment_rules(self):
        labels = {self.skill: ("house wiring", "ghar wiring", "home wiring"),
                  self.other: ("electrical panel wiring", "panel wiring")}
        for phrase in ("wiring house", "no house wiring", "electrical wiring"):
            with self.subTest(phrase=phrase):
                expected = {skill: max(fuzz.ratio(phrase, label) for label in names) for skill, names in labels.items()}
                self.assertEqual(dict(get_similar_skill_suggestions(phrase)), expected)

    def analyze_offline(self, text):
        """What the standalone fallback offers when no provider answers."""
        provider = Mock(spec=["extract", "disambiguate_batch"])
        provider.extract.side_effect = NLPProviderError("offline")
        return analyze_occupational_text(text, provider=provider)

    def test_a_reordered_alias_needs_the_same_evidence_as_the_alias(self):
        # Shipped alias: "connecting electricity" does not state the house in House Wiring.
        SkillAlias.objects.create(skill=self.skill, phrase="bijuli jodan", language="NE_ROMANIZED")
        for phrase in ("bijuli jodan", "jodan bijuli", "Jodan Bijuli!"):
            with self.subTest(phrase=phrase):
                self.assertTrue(is_unsupported_specialization(phrase, phrase, self.skill.name))
                result = self.analyze_offline(phrase)
                self.assertEqual(result["local_skill_suggestions"], [])
                self.assertEqual([term.casefold().rstrip("!") for term in result["unresolved_terms"]], [phrase.casefold().rstrip("!")])
        # A provider answer that adds the house does not bring it back.
        result = self.analyze("jodan bijuli", ("jodan bijuli", "house wiring", False))
        self.assertEqual(result["local_skill_suggestions"], [])

    def test_supported_reordered_phrases_are_still_offered(self):
        SkillAlias.objects.create(skill=self.other, phrase="switchboard fitting")
        for phrase, skill in (
            ("wiring ghar", self.skill), ("wiring of house", self.skill), ("fitting switchboard", self.other),
        ):
            with self.subTest(phrase=phrase):
                result = self.analyze_offline(phrase)
                self.assertEqual([(s["id"], s["method"]) for s in result["local_skill_suggestions"]], [(skill.pk, "token_match")])

    def test_a_reordered_place_is_not_a_specialization(self):
        # "At house" says where the work is. A worker can still pick the skill in the skill box.
        phrase = "wiring at house"
        self.assertTrue(is_unsupported_specialization(phrase, phrase, self.skill.name))
        self.assertEqual(self.analyze_offline(phrase)["local_skill_suggestions"], [])
        self.assertEqual(self.preview(phrase)["matched_terms"][0]["skill_id"], self.skill.pk)

    def test_the_fallback_refuses_a_match_that_fails_the_equivalence_check(self):
        with patch("taxonomy.nlp_services._is_equivalent_name", return_value=False):
            self.assertEqual(self.analyze_offline("wiring ghar")["local_skill_suggestions"], [])

    def test_negated_reordered_phrases_are_not_offered(self):
        for phrase in ("not wiring at house", "wiring ghar aaudaina", "no wiring ghar"):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.analyze_offline(phrase)["local_skill_suggestions"], [])

    def test_exact_names_and_aliases_are_still_offered_as_exact_text(self):
        for phrase in ("House Wiring", "ghar wiring", "home wiring"):
            with self.subTest(phrase=phrase):
                result = self.analyze_offline(phrase)
                self.assertEqual([(s["id"], s["method"]) for s in result["local_skill_suggestions"]], [(self.skill.pk, "exact_text")])
