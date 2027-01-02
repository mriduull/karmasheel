"""Warm-up and readiness. The model is always a fake; nothing is downloaded or loaded."""

import runpy
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from taxonomy import semantic_candidates, semantic_warmup
from taxonomy.embeddings import service
from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.errors import EmbeddingModelUnavailableError
from taxonomy.test_semantic_integration import Provider, SemanticIndexTestCase, skill


def embeddings(**values):
    return override_settings(EMBEDDINGS={**settings.EMBEDDINGS, **values})


class StartTests(SimpleTestCase):
    def setUp(self):
        for patcher in (patch.object(semantic_warmup, "_started_in", None),
                        patch.object(semantic_warmup, "_run", side_effect=lambda: self.runs.append(1))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.runs = []

    def start_from_threads(self, count=8):
        results, barrier = [], threading.Barrier(count)

        def target():
            barrier.wait()
            results.append(semantic_warmup.start())

        threads = [threading.Thread(target=target) for _ in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for thread in threading.enumerate():
            if thread.name == "semantic-warmup":
                thread.join()
        return results

    def test_nothing_starts_unless_both_settings_are_on(self):
        for enabled, preload in ((False, False), (False, True), (True, False)):
            with self.subTest(enabled=enabled, preload=preload), embeddings(ENABLED=enabled, PRELOAD=preload):
                self.assertFalse(semantic_warmup.start())
        self.assertEqual(self.runs, [])

    def test_starts_once_per_process(self):
        with embeddings(ENABLED=True, PRELOAD=True):
            self.assertEqual(sorted(self.start_from_threads()), [False] * 7 + [True])
            self.assertEqual(len(self.runs), 1)
            with patch("taxonomy.semantic_warmup.os.getpid", return_value=-1):  # a forked worker
                self.assertEqual(self.start_from_threads(1), [True])

    def test_a_thread_that_cannot_start_does_not_stop_the_server(self):
        with embeddings(ENABLED=True, PRELOAD=True), \
                patch("taxonomy.semantic_warmup.threading.Thread.start", side_effect=RuntimeError), \
                self.assertLogs("taxonomy.semantic_warmup", "WARNING"):
            self.assertFalse(semantic_warmup.start())

    def test_management_commands_do_not_start_it(self):
        with embeddings(ENABLED=True, PRELOAD=True), patch.object(semantic_warmup, "start") as start:
            call_command("check", verbosity=0)
        start.assert_not_called()


class EntryPointTests(SimpleTestCase):
    def load_wsgi(self, software):
        with patch.dict("os.environ", {"SERVER_SOFTWARE": software}), \
                patch("django.core.wsgi.get_wsgi_application"), patch.object(semantic_warmup, "start") as start:
            runpy.run_path(str(settings.BASE_DIR / "config" / "wsgi.py"))
        return start.call_count

    def test_wsgi_starts_it_except_under_gunicorn(self):
        self.assertEqual(self.load_wsgi(""), 1)
        self.assertEqual(self.load_wsgi("gunicorn/26.1.0"), 0)  # possibly the master process

    def test_gunicorn_starts_it_in_each_worker_only(self):
        with patch.object(semantic_warmup, "start") as start:
            config = runpy.run_path(str(Path(settings.BASE_DIR).parent / "gunicorn.conf.py"))
            start.assert_not_called()
            config["post_worker_init"](SimpleNamespace())
            start.assert_called_once_with()


class ConcurrentLoadingTests(SimpleTestCase):
    def test_simultaneous_first_uses_share_one_load(self):
        built = []

        class SlowModel:
            def __init__(self, *args, **kwargs):
                built.append("model")
                time.sleep(0.05)

            def encode(self, texts, **kwargs):
                return np.ones((len(texts), 384), dtype=np.float32)

        def slow_index(config, corpus):
            built.append(corpus)
            time.sleep(0.05)
            return corpus

        for reset in (semantic_candidates.reset_cache, service.reset_service_cache):
            reset()
            self.addCleanup(reset)
        modules = {"torch": SimpleNamespace(set_num_threads=lambda count: None),
                   "sentence_transformers": SimpleNamespace(SentenceTransformer=SlowModel)}
        with embeddings(ENABLED=True), patch.dict("sys.modules", modules), \
                patch("taxonomy.embeddings.index.load_index", side_effect=slow_index):
            config = EmbeddingConfig.from_settings()

            def use():
                for corpus in ("local_skill", "esco_skill"):
                    semantic_candidates._load(config, corpus)
                semantic_candidates._embed(config, ["text"])

            threads = [threading.Thread(target=use) for _ in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(sorted(built), ["esco_skill", "local_skill", "model"])


class WarmUpTests(SemanticIndexTestCase):
    """Real retrieval code over the synthetic indexes and a fake encoder."""

    def readiness(self):
        response = self.client.get(reverse("readiness"))
        self.assertEqual((response.status_code, response.json()["status"]), (200, "ready"))
        return response.json()["semantic"]

    def test_warm_up_loads_only_what_requests_use(self):
        self.assertEqual(self.readiness(), "loading")
        with patch("taxonomy.semantic_warmup.exact_esco_concepts") as labels:
            self.assertEqual(semantic_warmup.warm_up(), "ready")
        labels.assert_called_once()
        self.assertEqual(set(semantic_candidates._INDEXES), {"local_skill", "esco_skill"})
        self.assertEqual(self.encoder.calls, [[semantic_warmup.SAMPLE]])
        self.assertEqual(self.readiness(), "ready")
        with patch("taxonomy.embeddings.index.load_index") as load:
            self.analyze("I fit water pipes", Provider([skill("fit water pipes")]))
        load.assert_not_called()

    def test_status_is_loading_until_the_first_attempt_ends(self):
        seen = []
        self.get_service.side_effect = lambda config: seen.append(self.readiness()) or self.encoder
        semantic_warmup.warm_up()
        self.assertEqual((seen, self.readiness()), (["loading"], "ready"))

    def test_status_follows_requests_without_a_warm_up(self):
        self.analyze("I fit water pipes", Provider([skill("fit water pipes")]))
        self.assertEqual(self.readiness(), "ready")

    def test_disabled(self):
        with embeddings(ENABLED=False, PRELOAD=True):
            self.assertEqual(self.readiness(), "disabled")
            self.assertFalse(semantic_warmup.start())
        self.get_service.assert_not_called()

    def test_failure_keeps_the_application_and_the_retry_delay(self):
        self.get_service.side_effect = EmbeddingModelUnavailableError("/private/path")
        with self.assertLogs("taxonomy", "WARNING") as logs:
            self.assertEqual(semantic_warmup.warm_up(), "failed")
        self.assertNotIn("/private/path", "\n".join(logs.output))
        self.assertEqual(self.readiness(), "failed")
        result = self.analyze("I fit water pipes", Provider([skill("fit water pipes")]))
        self.assertEqual(result["semantic_retrieval"], "unavailable")
        self.assertEqual(self.get_service.call_count, 1)  # not retried yet
        self.get_service.side_effect = None
        with patch.object(semantic_candidates, "_model_retry_at", 0.0):
            self.analyze("I fit water pipes", Provider([skill("fit water pipes")]))
        self.assertEqual(self.readiness(), "ready")

    def test_unexpected_errors_are_contained_and_not_disclosed(self):
        self.get_service.side_effect = RuntimeError("password=private")
        with patch("taxonomy.semantic_warmup.exact_esco_concepts", side_effect=OSError("/private/path")), \
                self.assertLogs("taxonomy", "WARNING") as logs:
            self.assertEqual(semantic_warmup.warm_up(), "failed")
        self.assertNotIn("private", "\n".join(logs.output))
        self.assertEqual(self.readiness(), "failed")
