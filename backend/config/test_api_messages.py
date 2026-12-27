import copy
import pickle
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.test import APITestCase

from applications.models import Application
from config.api_errors import LIBRARY_MESSAGES, add_localization, exception_handler
from config.api_messages import MESSAGES, message, placeholders, reference, render
from jobs.models import JobPost
from profiles.models import EmployerProfile, WorkerProfile
from taxonomy.models import Category, SkillTag, Subcategory
from taxonomy.nlp_services import UnsafePersonalDataError, validate_privacy_input

User = get_user_model()


def handle(exc):
    return exception_handler(exc, {})


def codes(body):
    """``{path: (code, params)}`` of an error body."""
    return {
        ".".join(map(str, entry["path"])): (entry["code"], entry["params"])
        for entry in body.get("localization", [])
    }


class MessageTests(SimpleTestCase):
    def test_is_the_english_sentence_and_carries_code_and_parameters(self):
        text = message("query_too_small", name="limit", min_value=1)

        self.assertEqual(text, "limit must be at least 1.")
        self.assertEqual(
            reference(text),
            {"code": "query_too_small", "params": {"name": "limit", "min_value": 1}},
        )

    def test_counts_choose_the_singular_or_plural_sentence(self):
        skill = {"id": 3, "name": "Tiling"}
        one = message("advisory_learn_skill", skill=skill, count=1)
        two = message("advisory_learn_skill", skill=skill, count=2)

        self.assertEqual(
            one, "Learning Tiling could strengthen your match for 1 near-miss job that requires it."
        )
        self.assertEqual(
            two, "Learning Tiling could strengthen your match for 2 near-miss jobs that require it."
        )

    def test_plain_text_and_library_codes_have_no_reference(self):
        self.assertIsNone(reference("Plain"))
        self.assertIsNone(reference(NotFound().detail))

    def test_survives_the_errors_that_rebuild_it(self):
        text = message("name_too_long", max_length=150)
        expected = reference(text)

        self.assertEqual(reference(ValidationError({"a": text}).detail["a"]), expected)
        self.assertEqual(reference(DjangoValidationError(text).error_list[0].message), expected)
        self.assertEqual(reference(PermissionDenied(text).detail), expected)
        self.assertEqual(reference(copy.deepcopy(text)), expected)
        self.assertEqual(reference(pickle.loads(pickle.dumps(text))), expected)

    def test_an_unknown_code_or_missing_parameter_fails_loudly(self):
        with self.assertRaises(KeyError):
            message("no_such_code")
        with self.assertRaises(KeyError):
            message("name_too_long")

    def test_plural_forms_use_the_same_parameters(self):
        for code, text in MESSAGES.items():
            if isinstance(text, dict):
                with self.subTest(code):
                    self.assertEqual(set(text), {"one", "other"})
                    self.assertEqual(placeholders(text["one"]), placeholders(text["other"]))
                    self.assertIn("count", placeholders(text["one"]))

    def test_the_privacy_notice_matches_the_language_service(self):
        with self.assertRaises(UnsafePersonalDataError) as caught:
            validate_privacy_input("call 9841234567")
        self.assertEqual(str(caught.exception), message("analysis_personal_details"))


class ErrorBodyTests(SimpleTestCase):
    class Form(serializers.Serializer):
        text = serializers.CharField(max_length=5)
        amount = serializers.DecimalField(max_digits=4, decimal_places=1, min_value=0)
        items = serializers.ListField(child=serializers.IntegerField(max_value=9), max_length=3)
        kind = serializers.ChoiceField(choices=["a"])

    def errors(self, data):
        with self.assertRaises(ValidationError) as caught:
            self.Form(data=data).is_valid(raise_exception=True)
        return handle(caught.exception)

    def test_nested_and_multiple_errors_keep_their_shape_and_get_codes(self):
        response = self.errors(
            {"text": "too long", "amount": "12345.67", "items": [1, "x", 99], "kind": "b"}
        )

        self.assertEqual(response.status_code, 400)
        body = dict(response.data)
        found = codes(body)
        body.pop("localization")
        self.assertEqual(
            body,
            {
                "text": ["Ensure this field has no more than 5 characters."],
                "amount": ["Ensure that there are no more than 4 digits in total."],
                "items": {
                    1: ["A valid integer is required."],
                    2: ["Ensure this value is less than or equal to 9."],
                },
                "kind": ['"b" is not a valid choice.'],
            },
        )
        self.assertEqual(
            found,
            {
                "text.0": ("text_too_long", {"max_length": 5}),
                "amount.0": ("too_many_digits", {"max_digits": 4}),
                "items.1.0": ("integer_invalid", {}),
                "items.2.0": ("number_too_large", {"max_value": 9}),
                "kind.0": ("choice_invalid", {"value": "b"}),
            },
        )

    def test_several_errors_on_one_field_have_their_own_entries(self):
        exc = ValidationError(
            {"password": [message("password_too_common"), "Added later.", message("password_entirely_numeric")]}
        )
        response = handle(exc)

        self.assertEqual(len(response.data["password"]), 3)
        self.assertEqual(set(codes(response.data)), {"password.0", "password.2"})

    def test_a_text_the_catalog_does_not_know_gets_no_code(self):
        # The same library code with other wording must not be translated as if
        # it had the usual meaning.
        response = handle(ValidationError({"a": ["Not what the library says."]}, code="required"))
        self.assertEqual(response.data, {"a": ["Not what the library says."]})

    def test_waiting_time_and_headers_are_kept(self):
        response = handle(Throttled(wait=3.2))

        self.assertEqual((response.status_code, response["Retry-After"]), (429, "4"))
        self.assertEqual(
            response.data["detail"], "Request was throttled. Expected available in 4 seconds."
        )
        self.assertEqual(codes(response.data), {"detail": ("throttled_wait", {"count": 4})})
        self.assertEqual(codes(handle(Throttled()).data), {"detail": ("throttled", {})})

    def test_unhandled_exceptions_stay_unhandled(self):
        self.assertIsNone(handle(RuntimeError("secret detail")))

    def test_the_original_body_is_not_changed(self):
        body = {"detail": message("job_not_found")}
        self.assertIn("localization", add_localization(body))
        self.assertEqual(list(body), ["detail"])

    def test_library_messages_exist(self):
        for library_code, candidates in LIBRARY_MESSAGES.items():
            for code in candidates:
                with self.subTest(library_code, code=code):
                    self.assertIn(code, MESSAGES)


class EndpointTests(APITestCase):
    def setUp(self):
        category = Category.objects.create(name="Construction & Repair")
        self.electrical = Subcategory.objects.create(category=category, name="Electrical")
        plumbing = Subcategory.objects.create(category=category, name="Plumbing")
        self.wiring = SkillTag.objects.create(subcategory=self.electrical, name="House Wiring")
        self.breaker = SkillTag.objects.create(subcategory=self.electrical, name="Breaker Work")
        self.pipes = SkillTag.objects.create(subcategory=plumbing, name="Pipe Fitting")

        self.employer = EmployerProfile.objects.create(
            user=self.user("employer", "EMPLOYER", "9800000001"),
            verification_status=EmployerProfile.VerificationStatus.VERIFIED,
        )
        self.worker = WorkerProfile.objects.create(
            user=self.user("worker", "WORKER", "9800000002"),
            latitude=Decimal("27.71"),
            longitude=Decimal("85.33"),
            experience_years=1,
        )
        self.worker.skills.add(self.wiring)
        self.job = JobPost.objects.create(
            employer=self.employer,
            category=category,
            subcategory=self.electrical,
            title="Wire a house",
            description="Two rooms",
            address="Baneshwor",
            latitude=Decimal("27.70"),
            longitude=Decimal("85.33"),
            required_experience_years=3,
            wage_amount=Decimal("1500"),
        )
        self.job.required_skills.set([self.wiring, self.breaker])

    def user(self, username, role, phone):
        return User.objects.create_user(
            username=username, password="Str0ng-pass-x", role=role, phone_number=phone
        )

    def test_registration_errors(self):
        response = self.client.post(
            "/api/auth/register/",
            {"full_name": "A1", "phone_number": "9800000001", "password": "12345", "role": "WORKER", "email": "x"},
            format="json",
        )
        self.assertEqual(
            codes(response.json()),
            {
                "full_name.0": ("name_characters", {}),
                "phone_number.0": ("phone_taken", {}),
                "email.0": ("email_invalid", {}),
                "password.0": ("password_too_short", {"min_length": 8}),
                "password.1": ("password_too_common", {}),
                "password.2": ("password_entirely_numeric", {}),
            },
        )

    def test_session_and_permission_errors(self):
        login = self.client.post("/api/auth/login/", {"username": "x", "password": "y"}, format="json")
        self.assertEqual(codes(login.json()), {"detail": ("login_failed", {})})
        self.assertEqual(
            codes(self.client.get("/api/auth/me/").json()), {"detail": ("not_authenticated", {})}
        )
        self.client.force_authenticate(self.employer.user)
        self.assertEqual(
            codes(self.client.get("/api/applications/").json()), {"detail": ("workers_only", {})}
        )
        EmployerProfile.objects.update(verification_status="PENDING")
        self.assertEqual(
            codes(self.client.post("/api/jobs/", {}, format="json").json()),
            {"detail": ("verified_employers_only", {})},
        )

    def test_job_skill_errors_refer_to_skills_by_id(self):
        self.client.force_authenticate(self.employer.user)
        url = f"/api/jobs/{self.job.pk}/"
        response = self.client.patch(url, {"required_skills_input": ["Pipe Fitting"]}, format="json")
        self.assertEqual(
            response.json()["required_skills_input"],
            ["Every job skill must belong to the selected subcategory. Invalid skill(s): Pipe Fitting."],
        )
        self.assertEqual(
            codes(response.json()),
            {
                "required_skills_input.0": (
                    "job_skills_outside_subcategory",
                    {"skills": [{"id": self.pipes.pk, "name": "Pipe Fitting"}]},
                )
            },
        )
        response = self.client.patch(url, {"preferred_skills_input": ["House Wiring"]}, format="json")
        self.assertEqual(codes(response.json())["preferred_skills_input.0"][0], "job_skills_in_both_lists")

    def test_application_and_rating_errors(self):
        application = Application.objects.create(worker=self.worker, job=self.job)
        self.client.force_authenticate(self.employer.user)
        response = self.client.patch(
            f"/api/applications/{application.pk}/status/", {"status": "COMPLETED"}, format="json"
        )
        self.assertEqual(
            response.json()["detail"], "Cannot transition application from APPLIED to COMPLETED."
        )
        self.assertEqual(
            codes(response.json()),
            {
                "detail": (
                    "application_transition_not_allowed",
                    {"from_status": "APPLIED", "to_status": "COMPLETED"},
                )
            },
        )
        rating = self.client.post(f"/api/applications/{application.pk}/rating/", {"score": 5}, format="json")
        self.assertEqual(codes(rating.json()), {"detail": ("rating_not_completed", {})})

        self.client.force_authenticate(self.worker.user)
        again = self.client.post("/api/applications/", {"job": self.job.pk}, format="json")
        self.assertEqual(codes(again.json()), {"job.0": ("application_duplicate", {})})

    def test_profile_photo_and_analysis_errors(self):
        self.client.force_authenticate(self.worker.user)
        url = "/api/profiles/worker/me/"
        photo = SimpleUploadedFile("a.gif", b"GIF89a", content_type="image/gif")
        self.assertEqual(
            codes(self.client.patch(url, {"profile_photo": photo}, format="multipart").json()),
            {
                "profile_photo.0": (
                    "file_type_not_allowed",
                    {"extension": "gif", "allowed_extensions": "jpg, jpeg, png, webp"},
                )
            },
        )
        photo = SimpleUploadedFile("a.png", b"junk", content_type="image/png")
        self.assertEqual(
            codes(self.client.patch(url, {"profile_photo": photo}, format="multipart").json()),
            {"profile_photo.0": ("photo_invalid", {})},
        )
        response = self.client.post(
            "/api/taxonomy/analyze-occupational-text/",
            {"text": "cook, call 9841234567", "privacy_confirmed": True},
            format="json",
        )
        self.assertEqual(codes(response.json()), {"text": ("analysis_personal_details", {})})
        self.assertNotIn("9841234567", response.content.decode())

    def test_recommendation_codes_are_the_sentences_beside_them(self):
        self.client.force_authenticate(self.worker.user)
        (match,) = self.client.get("/api/recommendations/jobs/").json()

        for sentences, references in (
            (match["reasons"], match["reason_codes"]),
            (match["warnings"], match["warning_codes"]),
        ):
            self.assertEqual(
                sentences, [render(entry["code"], entry["params"]) for entry in references]
            )
        self.assertIn(
            {
                "code": "match_missing_required_skills",
                "params": {"skills": [{"id": self.breaker.pk, "name": "Breaker Work"}]},
            },
            match["warning_codes"],
        )
        self.assertIn(
            {"code": "match_distance", "params": {"distance_km": str(match["distance_km"])}},
            match["reason_codes"],
        )

    def test_employers_receive_no_location_or_contact_details_in_codes(self):
        self.client.force_authenticate(self.employer.user)
        (match,) = self.client.get(f"/api/recommendations/jobs/{self.job.pk}/workers/").json()

        allowed = {"matched", "total", "skills", "distance_km", "worker_years", "required_years", "average", "count"}
        for entry in match["reason_codes"] + match["warning_codes"]:
            self.assertLessEqual(set(entry["params"]), allowed)
        for private in ("27.71", "85.33", "9800000002"):
            self.assertNotIn(private, str(match["reason_codes"] + match["warning_codes"]))

    def test_advisory_reason_has_a_code(self):
        self.client.force_authenticate(self.worker.user)
        advisory = self.client.get("/api/recommendations/opportunities/").json()
        for entry in advisory["missing_skills"]:
            self.assertEqual(
                entry["reason_code"],
                {
                    "code": "advisory_learn_skill",
                    "params": {
                        "skill": {"id": entry["skill"]["id"], "name": entry["skill"]["name"]},
                        "count": entry["missing_frequency"],
                    },
                },
            )
        self.assertTrue(advisory["missing_skills"])
