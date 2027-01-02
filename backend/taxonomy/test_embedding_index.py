"""Regression tests for vectorized concept aggregation in embeddings.index.

``_reference_search`` is the original per-passage Python algorithm that the
NumPy implementation replaced; every parity test compares against it. No
model, network, database or persisted production index is used.
"""

import tempfile
from pathlib import Path

import numpy as np
from django.test import SimpleTestCase

from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.corpus import CorpusDocument
from taxonomy.embeddings.index import (
    IndexMetadata,
    LoadedIndex,
    RetrievalCandidate,
    build_index,
    load_index,
    search,
)
from taxonomy.embeddings.service import cosine_similarity_matrix


def _reference_search(loaded, query_vectors, *, top_k=10):
    if loaded.vectors.shape[0] == 0:
        return [[] for _ in range(np.atleast_2d(query_vectors).shape[0])]
    results = []
    for row in cosine_similarity_matrix(query_vectors, loaded.vectors):
        best_by_concept = {}
        for passage_index, passage_score in enumerate(row.tolist()):
            concept_id = loaded.documents[passage_index]["concept_id"]
            current = best_by_concept.get(concept_id)
            if current is None or passage_score > current[0]:
                best_by_concept[concept_id] = (passage_score, passage_index)
        ranked = sorted(best_by_concept.items(), key=lambda item: (-item[1][0], item[0]))[:top_k]
        candidates = []
        for concept_id, (score, passage_index) in ranked:
            doc = loaded.documents[passage_index]
            candidates.append(
                RetrievalCandidate(
                    concept_id=concept_id,
                    concept_type=doc["concept_type"],
                    display_name=doc["display_name"],
                    score=float(score),
                    best_passage_kind=doc["passage_kind"],
                    best_passage_text=doc["text"],
                    source_pk=doc["source_pk"],
                    source_uri=doc.get("source_uri", ""),
                )
            )
        results.append(candidates)
    return results


def _doc(concept_id, text, *, kind="alias", concept_type="local_skill"):
    return {
        "concept_id": concept_id,
        "concept_type": concept_type,
        "display_name": f"name of {concept_id}",
        "passage_kind": kind,
        "text": text,
        "source_pk": 1,
        "source_uri": "",
    }


def _index(documents, vectors, dim=2):
    vectors = np.asarray(vectors, dtype=np.float32).reshape(-1, dim)
    metadata = IndexMetadata(
        format_version="embedding-index-v1",
        model_id="test",
        model_revision="test",
        embedding_dim=dim,
        corpus_type="local_skill",
        taxonomy_or_esco_release="test",
        corpus_content_hash="",
        document_construction_version="test",
        prefix_strategy="passage",
        created_at="",
        document_count=len(documents),
        concept_count=len({doc["concept_id"] for doc in documents}),
    )
    return LoadedIndex(metadata=metadata, documents=documents, vectors=vectors)


class VectorizedSearchTests(SimpleTestCase):
    def assert_parity(self, loaded, queries, *, top_k=10):
        actual = search(loaded, queries, top_k=top_k)
        self.assertEqual(actual, _reference_search(loaded, queries, top_k=top_k))
        return actual

    def test_randomized_parity_with_interleaved_concepts_and_ties(self):
        rng = np.random.default_rng(7)
        documents = [_doc(f"c:{rng.integers(60)}", f"passage {i}") for i in range(500)]
        # Small integer vectors produce many exact ties, zeros and negatives.
        loaded = _index(documents, rng.integers(-2, 3, size=(500, 6)), dim=6)
        queries = rng.integers(-2, 3, size=(40, 6)).astype(np.float32)
        for top_k in (1, 10, 1000):
            with self.subTest(top_k=top_k):
                self.assert_parity(loaded, queries, top_k=top_k)

    def test_concept_score_is_maximum_with_winning_passage_metadata(self):
        loaded = _index(
            [
                _doc("c:a", "weak", kind="name"),
                _doc("c:b", "other", kind="name"),
                _doc("c:a", "strong", kind="alias"),
            ],
            [[0, 1], [1, 1], [3, 0]],
        )
        [[first, second]] = self.assert_parity(loaded, np.array([1.0, 0.0]))
        self.assertEqual((first.concept_id, first.score), ("c:a", 1.0))
        self.assertEqual((first.best_passage_kind, first.best_passage_text), ("alias", "strong"))
        self.assertEqual(second.concept_id, "c:b")

    def test_duplicate_aliases_yield_one_candidate_and_first_passage_wins(self):
        loaded = _index(
            [_doc("c:b", "other"), _doc("c:a", "first"), _doc("c:b", "x"), _doc("c:a", "second")],
            [[0, 1], [1, 0], [0, 1], [1, 0]],
        )
        [candidates] = self.assert_parity(loaded, np.array([1.0, 0.0]))
        self.assertEqual([c.concept_id for c in candidates], ["c:a", "c:b"])
        self.assertEqual(candidates[0].best_passage_text, "first")

    def test_equal_scores_break_ties_by_concept_id_string_order(self):
        ids = ["c:9", "c:10", "c:2", "c:1"]
        loaded = _index([_doc(i, i) for i in ids], [[1, 0]] * 4)
        [candidates] = self.assert_parity(loaded, np.array([1.0, 0.0]), top_k=3)
        self.assertEqual([c.concept_id for c in candidates], ["c:1", "c:10", "c:2"])

    def test_negative_similarities_are_ranked_not_dropped_or_clamped(self):
        loaded = _index(
            [_doc("c:a", "opposite"), _doc("c:b", "opposite"), _doc("c:b", "less opposite")],
            [[-1, 0], [-1, 0], [-1, 1]],
        )
        [candidates] = self.assert_parity(loaded, np.array([1.0, 0.0]))
        self.assertEqual([c.concept_id for c in candidates], ["c:b", "c:a"])
        self.assertEqual(candidates[0].best_passage_text, "less opposite")
        self.assertTrue(all(c.score < 0 for c in candidates))

    def test_filtering_documents_or_results_gives_the_same_ranking(self):
        # search() has no filter argument; callers filter by corpus or on results.
        rng = np.random.default_rng(11)
        documents = [
            _doc(f"c:{i % 20}", f"p{i}", concept_type="esco_skill" if i % 20 < 8 else "local_skill")
            for i in range(100)
        ]
        vectors = rng.normal(size=(100, 4)).astype(np.float32)
        query = rng.normal(size=4)
        keep = [i for i, doc in enumerate(documents) if doc["concept_type"] == "esco_skill"]
        subset = _index([documents[i] for i in keep], vectors[keep], dim=4)

        [filtered_first] = self.assert_parity(subset, query, top_k=100)
        [everything] = self.assert_parity(_index(documents, vectors, dim=4), query, top_k=100)
        filtered_after = [c for c in everything if c.concept_type == "esco_skill"]

        self.assertEqual(len(filtered_first), 8)
        self.assertEqual(
            [(c.concept_id, c.best_passage_text) for c in filtered_first],
            [(c.concept_id, c.best_passage_text) for c in filtered_after],
        )
        np.testing.assert_allclose(
            [c.score for c in filtered_first], [c.score for c in filtered_after], atol=1e-6
        )

    def test_empty_index_returns_one_empty_list_per_query(self):
        loaded = _index([], [])
        self.assertEqual(self.assert_parity(loaded, np.ones(2)), [[]])
        self.assertEqual(self.assert_parity(loaded, np.ones((3, 2))), [[], [], []])

    def test_top_k_boundaries(self):
        loaded = _index([_doc(f"c:{i}", str(i)) for i in range(4)], [[1, i] for i in range(4)])
        for top_k, expected in ((0, 0), (1, 1), (3, 3), (4, 4), (5, 4)):
            with self.subTest(top_k=top_k):
                [candidates] = self.assert_parity(loaded, np.array([1.0, 0.0]), top_k=top_k)
                self.assertEqual(len(candidates), expected)

    def test_unnormalized_and_zero_vectors(self):
        loaded = _index([_doc("c:a", "zero"), _doc("c:b", "long")], [[0, 0], [30, 40]])
        [scaled, zero] = self.assert_parity(loaded, np.array([[3.0, 4.0], [0.0, 0.0]]))
        self.assertAlmostEqual(scaled[0].score, 1.0, places=6)
        self.assertEqual([c.score for c in zero], [0.0, 0.0])

    def test_persisted_index_loads_and_searches_without_mutating_vectors(self):
        documents = [
            CorpusDocument(**_doc("c:a", "one")),
            CorpusDocument(**_doc("c:b", "two")),
            CorpusDocument(**_doc("c:a", "three")),
        ]
        vectors = np.array([[2, 0], [0, 2], [1, 1]], dtype=np.float32)
        with tempfile.TemporaryDirectory() as directory:
            config = EmbeddingConfig.from_settings().replace(embedding_dim=2, index_dir=Path(directory))
            build_index(
                corpus_type="local_skill",
                documents=documents,
                vectors=vectors,
                config=config,
                taxonomy_or_esco_release="test",
            )
            loaded = load_index(config, "local_skill")
        self.assert_parity(loaded, np.array([[1.0, 0.0], [1.0, 1.0]]))
        np.testing.assert_array_equal(loaded.vectors, vectors)
