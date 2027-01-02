"""End-to-end checks for public catalog transfers and scoped skill rate limits."""

import gzip
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache.backends.locmem import LocMemCache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from profiles.models import WorkerProfile
from taxonomy.models import Category, SkillTag, Subcategory


ORIGIN = "https://workers.example"
User = get_user_model()


@override_settings(CORS_ALLOWED_ORIGINS=[ORIGIN])
class TaxonomyResponseTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        subcategory = Subcategory.objects.create(
            category=Category.objects.create(name="Installation"), name="Electrical"
        )
        SkillTag.objects.bulk_create(
            [SkillTag(subcategory=subcategory, name=f"Wiring skill {i}") for i in range(30)]
        )

    def test_compressed_get_revalidates_and_reflects_catalog_changes(self):
        url = reverse("taxonomy:tree")
        plain = self.client.get(url)
        headers = {"HTTP_ACCEPT_ENCODING": "gzip", "HTTP_ORIGIN": ORIGIN}
        compressed = self.client.get(url, **headers)
        self.assertEqual(compressed["Content-Encoding"], "gzip")
        self.assertIn("Accept-Encoding", compressed["Vary"])
        self.assertEqual(gzip.decompress(compressed.content), plain.content)
        self.assertLess(len(compressed.content), len(plain.content))

        headers["HTTP_IF_NONE_MATCH"] = compressed["ETag"]
        unchanged = self.client.get(url, **headers)
        self.assertEqual(unchanged.status_code, 304)
        self.assertEqual(unchanged.content, b"")
        self.assertEqual(unchanged["ETag"], compressed["ETag"])
        self.assertEqual(unchanged["Vary"], compressed["Vary"])
        self.assertEqual(unchanged["Access-Control-Allow-Origin"], ORIGIN)
        self.assertEqual(unchanged["X-Frame-Options"], "DENY")

        SkillTag.objects.update(is_active=False)
        changed = self.client.get(url, **headers)
        self.assertEqual(changed.status_code, 200)
        self.assertNotEqual(changed["ETag"], compressed["ETag"])

    def test_error_and_non_catalog_responses_are_untouched(self):
        for url, code in [
            (reverse("taxonomy:skills") + "?subcategory=bad", 400),
            (reverse("profiles:worker_me"), 401),
            (reverse("health"), 200),
            (reverse("api_root"), 200),
        ]:
            with self.subTest(url=url):
                response = self.client.get(url, HTTP_ACCEPT_ENCODING="gzip")
                self.assertEqual(response.status_code, code)
                self.assertNotIn("ETag", response)
                self.assertNotIn("Content-Encoding", response)


@override_settings(CORS_ALLOWED_ORIGINS=[ORIGIN])
class SkillThrottleTests(APITestCase):
    def setUp(self):
        # DRF binds these class attributes at import time. Enable real scoped
        # throttling with small budgets and an isolated cache for each test.
        cache = LocMemCache(self.id(), {})
        cache.clear()
        self.addCleanup(cache.clear)
        self.enterContext(patch.object(APIView, "throttle_classes", (ScopedRateThrottle,)))
        self.enterContext(patch.object(ScopedRateThrottle, "cache", cache))
        rates = {
            "skill_search": "1/min",
            "skill_inference": "1/min",
            "skill_analysis": "1/min",
            "skill_review": "1/min",
        }
        self.enterContext(patch.object(ScopedRateThrottle, "THROTTLE_RATES", rates))
        self.worker = User.objects.create_user(
            username="worker", phone_number="9811111111", role=User.Role.WORKER,
        )
        self.skills = reverse("taxonomy:skills")

    @override_settings(REST_FRAMEWORK={"NUM_PROXIES": 0})
    def test_search_throttled_before_revalidation_with_cors_and_retry_header(self):
        first = self.client.get(self.skills, HTTP_X_FORWARDED_FOR="192.0.2.1")
        self.assertEqual(first.status_code, 200)
        limited = self.client.get(
            self.skills,
            HTTP_IF_NONE_MATCH=first["ETag"],
            HTTP_X_FORWARDED_FOR="192.0.2.2",
            HTTP_ORIGIN=ORIGIN,
        )
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited["Retry-After"]), 0)
        self.assertIn("Retry-After", limited["Access-Control-Expose-Headers"])
        self.assertEqual(limited["Access-Control-Allow-Origin"], ORIGIN)
        self.assertNotIn("ETag", limited)
        self.assertEqual(self.client.get(self.skills, REMOTE_ADDR="192.0.2.3").status_code, 200)

    @override_settings(REST_FRAMEWORK={"NUM_PROXIES": 1})
    def test_trusted_proxy_uses_the_forwarded_peer(self):
        for peer, status in [("192.0.2.1", 200), ("192.0.2.1", 429), ("192.0.2.2", 200)]:
            response = self.client.get(self.skills, HTTP_X_FORWARDED_FOR=f"192.0.2.9, {peer}")
            self.assertEqual(response.status_code, status)

    def test_search_is_per_user_and_resets_after_the_window(self):
        with patch.object(ScopedRateThrottle, "timer", side_effect=[10, 11, 12, 70]):
            self.client.force_authenticate(self.worker)
            self.assertEqual(self.client.get(self.skills).status_code, 200)
            self.assertEqual(self.client.get(self.skills, {"search": "wiring"}).status_code, 429)
            other = User.objects.create_user(
                username="second", phone_number="9811111112", role=User.Role.WORKER,
            )
            self.client.force_authenticate(other)
            self.assertEqual(self.client.get(self.skills).status_code, 200)
            self.client.force_authenticate(self.worker)
            self.assertEqual(self.client.get(self.skills).status_code, 200)

    def test_profile_writes_share_budget_and_reads_remain_available(self):
        WorkerProfile.objects.create(user=self.worker)
        self.client.force_authenticate(self.worker)
        url = reverse("profiles:worker_me")
        self.assertEqual(self.client.patch(url, {}, format="json").status_code, 200)
        self.assertEqual(self.client.put(url, {}, format="json").status_code, 429)
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 429)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(self.skills).status_code, 200)

    def test_inference_and_analysis_count_invalid_input_in_separate_budgets(self):
        self.client.force_authenticate(self.worker)
        for route in ("taxonomy:infer_job_category", "taxonomy:analyze_occupational_text"):
            with self.subTest(route=route):
                url = reverse(route)
                self.assertEqual(self.client.post(url, [], format="json").status_code, 400)
                self.assertEqual(self.client.post(url, [], format="json").status_code, 429)
