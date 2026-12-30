import unicodedata
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)

from config.api_messages import message
from profiles.models import EmployerProfile, WorkerProfile

from .tokens import ValidatedRefreshToken


User = get_user_model()
MAX_FULL_NAME_LENGTH = User._meta.get_field("first_name").max_length
NAME_PUNCTUATION = " -.'\u2019"
# Nepali and other Indic spellings use these invisible characters inside words.
NAME_JOINERS = "\u200c\u200d"


def is_personal_name(value):
    """Letters of any script with their combining marks, plus common name
    punctuation. Keep in step with frontend/src/validation/auth.ts."""
    in_word = has_letter = False
    for char in value:
        category = unicodedata.category(char)
        if category.startswith("L"):
            in_word = has_letter = True
        elif char in NAME_PUNCTUATION:
            in_word = False
        elif not (in_word and (category.startswith("M") or char in NAME_JOINERS)):
            return False
    return has_letter


class CurrentUserSerializer(serializers.ModelSerializer):
    """Safe account information returned by the /me/ endpoint."""

    full_name = serializers.SerializerMethodField()
    display_name = serializers.CharField(source="get_display_name", read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "full_name",
            "display_name",
            "email",
            "phone_number",
            "role",
            "is_contact_verified",
        )
        read_only_fields = fields

    def get_full_name(self, instance):
        return instance.get_full_name()


class LoginTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Resolve a username, phone number, or unambiguous email before JWT authentication."""

    def validate(self, attrs):
        identifier = attrs.get(self.username_field)

        # Preserve exact usernames, including legacy ones that look like emails.
        if identifier and not User.objects.filter(username=identifier).exists():
            user = User.objects.filter(phone_number=identifier).first()
            if user is None and "@" in identifier:
                # Older accounts can share an email. Never pick one arbitrarily.
                matches = list(User.objects.filter(email__iexact=identifier)[:2])
                if len(matches) == 1:
                    user = matches[0]
            if user is not None:
                attrs[self.username_field] = user.get_username()

        return super().validate(attrs)


class RefreshSerializer(TokenRefreshSerializer):
    """Exchange a refresh token, refusing malformed ones with HTTP 401."""

    token_class = ValidatedRefreshToken

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except User.DoesNotExist as error:
            # The account was deleted after the token was issued. Answer as for
            # a disabled account.
            raise AuthenticationFailed(
                self.error_messages["no_active_account"], "no_active_account"
            ) from error


class RegisterSerializer(serializers.ModelSerializer):
    """Register a worker or employer account."""

    full_name = serializers.CharField(write_only=True, max_length=MAX_FULL_NAME_LENGTH)

    password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
    )

    role = serializers.ChoiceField(
        choices=User.Role.choices,
    )

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "full_name",
            "email",
            "phone_number",
            "password",
            "role",
        )
        read_only_fields = ("id", "username")

    def to_representation(self, instance):
        representation = super().to_representation(instance)
        representation["full_name"] = instance.get_full_name()
        return representation

    def validate_email(self, value):
        if value and User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(message("email_taken"))
        return value

    def validate_phone_number(self, value):
        if len(value) != 10 or not value.isascii() or not value.isdecimal():
            raise serializers.ValidationError(
                message("phone_digits")
            )

        return value

    def validate_full_name(self, value):
        normalized = " ".join(unicodedata.normalize("NFC", value).split())

        if not is_personal_name(normalized):
            raise serializers.ValidationError(
                message("name_characters")
            )

        # Normalizing can lengthen some Devanagari letters.
        if len(normalized) > MAX_FULL_NAME_LENGTH:
            raise serializers.ValidationError(
                message("name_too_long", max_length=MAX_FULL_NAME_LENGTH)
            )

        return normalized

    @transaction.atomic
    def create(self, validated_data):
        password = validated_data.pop("password")
        full_name = validated_data.pop("full_name")

        user = User.objects.create_user(
            username=f"account-{uuid4().hex}",
            first_name=full_name,
            password=password,
            **validated_data,
        )

        if user.role == User.Role.WORKER:
            WorkerProfile.objects.create(user=user)

        elif user.role == User.Role.EMPLOYER:
            EmployerProfile.objects.create(user=user)

        return user
