import re

from django.db import models
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

# Size of OutstandingToken.jti, where the id of a revoked token is stored.
MAX_TOKEN_ID_LENGTH = 255

# User.id is a BigAutoField: 1 to 2**63 - 1, at most 19 digits.
MAX_USER_ID = models.BigIntegerField.MAX_BIGINT
USER_ID_TEXT = re.compile(r"[1-9][0-9]{0,18}")


class ClaimChecksMixin:
    """Refuse signed tokens with unusable claims, which SimpleJWT 5.5.1 passes
    on to Django or datetime."""

    def verify(self, *args, **kwargs):
        super().verify(*args, **kwargs)
        self._check_user_id()

    def check_exp(self, *args, **kwargs):
        try:
            super().check_exp(*args, **kwargs)
        except (TypeError, ValueError, OverflowError, OSError) as error:
            # Not a number, or beyond what datetime supports. SimpleJWT only
            # converts and compares the claim here.
            raise TokenError("Token has no valid expiry") from error

    def _check_user_id(self):
        # Compare with the exact form that is issued. Django would convert the
        # value for the lookup: true to user 1, 42.9 to user 42.
        user_id = self.payload.get(api_settings.USER_ID_CLAIM)
        if isinstance(user_id, str) and USER_ID_TEXT.fullmatch(user_id):
            user_id = int(user_id)
        # type() rather than isinstance(), because True is an int.
        if type(user_id) is not int or not 1 <= user_id <= MAX_USER_ID:
            raise TokenError("Token has no valid user")


class ValidatedAccessToken(ClaimChecksMixin, AccessToken):
    """The access token accepted by JWTAuthentication; see SIMPLE_JWT."""


class ValidatedRefreshToken(ClaimChecksMixin, RefreshToken):
    """Use this class wherever a refresh token is received from a client.

    SimpleJWT 5.5.1 looks the token id up in the blacklist before it checks
    that the id exists, so a signed token without one raised KeyError (HTTP
    500).
    """

    def verify(self, *args, **kwargs):
        self._check_token_id()
        super().verify(*args, **kwargs)

    def _check_token_id(self):
        token_id = self.payload.get(api_settings.JTI_CLAIM)
        # isprintable() also refuses NUL and lone surrogates, which the
        # database cannot store.
        if (
            not isinstance(token_id, str)
            or not token_id.strip()
            or not token_id.isprintable()
            or len(token_id) > MAX_TOKEN_ID_LENGTH
        ):
            raise TokenError("Token has no valid id")
