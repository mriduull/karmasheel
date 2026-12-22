from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

# Size of OutstandingToken.jti, where the id of a revoked token is stored.
MAX_TOKEN_ID_LENGTH = 255


class ValidatedRefreshToken(RefreshToken):
    """A refresh token whose claims are checked before they reach a query.

    SimpleJWT 5.5.1 looks the token id up in the blacklist before it checks
    that the id exists, so a signed token without one raised KeyError (HTTP
    500). Use this class wherever a refresh token is received from a client.
    """

    def verify(self, *args, **kwargs):
        self._check_token_id()
        self._check_user_id()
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

    def _check_user_id(self):
        user_id = self.payload.get(api_settings.USER_ID_CLAIM)
        user_field = get_user_model()._meta.get_field(api_settings.USER_ID_FIELD)
        try:
            user_field.to_python(user_id)
        except ValidationError as error:
            raise TokenError("Token has no valid user") from error
