"""Security and compatibility regressions for the Django, DRF and PyJWT stack.

The hostile inputs are small, built in memory and sent through Django's test
client only. Two of them reproduce advisories that were reachable without
logging in: CVE-2026-102265 (PyJWT) and CVE-2026-114136 (DRF).
"""

import base64
import bz2
import json
import math
import time
import zlib
from datetime import timedelta
from unittest.mock import patch

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.backends import TokenBackend
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from profiles.models import WorkerProfile

User = get_user_model()

# Issued by PyJWT 2.13.0 / SimpleJWT 5.5.1, before the upgrade, and signed with
# this test-only key. They expire in 2100. Never regenerate them with a newer
# PyJWT: that would defeat the compatibility check.
LEGACY_KEY = "legacy-token-fixture-key-for-tests-only-not-a-real-secret-0001"
LEGACY_USER_ID = 987654
LEGACY_ACCESS = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwiZXhwIjo0MTA"
    "yNDQ0ODAwLCJpYXQiOjE3NjYyNzUyMDAsInVzZXJfaWQiOiI5ODc2NTQiLCJqdGkiOiJhYWFhYWFhYWF"
    "hYWFhYWFhYWFhYWFhYWFhYWFhYWFhYSJ9.etZRpoRDFVfd-LjQe6-4Qz3Lyvc71U1kfYw2rLDhQMc"
)
LEGACY_REFRESH = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsImV4cCI6NDE"
    "wMjQ0NDgwMCwiaWF0IjoxNzY2Mjc1MjAwLCJ1c2VyX2lkIjoiOTg3NjU0IiwianRpIjoiYmJiYmJiYmJ"
    "iYmJiYmJiYmJiYmJiYmJiYmJiYmJiYmIifQ.TShXNXzXyiD_2YFpB-ipfZ8W8T9fTPTAkZIdSeIszXU"
)


def _b64(value):
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _signed(payload, *, key=None, algorithm="HS256"):
    return jwt.encode(payload, key or settings.SECRET_KEY, algorithm=algorithm)


class TokenSecurityTestsBase(APITestCase):
    password = "WorkerPassword123!"

    def setUp(self):
        self.login_url = reverse("accounts:login")
        self.refresh_url = reverse("accounts:token_refresh")
        self.logout_url = reverse("accounts:logout")
        self.me_url = reverse("accounts:me")
        self.user = User.objects.create_user(
            pk=LEGACY_USER_ID,
            username="tokenworker",
            phone_number="9812345678",
            password=self.password,
            role=User.Role.WORKER,
        )
        WorkerProfile.objects.create(user=self.user)
        # Report an unhandled server error as a 500 response, as in production.
        self.client.raise_request_exception = False

    def bearer(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def refresh(self, token):
        return self.client.post(self.refresh_url, {"refresh": token}, format="json")


class NestedTokenRecursionTests(TokenSecurityTestsBase):
    """CVE-2026-102265: a nested token header escaped as RecursionError."""

    def setUp(self):
        super().setUp()
        depth = 100_000
        header = b'{"alg":"HS256","typ":"JWT","x":' + b"[" * depth + b"]" * depth + b"}"
        self.nested_token = f"{_b64(header)}.{_b64({})}.AAAA"

    def test_refresh_rejects_nested_header_without_server_error(self):
        response = self.refresh(self.nested_token)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data["code"], "token_not_valid")

    def test_logout_rejects_nested_header_without_server_error(self):
        self.bearer(AccessToken.for_user(self.user))
        response = self.client.post(
            self.logout_url, {"refresh": self.nested_token}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class RequestParsingTests(TokenSecurityTestsBase):
    """CVE-2026-114136, CVE-2026-73228, CVE-2026-114138 and parser errors."""

    def post_raw(self, body, content_type):
        return self.client.generic(
            "POST", self.login_url, body, content_type=content_type
        )

    def credentials_json(self, **extra):
        return json.dumps(
            {"username": self.user.username, "password": self.password, **extra}
        ).encode()

    def test_compression_codecs_are_refused_as_a_charset(self):
        # The padding makes the decoded body far larger than what is sent. The
        # credentials are valid, so decoding the body at all would return 200.
        body = self.credentials_json(padding="A" * 50_000)
        for charset, compress in (("bz2_codec", bz2.compress), ("zlib_codec", zlib.compress)):
            with self.subTest(charset=charset):
                response = self.post_raw(
                    compress(body), f"application/json; charset={charset}"
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertNotIn("access", response.data)

    def test_text_charsets_still_work(self):
        for charset in ("utf-8", "latin-1"):
            with self.subTest(charset=charset):
                response = self.post_raw(
                    self.credentials_json(), f"application/json; charset={charset}"
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)

    @override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=1_000)
    def test_json_body_over_the_upload_limit_is_refused(self):
        response = self.post_raw(
            self.credentials_json(padding="A" * 5_000), "application/json"
        )

        self.assertIn(
            response.status_code,
            (status.HTTP_400_BAD_REQUEST, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE),
        )

    def test_large_accept_header_is_handled_quickly(self):
        # Quadratic before the fix. The limit is generous for slow CI machines.
        token = 'application/json; x="' + ";" * 8_000 + '"'
        started = time.monotonic()
        response = self.client.get(self.me_url, HTTP_ACCEPT=",".join([token] * 40))
        elapsed = time.monotonic() - started

        self.assertLess(response.status_code, 500)
        self.assertLess(elapsed, 2)

    def test_malformed_json_returns_a_parse_error(self):
        response = self.post_raw(b'{"username": ', "application/json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("JSON parse error", str(response.data["detail"]))

    def test_unsupported_media_type_and_method(self):
        self.assertEqual(
            self.post_raw(b"<a/>", "application/xml").status_code,
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )
        self.assertEqual(
            self.client.get(self.login_url).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def test_field_errors_keep_their_shape(self):
        response = self.client.post(self.login_url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(set(response.data), {"username", "password", "localization"})
        self.assertEqual(response.data["username"][0].code, "required")


class InvalidTokenTests(TokenSecurityTestsBase):
    def claims(self, token_type="refresh", **changes):
        now = int(time.time())
        payload = {
            "token_type": token_type,
            "exp": now + 600,
            "iat": now,
            "jti": "c" * 32,
            "user_id": str(self.user.pk),
            **changes,
        }
        return {name: value for name, value in payload.items() if value is not None}

    def test_control_token_built_by_this_helper_is_accepted(self):
        """Guards the cases below against passing for the wrong reason."""
        self.assertEqual(
            self.refresh(_signed(self.claims())).status_code, status.HTTP_200_OK
        )
        self.bearer(_signed(self.claims("access")))
        self.assertEqual(self.client.get(self.me_url).status_code, status.HTTP_200_OK)

    def invalid_tokens(self, token_type):
        valid = _signed(self.claims(token_type))
        header, payload, signature = valid.split(".")
        other = "refresh" if token_type == "access" else "access"
        return {
            "not a token": "abc",
            "two segments": f"{header}.{payload}",
            "bad base64": "a.b.c",
            "header is not an object": f"{_b64([])}.{payload}.{signature}",
            "unsigned (alg none)": f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{payload}.",
            "wrong key": _signed(self.claims(token_type), key="another-key-" * 6),
            "other HMAC algorithm": _signed(self.claims(token_type), algorithm="HS512"),
            "tampered payload": f"{header}.{_b64(self.claims(token_type, user_id='1'))}.{signature}",
            "junk after signature": f"{valid}!!!!",
            "wrong token type": _signed(self.claims(other)),
            "no expiry": _signed(self.claims(token_type, exp=None)),
            "no token id": _signed(self.claims(token_type, jti=None)),
            "expired": _signed(self.claims(token_type, exp=int(time.time()) - 60)),
            "non-numeric expiry": _signed(self.claims(token_type, exp=[1])),
            "expiry as text": _signed(self.claims(token_type, exp=str(int(time.time()) + 600))),
            "expiry beyond year 9999": _signed(self.claims(token_type, exp=10**12)),
            "expiry beyond the time range": _signed(self.claims(token_type, exp=10**20)),
        }

    def test_refresh_rejects_invalid_tokens(self):
        for name, token in self.invalid_tokens("refresh").items():
            with self.subTest(name):
                response = self.refresh(token)

                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
                self.assertEqual(response.data["code"], "token_not_valid")

    def malformed_claims(self):
        """Correctly signed refresh tokens whose claims cannot be used. Making
        one requires the signing key."""
        claims = {
            "no id": {"jti": None},
            "id is not a string": {"jti": 123},
            "id is a list": {"jti": ["c" * 32]},
            "id is empty": {"jti": ""},
            "id is blank": {"jti": "   "},
            "id has a NUL character": {"jti": "c\x00c"},
            "id is not valid text": {"jti": "\ud800"},
            "id is too long to store": {"jti": "c" * 256},
        }
        tokens = {name: _signed(self.claims(**changes)) for name, changes in claims.items()}
        tokens["id is null"] = _signed({**self.claims(), "jti": None})
        return tokens

    def test_refresh_rejects_signed_tokens_with_malformed_claims(self):
        for name, token in self.malformed_claims().items():
            with self.subTest(name):
                response = self.refresh(token)

                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
                self.assertEqual(set(response.json()) - {"localization"}, {"detail", "code"})
                self.assertEqual(response.json()["code"], "token_not_valid")
                self.assertIn("WWW-Authenticate", response.headers)
                for internal in ("KeyError", "ValueError", "Traceback", "payload", "Exception"):
                    self.assertNotIn(internal, response.content.decode())

    def test_logout_rejects_signed_tokens_with_malformed_claims(self):
        self.bearer(AccessToken.for_user(self.user))
        for name, token in self.malformed_claims().items():
            with self.subTest(name):
                response = self.client.post(self.logout_url, {"refresh": token}, format="json")

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(set(response.json()), {"detail", "localization"})
        self.assertFalse(BlacklistedToken.objects.exists())

    def test_unrelated_errors_are_not_reported_as_an_invalid_token(self):
        """Only bad tokens become a 401. A real fault must stay a 500."""
        for error in (KeyError("unrelated"), ValueError("unrelated"), DatabaseError("unrelated")):
            with self.subTest(type(error).__name__), patch.object(
                BlacklistedToken.objects, "filter", side_effect=error
            ):
                response = self.refresh(_signed(self.claims()))
                self.assertEqual(
                    response.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR
                )

    def test_protected_endpoint_rejects_invalid_tokens(self):
        for name, token in self.invalid_tokens("access").items():
            with self.subTest(name):
                self.bearer(token)
                response = self.client.get(self.me_url)

                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
                self.assertNotIn("username", response.data)

    def test_refresh_field_must_be_a_non_blank_string(self):
        for value in ("", None, [], {}):
            with self.subTest(value=value):
                self.assertEqual(
                    self.refresh(value).status_code, status.HTTP_400_BAD_REQUEST
                )

    def test_logout_rejects_non_string_and_expired_refresh_tokens(self):
        expired = RefreshToken.for_user(self.user)
        expired.set_exp(lifetime=-timedelta(minutes=1))
        self.bearer(AccessToken.for_user(self.user))

        for value in (123, ["x"], str(expired)):
            with self.subTest(value=type(value).__name__):
                response = self.client.post(
                    self.logout_url, {"refresh": value}, format="json"
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class UserIdClaimTests(TokenSecurityTestsBase):
    """Correctly signed tokens whose user id is not one this project issues.

    Django converts lookup values, so `true` used to mean user 1 and 42.9 user
    42, and values it cannot convert were a 500. Making one requires the
    signing key.
    """

    MISSING = object()

    def setUp(self):
        super().setUp()
        # The account that `true` was converted to.
        User.objects.create_user(
            pk=1, username="firstuser", phone_number="9812345670", password=self.password
        )

    def token(self, token_type, user_id):
        now = int(time.time())
        payload = {"token_type": token_type, "exp": now + 600, "iat": now, "jti": "d" * 32}
        if user_id is not self.MISSING:
            payload["user_id"] = user_id
        return _signed(payload)

    def malformed_user_ids(self):
        pk = self.user.pk
        return {
            "missing": self.MISSING,
            "null": None,
            "empty": "",
            "blank": " ",
            "text": "abc",
            "true": True,
            "false": False,
            "whole float": float(pk),
            "fraction": pk + 0.9,
            "fraction as text": f"{pk}.9",
            "surrounding spaces": f" {pk} ",
            "trailing newline": f"{pk}\n",
            "plus sign": f"+{pk}",
            "leading zero": f"0{pk}",
            "underscore": "987_654",
            "non-ASCII digits": "९८७६५४",
            "zero": 0,
            "zero as text": "0",
            "negative": -pk,
            "negative as text": f"-{pk}",
            "above bigint": 2**63,
            "above bigint as text": str(2**63),
            "very large": 10**400,
            "very long text": "9" * 5_000,
            "NaN": math.nan,
            "infinity": math.inf,
            "minus infinity": -math.inf,
            "list": [pk],
            "object": {"id": pk},
            "NUL character": f"{pk}\x00",
            "not valid text": "\ud800",
        }

    def test_text_and_integer_user_ids_are_accepted(self):
        # SimpleJWT 5.5.1 issues text. Older releases issued integers.
        for user_id in (str(self.user.pk), self.user.pk):
            with self.subTest(type(user_id).__name__):
                self.bearer(self.token("access", user_id))
                self.assertEqual(self.client.get(self.me_url).data["id"], self.user.pk)
                self.assertEqual(
                    self.refresh(self.token("refresh", user_id)).status_code,
                    status.HTTP_200_OK,
                )

    def test_protected_endpoint_rejects_malformed_user_ids(self):
        for name, user_id in self.malformed_user_ids().items():
            with self.subTest(name):
                self.bearer(self.token("access", user_id))
                response = self.client.get(self.me_url)

                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
                self.assertEqual(response.json()["code"], "token_not_valid")
                self.assertIn("WWW-Authenticate", response.headers)

    def test_refresh_rejects_malformed_user_ids(self):
        for name, user_id in self.malformed_user_ids().items():
            with self.subTest(name):
                response = self.refresh(self.token("refresh", user_id))

                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
                self.assertEqual(set(response.json()) - {"localization"}, {"detail", "code"})
                self.assertEqual(response.json()["code"], "token_not_valid")

    def test_logout_rejects_malformed_user_ids(self):
        self.bearer(AccessToken.for_user(self.user))
        for name, user_id in self.malformed_user_ids().items():
            with self.subTest(name):
                response = self.client.post(
                    self.logout_url, {"refresh": self.token("refresh", user_id)}, format="json"
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(BlacklistedToken.objects.exists())

    def test_unknown_user_is_still_reported_as_not_found(self):
        for user_id in ("123", str(2**63 - 1)):
            with self.subTest(user_id):
                self.bearer(self.token("access", user_id))
                response = self.client.get(self.me_url)

                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
                self.assertEqual(response.json()["code"], "user_not_found")

    def test_unrelated_errors_on_a_protected_endpoint_stay_server_errors(self):
        self.bearer(self.token("access", str(self.user.pk)))
        for error in (ValueError("unrelated"), OverflowError("unrelated"), DatabaseError("unrelated")):
            with self.subTest(type(error).__name__), patch.object(
                User.objects, "get", side_effect=error
            ):
                self.assertEqual(
                    self.client.get(self.me_url).status_code,
                    status.HTTP_500_INTERNAL_SERVER_ERROR,
                )


class TokenLifecycleTests(TokenSecurityTestsBase):
    def test_login_refresh_logout_cycle(self):
        login = self.client.post(
            self.login_url,
            {"username": self.user.username, "password": self.password},
            format="json",
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK)

        refreshed = self.refresh(login.data["refresh"])
        self.assertEqual(refreshed.status_code, status.HTTP_200_OK)
        self.bearer(refreshed.data["access"])
        self.assertEqual(self.client.get(self.me_url).data["username"], self.user.username)

        logout = self.client.post(
            self.logout_url, {"refresh": login.data["refresh"]}, format="json"
        )
        self.assertEqual(logout.status_code, status.HTTP_204_NO_CONTENT)

        # Neither the blacklisted token nor a re-encoded copy may be used again.
        for token in (login.data["refresh"], login.data["refresh"] + "="):
            self.assertEqual(
                self.refresh(token).status_code, status.HTTP_401_UNAUTHORIZED
            )

    def test_token_for_an_inactive_user_is_rejected(self):
        token = AccessToken.for_user(self.user)
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.bearer(token)

        self.assertEqual(
            self.client.get(self.me_url).status_code, status.HTTP_401_UNAUTHORIZED
        )


    def test_refresh_token_of_an_inactive_or_deleted_user_is_rejected(self):
        token = str(RefreshToken.for_user(self.user))
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        inactive = self.refresh(token)
        self.user.delete()
        deleted = self.refresh(token)

        for response in (inactive, deleted):
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        # The caller cannot tell a deleted account from a disabled one.
        self.assertEqual(deleted.json(), inactive.json())

    def test_refresh_token_is_reusable_because_rotation_is_off(self):
        token = str(RefreshToken.for_user(self.user))

        for _ in range(2):
            response = self.refresh(token)
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(set(response.data), {"access"})
        self.assertFalse(BlacklistedToken.objects.exists())

    def test_rotation_and_blacklisting_work_when_enabled(self):
        token = str(RefreshToken.for_user(self.user))

        with (
            patch.object(api_settings, "ROTATE_REFRESH_TOKENS", True),
            patch.object(api_settings, "BLACKLIST_AFTER_ROTATION", True),
        ):
            rotated = self.refresh(token)
            self.assertEqual(rotated.status_code, status.HTTP_200_OK)
            self.assertNotEqual(rotated.data["refresh"], token)
            self.assertEqual(self.refresh(token).status_code, status.HTTP_401_UNAUTHORIZED)
            self.assertEqual(
                self.refresh(rotated.data["refresh"]).status_code, status.HTTP_200_OK
            )


class PreUpgradeTokenTests(TokenSecurityTestsBase):
    """Sessions that started before the upgrade must keep working."""

    def setUp(self):
        super().setUp()
        backend = patch(
            "rest_framework_simplejwt.state.token_backend",
            TokenBackend("HS256", LEGACY_KEY),
        )
        backend.start()
        self.addCleanup(backend.stop)

    def test_access_token_authenticates_and_role_checks_still_apply(self):
        self.bearer(LEGACY_ACCESS)

        self.assertEqual(self.client.get(self.me_url).data["id"], self.user.pk)
        self.assertEqual(
            self.client.get(reverse("accounts:worker_only")).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("accounts:employer_only")).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_refresh_token_can_be_refreshed_then_revoked(self):
        refreshed = self.refresh(LEGACY_REFRESH)
        self.assertEqual(refreshed.status_code, status.HTTP_200_OK)

        self.bearer(refreshed.data["access"])
        logout = self.client.post(
            self.logout_url, {"refresh": LEGACY_REFRESH}, format="json"
        )
        self.assertEqual(logout.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(
            self.refresh(LEGACY_REFRESH).status_code, status.HTTP_401_UNAUTHORIZED
        )
