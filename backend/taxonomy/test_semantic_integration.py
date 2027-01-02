"""Semantic retrieval inside the NLP pipeline.

Indexes are synthetic, the encoder is a lookup table and providers are fakes:
no model, network or real index is used.
"""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from django.conf import settings
from django.test import TestCase, override_settings

from taxonomy import semantic_candidates
from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.corpus import build_esco_skill_corpus, build_local_skill_corpus
from taxonomy.embeddings.errors import EmbeddingModelUnavailableError
from taxonomy.embeddings.index import build_index, load_index
from taxonomy.groq_provider import GroqProvider
from taxonomy.models import (
    Category, EscoDatasetRelease, EscoISCOGroup, EscoOccupation, EscoSkill, SkillAlias, SkillTag, Subcategory,
)
from taxonomy.nlp_provider import NLPUnavailableError
from taxonomy.nlp_schemas import (
    BoundedCandidateSelection, CandidateSelectionBatch, ExtractedOccupation, ExtractedSkill, MultilingualExtraction,
)
from taxonomy.nlp_services import MAX_DISAMBIGUATION_CHARS, MAX_DISAMBIGUATION_REQUESTS, analyze_occupational_text
from taxonomy.test_groq_provider import CONFIG as GROQ_CONFIG, response

LOCAL = ("House Wiring", "Nepali Cuisine Cooking", "Pipe Fitting", "Leak Repair", "Electrical Repair",
         "General Cooking", "Car Driving", "Clothing Alteration")
ESCO = ("prepare fish dishes", "carry out repair of motorcycles", "drive vehicles", "fit piping systems",
        "alter garments", "alter clothes")
# Query text -> the passage it should land nearest to.
NEAREST = {
    "cook Nepali food": "Nepali Cuisine Cooking", "नेपाली खाना पकाउन": "Nepali Cuisine Cooking",
    "fit water pipes": "Pipe Fitting", "stop water leaks": "Leak Repair",
    "motorcycle repair": "Electrical Repair", "wiring": "House Wiring", "cook fish": "General Cooking",
    "alter garments": "Clothing Alteration", "alter clothes": "Clothing Alteration",
}


def skill(phrase, english=None, **values):
    return ExtractedSkill(**{"phrase": phrase, "normalized_english": english or phrase,
                             "requirement": "claimed", "evidence": "explicit", **values})


class Provider:
    """Answers each request with ``choices[phrase] = (label or raw identifier, relation)``."""

    def __init__(self, skills=(), occupations=(), choices=None, batch_error=None):
        self.extraction = MultilingualExtraction(language="mixed", skills=list(skills), occupations=list(occupations))
        self.choices, self.batch_error = choices or {}, batch_error
        self.extract_calls, self.batches = 0, []

    def extract(self, text, *, context):
        self.extract_calls += 1
        return self.extraction

    def disambiguate_batch(self, requests, *, context):
        self.batches.append(requests)
        if self.batch_error:
            raise self.batch_error
        selections = []
        for request in requests:
            wanted, relation = self.choices.get(request["phrase"], (None, "none"))
            labels = {c["label"]: c["identifier"] for c in request["candidates"]}
            selections.append(BoundedCandidateSelection(
                request_key=request["request_key"], selected_identifier=labels.get(wanted, wanted),
                relation=relation, rationale="test",
            ))
        return CandidateSelectionBatch(selections=selections)

    def labels(self, phrase):
        return [c["label"] for r in self.batches[0] if r["phrase"] == phrase for c in r["candidates"]]


class Encoder:
    def __init__(self, vectors):
        self.vectors, self.calls = vectors, []

    def embed_queries(self, texts):
        self.calls.append(list(texts))
        other = np.full(len(LOCAL) + len(ESCO), 0.1, dtype=np.float32)
        return np.array([self.vectors.get(NEAREST.get(text), other) for text in texts], dtype=np.float32)


class SemanticIndexTestCase(TestCase):
    """Synthetic taxonomy, indexes and encoder."""

    @classmethod
    def setUpTestData(cls):
        subcategory = Subcategory.objects.create(category=Category.objects.create(name="Work"), name="General")
        cls.skills = {name: SkillTag.objects.create(subcategory=subcategory, name=name) for name in LOCAL}
        cls.release = EscoDatasetRelease.objects.create(version="test", source_name="test")
        cls.esco = {label: EscoSkill.objects.create(
            release=cls.release, concept_uri=f"http://example.test/skill/{number}", preferred_label=label,
            skill_type="skill/competence", status="released",
        ) for number, label in enumerate(ESCO)}
        group = EscoISCOGroup.objects.create(release=cls.release, concept_uri="http://example.test/isco/1", code="1",
                                             preferred_label="Workers", status="released")
        for label in ("cook", "head cook"):
            EscoOccupation.objects.create(release=cls.release, concept_uri=f"http://example.test/occupation/{label[:4]}",
                                          isco_group=group, preferred_label=label, status="released")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        dimension = len(LOCAL) + len(ESCO)
        embeddings = {**settings.EMBEDDINGS, "ENABLED": True, "INDEX_DIR": str(self.root), "EMBEDDING_DIM": dimension}
        override = override_settings(EMBEDDINGS=embeddings)
        override.enable()
        self.addCleanup(override.disable)
        semantic_candidates.reset_cache()
        self.addCleanup(semantic_candidates.reset_cache)
        self.vectors = dict(zip((*LOCAL, *ESCO), np.eye(dimension, dtype=np.float32) + 0.01))
        for corpus, documents, release in (
            ("local_skill", build_local_skill_corpus(), "local"), ("esco_skill", build_esco_skill_corpus(), "ESCO test"),
        ):
            build_index(corpus_type=corpus, documents=documents, config=EmbeddingConfig.from_settings(),
                        vectors=np.array([self.vectors[d.display_name] for d in documents]),
                        taxonomy_or_esco_release=release)
        self.encoder = Encoder(self.vectors)
        patcher = patch("taxonomy.embeddings.service.get_service", return_value=self.encoder)
        self.get_service = patcher.start()
        self.addCleanup(patcher.stop)

    def analyze(self, text, provider, context="worker"):
        return analyze_occupational_text(text, context=context, provider=provider)

    def names(self, result, key="local_skill_suggestions"):
        return [item["name"] for item in result[key]]


class SharedNameTests(SemanticIndexTestCase):
    """A name of two skills assigns neither, but denying it still holds both back."""

    def setUp(self):
        super().setUp()
        for name, phrase in (("Pipe Fitting", "पुर्\u200dयाउने काम"), ("Leak Repair", "पुर्याउने काम")):
            SkillAlias.objects.create(skill=self.skills[name], phrase=phrase, language=SkillAlias.Language.NEPALI)

    def test_claimed_and_denied(self):
        for name in ("Pipe Fitting", "Leak Repair"):
            with self.subTest(name):
                claimed = self.analyze("म पुर्याउने काम गर्छु", Provider([skill("पुर्याउने काम")]))
                self.assertEqual(self.names(claimed), [])
                self.assertIn("पुर्याउने काम", claimed["unresolved_terms"])
                # The denied name may mean the skill that the other claim leads to.
                claim, denial = skill(name.lower()), skill("deliver", "पुर्याउने काम", negated=True)
                for skills in ([claim, denial], [denial, claim]):
                    denied = self.analyze(f"I do {name.lower()} but I cannot deliver", Provider(skills))
                    self.assertEqual(self.names(denied), [], denied)


class NepaliPassageTests(SemanticIndexTestCase):
    """An alias in Devanagari may only answer queries in Devanagari."""

    def test_english_queries_do_not_see_nepali_passages(self):
        phrase, english = "नेपाली खाना पकाउने", "cook Nepali food"
        before = semantic_candidates.retrieve_skill_candidates([(english, english)])
        alias = "अर्को काम"
        other = next(record for name, record in self.skills.items() if name != "Nepali Cuisine Cooking")
        SkillAlias.objects.create(skill=other, phrase=alias, language=SkillAlias.Language.NEPALI)
        # The alias passage is the perfect answer to both queries.
        wanted = self.encoder.embed_queries([english])[0]
        documents = build_local_skill_corpus()
        build_index(
            corpus_type="local_skill", documents=documents, config=EmbeddingConfig.from_settings(),
            vectors=np.array([wanted if d.text == alias else self.vectors[d.display_name] for d in documents]),
            taxonomy_or_esco_release="local",
        )
        semantic_candidates.reset_cache()
        self.assertEqual(semantic_candidates.retrieve_skill_candidates([(english, english)]), before)
        with patch.object(self.encoder, "embed_queries", side_effect=lambda texts: np.array([wanted] * len(texts))):
            _, [found] = semantic_candidates.retrieve_skill_candidates([(phrase, english)])
        self.assertIn(other, found.local)


class SemanticIntegrationTests(SemanticIndexTestCase):
    # -- resolution --------------------------------------------------------

    def test_nepali_food_cooking_resolves_to_the_local_skill(self):
        phrase = "नेपाली खाना पकाउन"
        provider = Provider([skill(phrase, "cook Nepali food")], choices={phrase: ("Nepali Cuisine Cooking", "equivalent")})
        result = self.analyze("म नेपाली खाना पकाउन सक्छु", provider)
        [suggestion] = result["local_skill_suggestions"]
        self.assertEqual((suggestion["id"], suggestion["method"], suggestion["requirement"], suggestion["input_phrase"]),
                         (self.skills["Nepali Cuisine Cooking"].pk, "semantic_disambiguation", "claimed", phrase))
        self.assertEqual((result["unresolved_terms"], result["semantic_retrieval"], result["requires_confirmation"]),
                         ([], "used", True))
        self.assertEqual(self.encoder.calls, [[phrase, "cook Nepali food"]])
        self.assertEqual(provider.batches[0][0]["normalized_english"], "cook Nepali food")
        self.assertEqual(provider.labels(phrase)[0], "Nepali Cuisine Cooking")

    def test_pipe_fitting_and_leak_repair_share_one_call_and_keep_requirements(self):
        provider = Provider(
            [skill("fit water pipes", requirement="required"), skill("stop water leaks", requirement="preferred")],
            choices={"fit water pipes": ("Pipe Fitting", "equivalent"), "stop water leaks": ("Leak Repair", "equivalent")},
        )
        result = self.analyze("Must fit water pipes. Preferred: stop water leaks.", provider, context="job")
        self.assertEqual([(s["name"], s["requirement"]) for s in result["local_skill_suggestions"]],
                         [("Pipe Fitting", "required"), ("Leak Repair", "preferred")])
        self.assertEqual((provider.extract_calls, len(provider.batches), len(self.encoder.calls)), (1, 1, 1))

    def test_motorcycle_repair_has_no_local_equivalent(self):
        provider = Provider([skill("motorcycle repair")])
        result = self.analyze("I do motorcycle repair", provider)
        self.assertIn("Electrical Repair", provider.labels("motorcycle repair"))
        self.assertEqual((result["local_skill_suggestions"], result["esco_skill_suggestions"]), ([], []))
        self.assertEqual(result["unresolved_terms"], ["motorcycle repair"])

    def test_esco_only_equivalent_never_satisfies_a_local_requirement(self):
        with patch.dict(NEAREST, {"motorcycle repair": "carry out repair of motorcycles"}):
            result = self.analyze("I do motorcycle repair", Provider(
                [skill("motorcycle repair")],
                choices={"motorcycle repair": ("carry out repair of motorcycles", "equivalent")},
            ))
        [suggestion] = result["esco_skill_suggestions"]
        self.assertEqual((suggestion["confirmation_eligible"], suggestion["exact_requirement_eligible"]), (True, False))
        self.assertEqual(result["local_skill_suggestions"], [])

    def test_exact_esco_match_does_not_hide_the_local_equivalent(self):
        for phrase in ("alter garments", "alter clothes"):
            with self.subTest(phrase=phrase):
                provider = Provider([skill(phrase)], choices={phrase: ("Clothing Alteration", "equivalent")})
                result = self.analyze(f"I {phrase}", provider)
                self.assertEqual(self.names(result), ["Clothing Alteration"])
                [esco] = result["esco_skill_suggestions"]
                self.assertEqual((esco["preferred_label"], esco["exact_requirement_eligible"]), (phrase, False))
                self.assertEqual((result["unresolved_terms"], len(provider.batches)), ([], 1))
                self.assertTrue(set(provider.labels(phrase)) <= set(LOCAL))

    def test_exact_esco_match_does_not_force_an_unrelated_local_skill(self):
        for choice, review in (((None, "none"), []), (("Clothing Alteration", "related"), ["Clothing Alteration"])):
            with self.subTest(choice=choice):
                result = self.analyze("I alter clothes", Provider([skill("alter clothes")], choices={"alter clothes": choice}))
                self.assertEqual((result["local_skill_suggestions"], self.names(result, "local_skill_review_suggestions")),
                                 ([], review))
                self.assertEqual([s["preferred_label"] for s in result["esco_skill_suggestions"]], ["alter clothes"])
                self.assertEqual(result["unresolved_terms"], [])

    def test_exact_esco_match_survives_a_failed_or_full_call(self):
        items = [skill("alter clothes"), skill("fit water pipes")]
        failed = self.analyze("I alter clothes. I fit water pipes.", Provider(items, batch_error=NLPUnavailableError("down")))
        with patch("taxonomy.nlp_services.MAX_DISAMBIGUATION_REQUESTS", 1):
            full = Provider(items, choices={"fit water pipes": ("Pipe Fitting", "equivalent")})
            bounded = self.analyze("I alter clothes. I fit water pipes.", full)
        for result, unresolved in ((failed, ["fit water pipes"]), (bounded, [])):
            self.assertEqual([s["preferred_label"] for s in result["esco_skill_suggestions"]], ["alter clothes"])
            self.assertEqual(result["unresolved_terms"], unresolved)
        # The phrase with no match at all keeps its place in the call.
        self.assertEqual([r["phrase"] for r in full.batches[0]], ["fit water pipes"])

    def test_generic_wiring_is_not_confirmable_as_house_wiring(self):
        choices = {"wiring": ("House Wiring", "equivalent")}  # the provider overstates it
        result = self.analyze("I do wiring", Provider([skill("wiring")], choices=choices))
        self.assertEqual(result["local_skill_suggestions"], [])
        [review] = result["local_skill_review_suggestions"]
        self.assertEqual((review["name"], review["relation"], review["confirmation_eligible"]), ("House Wiring", "narrower", False))
        self.assertEqual(result["unresolved_terms"], ["wiring"])

    def test_specific_house_wiring_uses_the_exact_match_without_the_model(self):
        provider = Provider([skill("house wiring")])
        result = self.analyze("I do house wiring", provider)
        self.assertEqual((self.names(result), result["semantic_retrieval"]), (["House Wiring"], "not_needed"))
        self.assertEqual((self.encoder.calls, provider.batches), ([], []))

    def test_cooking_fish_keeps_broader_and_related_concepts_review_only(self):
        for relation in ("broader", "narrower", "related"):
            with self.subTest(relation=relation):
                result = self.analyze("I cook fish", Provider(
                    [skill("cook fish")], choices={"cook fish": ("General Cooking", relation)}))
                self.assertEqual(result["local_skill_suggestions"], [])
                self.assertEqual(self.names(result, "local_skill_review_suggestions"), ["General Cooking"])
                self.assertEqual(result["unresolved_terms"], ["cook fish"])

    # -- safety ------------------------------------------------------------

    def test_ineligible_claims_never_reach_retrieval(self):
        for text, item in (
            ("I do not fit water pipes", skill("fit water pipes")),
            ("I want to learn to fit water pipes", skill("fit water pipes")),
            ("Maybe I can fit water pipes", skill("fit water pipes")),
            ("I have a driving licence", skill("driving licence", "car driving licence")),
        ):
            with self.subTest(text=text):
                provider = Provider([item], choices={item.phrase: ("Pipe Fitting", "equivalent")})
                result = self.analyze(text, provider)
                self.assertEqual((result["local_skill_suggestions"], result["local_skill_review_suggestions"],
                                  result["esco_skill_suggestions"]), ([], [], []))
                self.assertEqual((self.encoder.calls, provider.batches), ([], []))

    def test_driving_ability_resolves_while_the_licence_stays_a_qualification(self):
        provider = Provider([skill("driving licence"), skill("drive cars")],
                            choices={"drive cars": ("Car Driving", "equivalent")})
        with patch.dict(NEAREST, {"drive cars": "Car Driving"}):
            result = self.analyze("I have a driving licence. I drive cars.", provider)
        self.assertEqual(self.names(result), ["Car Driving"])
        self.assertEqual([r["phrase"] for r in provider.batches[0]], ["drive cars"])
        self.assertEqual([q["phrase"] for q in result["validated_qualifications"]], ["driving licence"])

    def test_negated_local_skill_is_not_offered_for_another_phrase(self):
        provider = Provider([skill("pipe fitting", negated=True), skill("fit water pipes")],
                            choices={"fit water pipes": (f"local_skill:{self.skills['Pipe Fitting'].pk}", "equivalent")})
        result = self.analyze("I do not do pipe fitting. I fit water pipes.", provider)
        self.assertNotIn("Pipe Fitting", provider.labels("fit water pipes"))
        self.assertEqual(result["local_skill_suggestions"], [])

    def test_negated_occupation_is_not_suggested(self):
        occupation = ExtractedOccupation(phrase="cook", normalized_english="cook", explicit=True)
        result = self.analyze("I am not a cook. I fit water pipes.", Provider(
            [skill("fit water pipes")], [occupation], {"fit water pipes": ("Pipe Fitting", "equivalent")}))
        self.assertEqual((result["occupation_suggestions"], self.names(result)), ([], ["Pipe Fitting"]))

    def test_identifiers_outside_the_request_are_rejected(self):
        for identifier in ("local_skill:999999", "http://fabricated.invalid/skill", "pipe fitting",
                           f"local_skill:{self.skills['House Wiring'].pk}"):
            with self.subTest(identifier=identifier):
                provider = Provider([skill("fit water pipes")], choices={"fit water pipes": (identifier, "equivalent")})
                # One local candidate, so House Wiring is real but was not offered.
                with patch.object(semantic_candidates, "MAX_LOCAL", 1):
                    result = self.analyze("I fit water pipes", provider)
                self.assertEqual((result["local_skill_suggestions"], result["esco_skill_suggestions"]), ([], []))
                self.assertEqual(result["unresolved_terms"], ["fit water pipes"])

    # -- bounds ------------------------------------------------------------

    def test_large_analyses_stay_within_one_bounded_call(self):
        skills = [skill(f"unusual task number {n} " + "x" * 150) for n in range(30)]
        occupations = [ExtractedOccupation(phrase="cook", normalized_english="cook", explicit=True)]
        provider = Provider(skills, occupations)
        self.analyze(". ".join(item.phrase for item in skills) + ". I am a cook.", provider)
        self.assertEqual(len(provider.batches), 1)
        self.assertLessEqual(len(provider.batches[0]), MAX_DISAMBIGUATION_REQUESTS)
        self.assertLessEqual(len(json.dumps(provider.batches[0], ensure_ascii=False)), MAX_DISAMBIGUATION_CHARS)
        self.assertEqual(len(self.encoder.calls), 1)
        self.assertLessEqual(len(self.encoder.calls[0]), 2 * semantic_candidates.MAX_PHRASES)

    def test_oversized_call_drops_semantic_additions_and_leaves_them_unresolved(self):
        provider = Provider([skill("fit water pipes"), skill("stop water leaks")],
                            choices={"fit water pipes": ("Pipe Fitting", "equivalent"),
                                     "stop water leaks": ("Leak Repair", "equivalent")})
        with patch("taxonomy.nlp_services.MAX_DISAMBIGUATION_REQUESTS", 1):
            result = self.analyze("I fit water pipes. I stop water leaks.", provider)
        self.assertEqual((self.names(result), result["unresolved_terms"]), (["Pipe Fitting"], ["stop water leaks"]))

    def test_real_adapter_makes_at_most_two_requests(self):
        extraction = Provider([skill("fit water pipes"), skill("stop water leaks")]).extraction
        with patch("taxonomy.groq_provider.GroqProvider._get_client") as client:
            create = client.return_value.chat.completions.create
            create.side_effect = [response(extraction.model_dump()), response({"selections": [
                {"request_key": "skill-0", "selected_identifier": f"local_skill:{self.skills['Pipe Fitting'].pk}",
                 "relation": "equivalent", "rationale": "same"}]}), AssertionError("third request")]
            result = self.analyze("I fit water pipes. I stop water leaks.", GroqProvider(config=GROQ_CONFIG))
        self.assertEqual(create.call_count, 2)
        self.assertEqual((self.names(result), result["unresolved_terms"]), (["Pipe Fitting"], ["stop water leaks"]))

    def test_disambiguation_failure_leaves_phrases_unresolved(self):
        result = self.analyze("I fit water pipes", Provider([skill("fit water pipes")], batch_error=NLPUnavailableError("down")))
        self.assertEqual((result["local_skill_suggestions"], result["unresolved_terms"]), ([], ["fit water pipes"]))

    # -- fallback ----------------------------------------------------------

    def assert_lexical_fallback(self, status):
        """Same outcome as before semantic retrieval existed."""
        text = "I fit water pipes. I drive. I do house wiring. I alter clothes."
        items = [skill("fit water pipes"), skill("drive", "vehicles"), skill("house wiring"),
                 skill("alter clothes")]
        result = self.analyze(text, Provider(items, choices={"fit water pipes": ("Pipe Fitting", "equivalent")}))
        self.assertEqual(result.pop("semantic_retrieval"), status)
        with override_settings(EMBEDDINGS={**settings.EMBEDDINGS, "ENABLED": False}):
            expected = self.analyze(text, Provider(items))
        self.assertEqual(expected.pop("semantic_retrieval"), "disabled")
        self.assertEqual(result, expected)
        self.assertEqual(self.names(result), ["House Wiring"])

    def test_disabled_feature_touches_no_index_or_model(self):
        with override_settings(EMBEDDINGS={**settings.EMBEDDINGS, "ENABLED": False}), \
                patch("taxonomy.embeddings.index.load_index") as load:
            self.assert_lexical_fallback("disabled")
        load.assert_not_called()
        self.get_service.assert_not_called()

    def test_missing_and_corrupted_indexes_fall_back(self):
        for corpus in ("local_skill", "esco_skill"):
            (self.root / corpus / "vectors.npy").write_bytes(b"damaged")
        self.assert_lexical_fallback("unavailable")
        for path in self.root.glob("*/*"):
            path.unlink()
        self.assert_lexical_fallback("unavailable")
        self.assertEqual(self.encoder.calls, [])

    def test_stale_indexes_fall_back(self):
        SkillTag.objects.filter(name="Leak Repair").update(name="Leak Fixing")
        EscoDatasetRelease.objects.create(version="test2", source_name="test")
        self.assert_lexical_fallback("unavailable")

    def test_one_usable_index_is_enough(self):
        (self.root / "esco_skill" / "metadata.json").unlink()
        result = self.analyze("I fit water pipes", Provider(
            [skill("fit water pipes")], choices={"fit water pipes": ("Pipe Fitting", "equivalent")}))
        self.assertEqual((self.names(result), result["semantic_retrieval"]), (["Pipe Fitting"], "used"))

    def test_missing_model_or_dependency_falls_back_without_retrying_every_request(self):
        self.get_service.side_effect = EmbeddingModelUnavailableError("not installed")
        self.assert_lexical_fallback("unavailable")
        self.assert_lexical_fallback("unavailable")
        self.assertEqual(self.get_service.call_count, 1)

    def test_unexpected_model_error_falls_back(self):
        self.get_service.side_effect = RuntimeError("out of memory")
        with self.assertLogs("taxonomy.semantic_candidates", "ERROR"):
            self.assert_lexical_fallback("unavailable")

    def test_requests_never_download_and_indexes_load_once(self):
        with patch("taxonomy.embeddings.index.load_index", wraps=load_index) as load:
            for _ in range(3):
                self.analyze("I fit water pipes", Provider([skill("fit water pipes")]))
            self.assertEqual(load.call_count, 2)
            (self.root / "local_skill" / "vectors.npy").touch()
            self.analyze("I fit water pipes", Provider([skill("fit water pipes")]))
            self.assertEqual(load.call_count, 3)
        self.assertTrue(self.get_service.call_args.args[0].local_files_only)
