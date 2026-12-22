from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenRefreshSerializer

from profiles.models import EmployerProfile, WorkerProfile

from .tokens import ValidatedRefreshToken


User = get_user_model()


class CurrentUserSerializer(serializers.ModelSerializer):
    """Safe account information returned by the /me/ endpoint."""

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "phone_number",
            "role",
            "is_contact_verified",
        )
        read_only_fields = fields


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
            "email",
            "phone_number",
            "password",
            "role",
        )
        read_only_fields = ("id",)

    def validate_phone_number(self, value):
        if len(value) != 10 or not value.isascii() or not value.isdecimal():
            raise serializers.ValidationError(
                "Phone number must contain exactly 10 digits."
            )

        return value

    def validate_username(self, value):
        if len(value) > 30:
            raise serializers.ValidationError(
                "Username must be 30 characters or fewer."
            )

        if not any(char.isalpha() for char in value):
            raise serializers.ValidationError(
                "Username must include at least one letter."
            )

        return value

    @transaction.atomic
    def create(self, validated_data):
        password = validated_data.pop("password")

        user = User.objects.create_user(
            password=password,
            **validated_data,
        )

        if user.role == User.Role.WORKER:
            WorkerProfile.objects.create(user=user)

        elif user.role == User.Role.EMPLOYER:
            EmployerProfile.objects.create(user=user)

        return user
