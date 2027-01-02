"""The last attempt, the count of requests, skills, deadlines and distant pairs.

Regression tests of the second review of Phase 3E.2. Everything is made up.
"""

import time
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from jobs.models import JobPost
from profiles.models import WorkerProfile
from taxonomy.models import SkillTag, Subcategory

from . import commute_scoring as scoring
from . import ranking, route_service
from . import test_commute_service as base
from .geoapify_routing import Coordinates, RouteStatus
from .models import CachedRoute, CommuteUse, RouteClaim, RouteRequest
from .ranking import recommend_jobs
from .test_ranking import HOME
from .test_ranking_changes import Setup
from .test_route_service import POLICY, ROUTING, Provider


@contextmanager
def at_the_gate(work):
    """Call ``work`` when the permission to send has passed its checks and has just got the gate."""

    real = route_service._gate.__enter__

    def enter(gate):
        result = real(gate)
        if gate.before:
            work()
        return result

    with patch.object(route_service._gate, "__enter__", enter):
        yield


@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class LimitTests(Setup, TestCase):
    # 1. The last attempt

    def test_one_more_job_closes_at_every_check(self):
        for count, listed in ((3, 0), (4, 1), (5, 2)):
            with self.subTest(count):
                JobPost.objects.all().delete()
                jobs = [self.place(5) for _ in range(count)]
                self.assertEqual(len(self.ask().verified), count)  # all are in the cache now
                closing = iter(jobs)
                with self.before("recheck", lambda: self.update(next(closing), status="CLOSED")(), 3, ranking):
                    result = self.ask()
                self.assertEqual((result.ranking, self.ids(result.verified)),
                                 ("interrupted", [job.pk for job in jobs[3:]]))
                self.assertEqual((len(result.verified), result.not_checked), (listed, 1))
                self.assertNotIn(jobs[2].pk, self.ids(result.not_verified))

    def test_one_more_job_changes_at_every_check(self):
        jobs = [self.place(5) for _ in range(4)]
        self.ask()
        changing = iter(jobs)
        with self.before("recheck", lambda: self.update(next(changing), wage_amount=9)(), 3, ranking):
            result = self.ask()
        self.assertEqual((result.ranking, result.not_checked, len(result.verified)), ("interrupted", 1, 3))
        self.assertEqual(self.ids(result.not_verified), [jobs[2].pk])

    def test_skipped_jobs_count_after_the_last_check(self):
        best = [self.place(2.3) for _ in range(3)]
        self.ask()
        skipped = [self.place(12, north="0.1") for _ in range(2)]
        closing = iter(best)
        with self.settings(ROUTE_SERVICE={**POLICY, "CREDITS_PER_DAY": 1}), \
                self.before("recheck", lambda: self.update(next(closing), status="CLOSED")(), 3, ranking):
            result = self.ask(1)
        self.assertEqual((result.ranking, result.verified, result.not_checked), ("interrupted", [], 3))
        self.assertEqual(self.ids(result.not_verified), [skipped[0].pk])  # one is asked for

    def test_two_changes_are_still_repaired(self):
        jobs = [self.place(5) for _ in range(3)]
        closing = iter(jobs)
        with self.before("recheck", lambda: self.update(next(closing), status="CLOSED")(), 2, ranking):
            result = self.ask()
        self.assertEqual((result.ranking, self.ids(result.verified), result.not_checked), ("complete", [jobs[2].pk], 0))

    # 2. What counts as a request

    def expiring(self, times):
        """The permission is too old when the adapter wants to send, ``times`` times."""

        real, self.calls = route_service.find_matrix, []

        def find_matrix(*args, **kwargs):
            self.calls.append(1)
            if len(self.calls) <= times:
                kwargs["not_after"] = 0
            return real(*args, **kwargs)

        return patch.object(route_service, "find_matrix", find_matrix)

    def test_a_refusal_before_sending_uses_up_nothing(self):
        for _ in range(60):
            self.place(5)
        with self.expiring(1):
            result = self.ask(60)
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [25, 25])
        self.assertEqual((result.ranking, len(result.verified), result.not_checked), ("limited", 50, 10))

    def test_refusals_without_end_are_bounded(self):
        self.place(5)
        with self.expiring(99):
            result = self.ask()
        self.assertEqual((self.provider.requests, result.ranking, result.not_checked), ([], "interrupted", 1))
        self.assertEqual(result.not_verified[0].commute.state, "temporarily_unavailable")
        self.assertLessEqual(len(self.calls), ranking.MAX_ATTEMPTS)
        # Nothing stays reserved, and every permission was used once.
        self.assertFalse(RouteClaim.objects.exists() or RouteRequest.objects.filter(credits__gt=0).exists())
        self.assertFalse(RouteRequest.objects.filter(finished_at=None).exists())

    def sent(self, answer=None, late=False):
        """The list after one request, and the result."""

        def handle(request):
            if isinstance(answer, BaseException):
                raise answer
            return answer or self.provider.handle(request)

        self.provider.roads[27.72, 85.3] = 3000
        sent = []
        with self.expiring(1 if late else 0):
            status = route_service.guarded_matrix(
                [Coordinates(27.7, 85.3)], [Coordinates(27.72, 85.3)], "walk", sent=sent,
                transport=httpx.MockTransport(handle)).status
        CachedRoute.objects.all().delete()
        return sent, status

    def test_the_transport_decides_what_was_sent(self):
        self.assertEqual(self.sent(late=True), ([], RouteStatus.RESERVATION_LOST))
        self.assertEqual(self.sent(), ([RouteStatus.OK], RouteStatus.OK))
        for answer in (httpx.Response(500), httpx.Response(429), httpx.ConnectError("x"), httpx.ReadTimeout("x"),
                       httpx.Response(200, json={})):
            sent, status = self.sent(answer)
            self.assertEqual((sent, status is RouteStatus.OK), ([status], False))
        used = RouteRequest.objects.count()
        with self.settings(GEOAPIFY_ROUTING={**ROUTING, "ENABLED": False}):
            self.assertEqual(self.sent(), ([], RouteStatus.DISABLED))
        self.assertEqual(RouteRequest.objects.count(), used)

    def test_an_uncertain_request_counts_and_is_the_last(self):
        for _ in range(30):
            self.place(5)
        with patch.object(self.provider, "transport", httpx.MockTransport(
                lambda request: self.provider.requests.append(request) or (_ for _ in ()).throw(httpx.ReadTimeout("x")))):
            result = self.ask(50)
        self.assertEqual((len(self.provider.requests), result.ranking, result.not_checked), (1, "interrupted", 30))

    # 3. Skills

    def with_one_skill(self):
        self.other = Subcategory.objects.get_or_create(category=self.kind["category"], name="Other work")[0]
        self.skill = SkillTag.objects.create(subcategory=self.kind["subcategory"], name="Synthetic skill")
        self.worker.skills.set([self.skill])

    def move_by_admin(self):
        """As an administrator does it, on the page of the skill."""

        root = User.objects.filter(username="root").first() or User.objects.create_superuser(
            username="root", phone_number="9700000000", password="Synthetic-Pass-1")
        self.client.force_login(root)
        response = self.client.post(reverse("admin:taxonomy_skilltag_change", args=[self.skill.pk]), {
            "subcategory": self.other.pk, "name": "Synthetic skill", "name_ne": "", "is_active": "on",
            "aliases-TOTAL_FORMS": 0, "aliases-INITIAL_FORMS": 0})
        self.assertEqual(response.status_code, 302)

    def test_the_only_skill_moves_to_another_subcategory(self):
        for step in ("_read", "_begin", "_authorize", "_finish", "recheck"):
            with self.subTest(step):
                for model in (JobPost, CachedRoute, CommuteUse, SkillTag):
                    model.objects.all().delete()
                self.provider.requests.clear()
                self.with_one_skill()
                self.place(5)
                with self.before(step, self.move_by_admin, module=ranking if step == "recheck" else route_service):
                    result = self.ask()
                self.assertEqual((result.verified, result.not_verified, result.ranking), ([], [], "complete"))
                self.assertEqual(len(self.provider.requests), 1 if step in ("_finish", "recheck") else 0)

    def test_a_skill_that_comes_or_is_deleted(self):
        self.with_one_skill()
        self.place(5)
        with self.before("_authorize", self.skill.delete):
            result = self.ask()
        self.assertEqual(len(result.verified), 1)  # without any skill, all jobs are shown
        self.assertSameAsNow(result)
        other = SkillTag.objects.create(subcategory=self.other, name="Other skill")
        with self.before("recheck", lambda: self.worker.skills.add(other), module=ranking):
            self.assertEqual(self.ask().verified, [])

    def test_a_new_name_of_a_skill_is_shown(self):
        self.with_one_skill()
        self.place(5).required_skills.add(self.skill)
        with self.before("_authorize", lambda: SkillTag.objects.update(name="New name")):
            result = self.ask()
        self.assertEqual([skill.name for skill in result.verified[0].match.skill.matched_required_skills], ["New name"])
        self.assertEqual(len(self.provider.requests), 1)

    # 4. The deadline

    def test_a_deadline_that_passes_while_waiting_for_the_gate(self):
        clock = [timezone.now()]
        late, kept = self.place(5), self.place(5)
        JobPost.objects.filter(pk=late.pk).update(application_deadline=clock[0] + timedelta(seconds=10))

        def wait():
            clock[0] += timedelta(seconds=11)

        with patch("django.utils.timezone.now", lambda: clock[0]), at_the_gate(wait):
            result = self.ask()
        self.assertEqual((self.ids(result.verified), result.ranking), ([kept.pk], "complete"))
        self.assertEqual([[target["location"][0] for target in request["targets"]] for request in self.provider.requests],
                         [[round(float(kept.longitude), 3)]])
        self.assertEqual(RouteRequest.objects.filter(outcome="reservation_lost", credits=0).count(), 1)

    # 5. Pairs that a matrix cannot have

    def at_the_pole(self, mode):
        self.set_worker(latitude=Decimal("89.69"), longitude=Decimal("0"), transport_preference=mode)
        JobPost.objects.all().delete()
        CachedRoute.objects.all().delete()
        self.provider.requests.clear()
        far, near = self.job("89.07", "180"), self.job("89.68", "0")
        self.provider.roads.update({(89.07, 180.0): 150000, (89.68, 0.0): 2000})
        self.assertLess(scoring.box_km(self.worker, far), scoring.LOOKUP_BOX_KM)
        return far, near

    def test_a_pair_that_is_too_long_for_walking_spoils_nothing(self):
        far, near = self.at_the_pole("walk")
        result = self.ask()
        self.assertEqual((self.ids(result.verified), result.ranking), ([near.pk], "complete"))
        self.assertEqual([(road.match.job.id, road.commute.state) for road in result.not_verified], [(far.pk, "too_far")])
        self.assertEqual([len(request["targets"]) for request in self.provider.requests], [1])

    def test_the_limit_is_that_of_the_way_of_travelling(self):
        far, near = self.at_the_pole("drive")
        result = self.ask()
        self.assertEqual((sorted(self.ids(result.verified)), result.not_verified), (sorted([far.pk, near.pk]), []))


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
@override_settings(GEOAPIFY_ROUTING=ROUTING, ROUTE_SERVICE=POLICY, ROAD_MATCHING_ENABLED=True)
class ConcurrentLimitTests(base.Fixture, TransactionTestCase):
    """Real processes and transactions."""

    run_together, process = base.ConcurrentCommuteTests.run_together, base.ConcurrentCommuteTests.process

    def setUp(self):
        self.context = base.multiprocessing.get_context("fork")
        self.make()
        self.other = Subcategory.objects.create(category=self.kind["category"], name="Other work")
        self.skills = [SkillTag.objects.create(subcategory=self.kind["subcategory"], name=f"Skill {n}") for n in range(4)]
        self.worker.skills.set(self.skills[:1])
        self.count = self.context.Value("i", -1)

    def ask(self):
        recommend_jobs(self.worker, 5, transport=self.provider.transport)
        self.count.value = len(self.provider.requests)

    def test_nothing_is_sent_while_a_skill_is_being_moved(self):
        go, done = self.process(self.ask)
        with transaction.atomic():
            SkillTag.objects.filter(pk=self.skills[0].pk).update(subcategory=self.other)
            go.set()
            self.assertTrue(done.wait(10), "the ranking waited for the administrator")
        self.assertEqual(self.count.value, 0)

    def test_a_skill_cannot_move_between_the_check_and_the_permission(self):
        checked = self.context.Event()

        def pause():
            checked.set()
            time.sleep(1)

        def work():
            with at_the_gate(pause):
                self.ask()

        go, _ = self.process(work)
        go.set()
        self.assertTrue(checked.wait(10))
        started = time.monotonic()
        SkillTag.objects.filter(pk=self.skills[0].pk).update(subcategory=self.other)
        self.assertGreater(time.monotonic() - started, 0.5)
        self.assertTrue(RouteRequest.objects.exclude(authorized_at=None).exists())  # it was first

    def test_a_deadline_passes_while_another_process_has_the_gate(self):
        """Nothing is changed, only the time passes."""

        reached, go_on = self.context.Event(), self.context.Event()
        real = route_service._authorize

        def authorize(*args):
            reached.set()
            go_on.wait(10)
            return real(*args)

        def work():
            with patch.object(route_service, "_authorize", authorize), \
                    patch.object(route_service, "LOCK_TIMEOUT_MILLISECONDS", 9000):
                self.ask()

        go, done = self.process(work)
        deadline = timezone.now() + timedelta(seconds=3)
        JobPost.objects.update(application_deadline=deadline)
        go.set()
        self.assertTrue(reached.wait(10))
        with route_service._gate():
            go_on.set()
            time.sleep(0.5)  # the other checks are done now, and it waits here
            self.assertLess(timezone.now(), deadline)
            time.sleep((deadline - timezone.now()).total_seconds() + 0.2)
        self.assertTrue(done.wait(10))
        self.assertEqual(self.count.value, 0)

    def test_administration_and_rankings_never_wait_in_a_circle(self):
        """Skills are changed in the opposite order, several in one transaction."""

        workers = [self.person(f"worker {n}") for n in range(3)]
        for worker in workers:
            worker.skills.set(self.skills)

        def work(n):
            for step in range(12):
                if n < 3:
                    CachedRoute.objects.all().delete()
                    with self.assertNoLogs("recommendations.route_service", "WARNING"), \
                            self.assertNoLogs("recommendations.commute_service", "WARNING"):
                        recommend_jobs(workers[n], 5, transport=self.provider.transport)
                else:
                    with transaction.atomic():
                        for skill in self.skills[::-1] if n == 3 else ():
                            SkillTag.objects.filter(pk=skill.pk).update(
                                subcategory=(self.other, self.kind["subcategory"])[step % 2])
                            time.sleep(0.005)
                        if n == 4:
                            WorkerProfile.objects.get(pk=workers[step % 3].pk).save()
                            workers[step % 3].skills.set(self.skills[step % 2:])
            return True

        self.assertEqual(self.run_together(5, work), [True] * 5)
        self.assertGreater(RouteRequest.objects.exclude(authorized_at=None).count(), 0)
