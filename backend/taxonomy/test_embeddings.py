"""Embedding infrastructure tests. The real model, network and persisted
indexes are never used: torch/sentence-transformers are replaced by fakes."""

import json
import sys
import tempfile
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings

from taxonomy.embeddings.config import DEFAULT_MODEL_ID, DEFAULT_MODEL_REVISION, EmbeddingConfig
from taxonomy.embeddings.corpus import (
    CORPUS_BUILDERS, CorpusDocument, build_esco_occupation_corpus, build_esco_skill_corpus,
    build_local_skill_corpus, corpus_content_hash,
)
from taxonomy.embeddings.errors import (
    EmbeddingDisabledError, EmbeddingInputError, EmbeddingModelUnavailableError,
    IndexCorruptedError, IndexNotFoundError, IndexStaleError, NonFiniteEmbeddingError,
)
from taxonomy.embeddings.index import build_index, load_index, search
from taxonomy.embeddings.service import cosine_similarity, cosine_similarity_matrix, get_service, reset_service_cache
from taxonomy.models import (
    Category, EscoDatasetRelease, EscoISCOGroup, EscoOccupation, EscoOccupationLabel, EscoSkill,
    EscoSkillLabel, SkillAlias, SkillTag, Subcategory,
)

DIM = 4


class FakeModel:
    """Deterministic stand-in for SentenceTransformer."""

    def __init__(self, dim=DIM):
        self.dim, self.calls = dim, []

    def encode(self, texts, *, normalize_embeddings, **kwargs):
        self.calls.append((list(texts), normalize_embeddings, kwargs))
        rows = [np.random.default_rng(sum(t.encode())).normal(size=self.dim) for t in texts]
        vectors = np.array(rows)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True) if normalize_embeddings else vectors


def config(**overrides):
    return EmbeddingConfig.from_settings().replace(**{"embedding_dim": DIM, **overrides})


class ServiceTestCase(SimpleTestCase):
    def setUp(self):
        reset_service_cache()
        self.addCleanup(reset_service_cache)
        self.model = FakeModel()
        self.torch = SimpleNamespace(set_num_threads=MagicMock())
        self.constructor = MagicMock(return_value=self.model)
        modules = {"torch": self.torch, "sentence_transformers": SimpleNamespace(SentenceTransformer=self.constructor)}
        patcher = patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)


class ModelLoadingTests(ServiceTestCase):
    def test_model_loads_lazily_once_on_cpu_at_the_pinned_revision(self):
        service = get_service(config(cpu_threads=3, max_seq_length=128), force=True)
        self.assertFalse(service.is_loaded)
        self.constructor.assert_not_called()
        service.embed_query("cook")
        service.embed_passage("cook")
        self.constructor.assert_called_once_with(
            DEFAULT_MODEL_ID, revision=DEFAULT_MODEL_REVISION, device="cpu", cache_folder=None,
        )
        self.torch.set_num_threads.assert_called_once_with(3)
        self.assertEqual(self.model.max_seq_length, 128)

    def test_default_revision_is_a_full_commit_hash(self):
        self.assertRegex(DEFAULT_MODEL_REVISION, r"^[0-9a-f]{40}$")
        self.assertEqual(EmbeddingConfig.from_settings().model_revision, DEFAULT_MODEL_REVISION)

    def test_services_are_shared_per_model_configuration(self):
        self.assertIs(get_service(config(), force=True), get_service(config(index_dir=Path("/other")), force=True))
        self.assertIsNot(get_service(config(), force=True), get_service(config(model_revision="b" * 40), force=True))

    def test_disabled_by_default_without_loading_anything(self):
        self.assertFalse(EmbeddingConfig.from_settings().enabled)
        with self.assertRaises(EmbeddingDisabledError):
            get_service()
        self.constructor.assert_not_called()
        self.assertFalse(get_service(config(enabled=True)).is_loaded)

    def test_missing_dependency_is_a_typed_error(self):
        with patch.dict(sys.modules, {"sentence_transformers": None}):
            with self.assertRaises(EmbeddingModelUnavailableError):
                get_service(config(), force=True).embed_query("cook")

    def test_load_failure_is_typed_and_can_be_retried_without_a_fallback_model(self):
        self.constructor.side_effect = [OSError("offline"), self.model]
        service = get_service(config(), force=True)
        with self.assertRaisesMessage(EmbeddingModelUnavailableError, DEFAULT_MODEL_ID):
            service.embed_query("cook")
        self.assertFalse(service.is_loaded)
        self.assertEqual(self.constructor.call_count, 1)
        self.assertEqual(service.embed_query("cook").shape, (DIM,))


class EncodingTests(ServiceTestCase):
    def setUp(self):
        super().setUp()
        self.service = get_service(config(batch_size=7), force=True)

    def test_query_and_passage_prefixes(self):
        self.service.embed_query("cook")
        self.service.embed_queries(["a", "नेपाली"])
        self.service.embed_passage("cook")
        self.service.embed_passages(["a", "b"])
        self.assertEqual(
            [call[0] for call in self.model.calls],
            [["query: cook"], ["query: a", "query: नेपाली"], ["passage: cook"], ["passage: a", "passage: b"]],
        )

    def test_shape_dtype_and_normalization(self):
        vectors = self.service.embed_passages(["a", "b", "c"])
        self.assertEqual((vectors.shape, vectors.dtype), ((3, DIM), np.float32))
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-6)
        _, normalized, options = self.model.calls[0]
        self.assertTrue(normalized)
        self.assertEqual(options["batch_size"], 7)
        self.assertEqual(self.service.embed_query("a").shape, (DIM,))

    def test_invalid_input_never_reaches_the_model(self):
        for method, value in (
            ("embed_query", ""), ("embed_query", " \n"), ("embed_query", None), ("embed_passage", 3),
            ("embed_queries", []), ("embed_queries", "text"), ("embed_queries", None),
            ("embed_passages", ["ok", ""]), ("embed_passages", ["ok", None]),
        ):
            with self.subTest(method=method, value=value), self.assertRaises(EmbeddingInputError):
                getattr(self.service, method)(value)
        self.constructor.assert_not_called()

    def test_non_finite_vectors_are_rejected(self):
        for bad in (np.nan, np.inf, -np.inf):
            self.model.encode = lambda texts, bad=bad, **_: np.array([[1, 0, 0, 0], [0, bad, 0, 0]])
            with self.subTest(bad=bad), self.assertRaisesMessage(NonFiniteEmbeddingError, "[1]"):
                self.service.embed_passages(["a", "b"])

    def test_cosine_helpers(self):
        self.assertAlmostEqual(cosine_similarity(np.array([2, 0]), np.array([5, 0])), 1)
        self.assertEqual(cosine_similarity(np.zeros(2), np.ones(2)), 0)
        np.testing.assert_allclose(cosine_similarity_matrix(np.array([1, 0]), np.array([[3, 0], [-1, 0], [0, 0]])), [[1, -1, 0]])


class CorpusTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        category = Category.objects.create(name="Corpus category")
        subcategory = Subcategory.objects.create(category=category, name="Corpus subcategory")
        cls.skill = SkillTag.objects.create(subcategory=subcategory, name="Corpus Wiring")
        SkillAlias.objects.create(skill=cls.skill, phrase="  ghar   ko wiring corpus ")
        cls.inactive = SkillTag.objects.create(subcategory=subcategory, name="Inactive", is_active=False)
        cls.release = EscoDatasetRelease.objects.create(version="corpus-1", source_name="test")
        cls.esco = EscoSkill.objects.create(
            release=cls.release, concept_uri="http://example.test/skill/1", preferred_label="install wiring",
            status="released", definition="Same text", description="Same  text", scope_note="Scope",
        )
        EscoSkillLabel.objects.create(skill=cls.esco, kind="alternative", label="fit wiring", normalized_label="fit wiring")
        EscoSkillLabel.objects.create(skill=cls.esco, kind="hidden", label="wire up", normalized_label="wire up")
        group = EscoISCOGroup.objects.create(
            release=cls.release, concept_uri="http://example.test/isco/7", code="7", preferred_label="Trades", status="released",
        )
        cls.occupation = EscoOccupation.objects.create(
            release=cls.release, concept_uri="http://example.test/occupation/1", isco_group=group,
            preferred_label="electrician", status="released", description="Wires buildings",
        )
        EscoOccupationLabel.objects.create(
            occupation=cls.occupation, kind="alternative", label="sparky", normalized_label="sparky",
        )

    def test_local_corpus_has_names_and_aliases_of_active_skills_only(self):
        documents = [d for d in build_local_skill_corpus() if d.context == "Corpus category / Corpus subcategory"]
        self.assertEqual(
            [(d.concept_id, d.passage_kind, d.text) for d in documents],
            [(f"local_skill:{self.skill.pk}", "label", "Corpus Wiring"),
             (f"local_skill:{self.skill.pk}", "alias", "ghar ko wiring corpus")],
        )

    def test_esco_skill_corpus_labels_descriptions_and_ids(self):
        documents = build_esco_skill_corpus(self.release)
        self.assertEqual({(d.concept_id, d.source_uri) for d in documents}, {(f"esco_skill:{self.esco.pk}", self.esco.concept_uri)})
        self.assertCountEqual(
            [(d.passage_kind, d.text) for d in documents],
            [("label", "install wiring"), ("alias", "fit wiring"), ("hidden_alias", "wire up"),
             ("description", "Same text"), ("description", "Scope")],
        )

    def test_esco_occupation_corpus(self):
        documents = build_esco_occupation_corpus(self.release)
        self.assertEqual({d.concept_id for d in documents}, {f"esco_occupation:{self.occupation.pk}"})
        self.assertEqual({d.context for d in documents}, {"Trades"})
        self.assertEqual([d.text for d in documents], ["electrician", "sparky", "Wires buildings"])

    def test_no_release_gives_an_empty_corpus(self):
        with patch.object(EscoDatasetRelease.objects, "order_by") as order_by:
            order_by.return_value.first.return_value = None
            self.assertEqual(build_esco_skill_corpus(), [])
            self.assertEqual(build_esco_occupation_corpus(), [])

    def test_builds_are_repeatable_and_hash_tracks_content_not_order(self):
        for name, builder in CORPUS_BUILDERS.items():
            with self.subTest(corpus=name):
                self.assertEqual(builder(), builder())
        documents = build_local_skill_corpus()
        digest = corpus_content_hash(documents)
        self.assertEqual(corpus_content_hash(documents[::-1]), digest)
        SkillAlias.objects.create(skill=self.skill, phrase="new corpus alias")
        self.assertNotEqual(corpus_content_hash(build_local_skill_corpus()), digest)

    def test_hash_format_is_frozen(self):
        document = CorpusDocument("local_skill:1", "local_skill", "label", "घर", "Name", 1)
        # Changing this value would mark every existing index as stale.
        self.assertEqual(corpus_content_hash([document]), FROZEN_HASH)


FROZEN_HASH = "8161cd55444919588ddbac832a8651772cc3e291b5ef193406fb2a52e76cbbe3"


class IndexPersistenceTests(SimpleTestCase):
    """The fixture is written by hand, byte for byte in the v1 layout, so a
    change that breaks already-built indexes fails here."""

    DOCUMENTS = [
        {"concept_id": "local_skill:1", "concept_type": "local_skill", "passage_kind": "label", "text": "घर wiring",
         "display_name": "House Wiring", "source_pk": 1, "source_uri": "", "context": "A / B"},
        {"concept_id": "local_skill:2", "concept_type": "local_skill", "passage_kind": "label", "text": "cook",
         "display_name": "Cooking", "source_pk": 2, "source_uri": "", "context": "A / B"},
    ]

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.config = config(index_dir=Path(temporary.name))
        self.directory = Path(temporary.name) / "local_skill"
        self.directory.mkdir()
        self.metadata = {
            "format_version": "embedding-index-v1", "model_id": self.config.model_id,
            "model_revision": self.config.model_revision, "embedding_dim": DIM, "corpus_type": "local_skill",
            "taxonomy_or_esco_release": "local", "corpus_content_hash": corpus_content_hash([CorpusDocument(**item) for item in self.DOCUMENTS]),
            "document_construction_version": "corpus-doc-v1", "prefix_strategy": "passage",
            "created_at": "2026-12-20T13:47:54+00:00", "document_count": 2, "concept_count": 2,
        }
        self.write()

    def write(self, **metadata):
        (self.directory / "metadata.json").write_text(json.dumps({**self.metadata, **metadata}), encoding="utf-8")
        (self.directory / "documents.json").write_text(json.dumps(self.DOCUMENTS, ensure_ascii=False), encoding="utf-8")
        np.save(self.directory / "vectors.npy", np.eye(2, DIM, dtype=np.float32))

    def load(self, **kwargs):
        return load_index(self.config, "local_skill", **kwargs)

    def test_existing_v1_layout_loads_and_searches(self):
        loaded = self.load(expected_corpus_hash=self.metadata["corpus_content_hash"])
        [[best]] = search(loaded, np.array([1, 0, 0, 0]), top_k=1)
        self.assertEqual((best.concept_id, best.best_passage_text, best.score), ("local_skill:1", "घर wiring", 1.0))

    def test_build_and_load_round_trip(self):
        documents = [CorpusDocument(**item) for item in self.DOCUMENTS]
        built = build_index(corpus_type="local_skill", documents=documents, vectors=np.eye(2, DIM),
                            config=self.config, taxonomy_or_esco_release="local")
        loaded = self.load(expected_corpus_hash=corpus_content_hash(documents))
        self.assertEqual((loaded.metadata, loaded.documents, loaded.vectors.dtype), (built, self.DOCUMENTS, np.float32))
        self.assertEqual(sorted(p.name for p in self.directory.iterdir()), ["documents.json", "metadata.json", "vectors.npy"])

    def test_build_rejects_mismatched_vectors(self):
        documents = [CorpusDocument(**item) for item in self.DOCUMENTS]
        for shape in ((1, DIM), (2, DIM + 1)):
            with self.subTest(shape=shape), self.assertRaises(ValueError):
                build_index(corpus_type="x", documents=documents, vectors=np.zeros(shape),
                            config=self.config, taxonomy_or_esco_release="local")

    def test_missing_index(self):
        with self.assertRaises(IndexNotFoundError):
            load_index(self.config, "esco_skill")

    def test_stale_index_is_rejected_unless_explicitly_allowed(self):
        with self.assertRaises(IndexStaleError):
            self.load(expected_corpus_hash="changed")
        for change in ({"model_revision": "0" * 40}, {"model_id": "other/model"}):
            self.write(**change)
            with self.subTest(change=change), self.assertRaises(IndexStaleError):
                self.load()
            self.assertEqual(len(self.load(allow_stale=True).documents), 2)

    def test_incompatible_index_is_always_rejected(self):
        self.write(prefix_strategy="none")
        with self.assertRaises(IndexStaleError):
            self.load(allow_stale=True)
        self.write()
        with self.assertRaises(IndexStaleError):
            load_index(self.config.replace(embedding_dim=DIM * 2), "local_skill", allow_stale=True)
        self.write(format_version="embedding-index-v0")
        with self.assertRaises(IndexCorruptedError):
            self.load(allow_stale=True)

    def test_corrupt_artifacts_raise_typed_errors(self):
        for name, content in (
            ("metadata.json", b"{"), ("metadata.json", b"{}"), ("metadata.json", b"\xff\xfe"),
            ("documents.json", b"["), ("documents.json", b"[]"), ("documents.json", b"\xff\xfe"),
            ("vectors.npy", b""), ("vectors.npy", b"not numpy"),
        ):
            self.write()
            (self.directory / name).write_bytes(content)
            with self.subTest(name=name, content=content), self.assertRaises(IndexCorruptedError):
                self.load()
        self.write()
        np.save(self.directory / "vectors.npy", np.array([{}], dtype=object), allow_pickle=True)
        with self.assertRaises(IndexCorruptedError):
            self.load()
        for name in ("documents.json", "vectors.npy"):
            self.write()
            (self.directory / name).unlink()
            with self.subTest(missing=name), self.assertRaises(IndexCorruptedError):
                self.load()

    def write_documents(self, documents):
        (self.directory / "documents.json").write_text(json.dumps(documents), encoding="utf-8")

    def assert_corrupted(self):
        # allow_stale is for a changed model or corpus, never for damage.
        with self.assertRaises(IndexCorruptedError):
            self.load(allow_stale=True)

    def test_malformed_document_sidecar(self):
        first, second = self.DOCUMENTS
        for documents in ({}, None, "ab", 3, [first, None], [first, "text"], [first, []]):
            self.write_documents(documents)
            with self.subTest(documents=documents):
                self.assert_corrupted()
        for name in ("concept_id", "concept_type", "passage_kind", "text", "display_name", "source_pk"):
            self.write_documents([first, {k: v for k, v in second.items() if k != name}])
            with self.subTest(missing=name):
                self.assert_corrupted()
        for name, value in (
            ("concept_id", 2), ("concept_id", ["x"]), ("concept_id", ""), ("concept_type", None), ("text", {}),
            ("display_name", 1), ("passage_kind", None), ("source_pk", "2"), ("source_pk", True),
            ("source_pk", 2.0), ("source_uri", None), ("context", 1),
        ):
            self.write_documents([first, {**second, name: value}])
            with self.subTest(name=name, value=value):
                self.assert_corrupted()

    def test_non_finite_vectors(self):
        for value in (np.nan, np.inf, -np.inf):
            vectors = np.eye(2, DIM, dtype=np.float32)
            vectors[1, 2] = value
            np.save(self.directory / "vectors.npy", vectors)
            with self.subTest(value=value):
                self.assert_corrupted()

    def test_vectors_of_another_type_or_shape(self):
        for vectors in (np.eye(2, DIM, dtype=np.int64), np.full((2, DIM), "a"), np.float32(1),
                        np.zeros(2, dtype=np.float32), np.zeros((3, DIM), dtype=np.float32)):
            np.save(self.directory / "vectors.npy", vectors)
            with self.subTest(dtype=vectors.dtype, shape=vectors.shape):
                self.assert_corrupted()
        with (self.directory / "vectors.npy").open("wb") as handle:
            np.savez(handle, vectors=np.eye(2, DIM, dtype=np.float32))
        self.assert_corrupted()
        (self.directory / "vectors.npy").write_bytes(b"PK\x03\x04truncated archive")
        self.assert_corrupted()

    def test_recorded_counts_and_metadata_types(self):
        for change in ({"document_count": 3}, {"concept_count": 1}, {"concept_count": 3}, {"document_count": "2"},
                       {"concept_count": None}, {"embedding_dim": 4.0}, {"model_id": 1}, {"corpus_content_hash": None},
                       {"corpus_type": "esco_skill"}):
            self.write(**change)
            with self.subTest(change=change):
                self.assert_corrupted()

    def test_content_hash_is_recomputed(self):
        self.write(corpus_content_hash="0" * 64)
        self.assert_corrupted()
        self.write()
        for name, value in (("text", "tampered"), ("source_uri", "x"), ("passage_kind", "alias")):
            self.write_documents([self.DOCUMENTS[0], {**self.DOCUMENTS[1], name: value}])
            with self.subTest(name=name):
                self.assert_corrupted()

    def test_command_reports_a_missing_index_cleanly(self):
        embeddings = {"INDEX_DIR": str(self.directory / "none"), "ENABLED": False}
        with override_settings(EMBEDDINGS=embeddings), self.assertRaisesMessage(CommandError, "Build it first"):
            call_command("semantic_retrieval_diagnostics", stdout=StringIO())
