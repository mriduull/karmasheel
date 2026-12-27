"""Adds message codes to error responses. See docs/API_MESSAGES.md.

The body keeps its shape. One extra key, ``localization``, lists the messages in
it that have a code, each with the path to its English text::

    {
      "score": ["This field is required."],
      "localization": [{"path": ["score", 0], "code": "field_required", "params": {}}]
    }
"""

from pathlib import PurePath

from django.contrib.auth.password_validation import (
    MinimumLengthValidator,
    get_default_password_validators,
)
from django.core.validators import FileExtensionValidator
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import exception_handler as rest_framework_exception_handler

from .api_messages import message, placeholders, reference, render, template

LOCALIZATION_KEY = "localization"

# Codes that REST framework, SimpleJWT and Django's validators use, and the
# messages each can mean. One is chosen only if its English is what the library
# actually said, so an unexpected text stays without a code instead of getting a
# wrong one.
LIBRARY_MESSAGES = {
    "required": ("field_required",),
    "null": ("field_null",),
    "blank": ("field_blank",),
    "max_length": ("text_too_long", "list_too_long", "file_name_too_long"),
    "min_value": ("number_too_small",),
    "max_value": ("number_too_large",),
    "max_digits": ("too_many_digits",),
    "max_decimal_places": ("too_many_decimal_places",),
    "max_whole_digits": ("too_many_whole_digits",),
    "invalid": ("number_invalid", "integer_invalid", "email_invalid", "pan_vat_digits"),
    "invalid_choice": ("choice_invalid",),
    "does_not_exist": ("reference_not_found",),
    "unique": ("phone_taken", "pan_vat_exists"),
    "empty": ("file_empty",),
    "invalid_extension": ("file_type_not_allowed",),
    "password_too_short": ("password_too_short",),
    "password_too_common": ("password_too_common",),
    "password_entirely_numeric": ("password_entirely_numeric",),
    "not_authenticated": ("not_authenticated",),
    "authentication_failed": ("authentication_failed", "account_not_found", "account_inactive"),
    "permission_denied": ("permission_denied",),
    "not_found": ("not_found",),
    "throttled": ("throttled", "throttled_wait"),
    "no_active_account": ("login_failed", "account_not_active"),
    "token_not_valid": ("session_not_valid", "token_invalid", "token_expired", "token_revoked"),
}


def _field_at(serializer, path):
    """The field that a path of error keys leads to, and the value sent for it."""
    field, value = serializer, getattr(serializer, "initial_data", None)
    for key in path:
        if isinstance(field, serializers.Serializer):
            field = field.fields.get(key)
        elif isinstance(field, serializers.ListField):
            field, key = field.child, int(key)
        else:
            break
        try:
            value = value[key]
        except (KeyError, IndexError, TypeError):
            value = None
    return field, value


def _library_params(serializer, path, exc):
    """Every value the library may have put into its message."""
    params = {"count": getattr(exc, "wait", None)}
    for validator in get_default_password_validators():
        if isinstance(validator, MinimumLengthValidator):
            params["min_length"] = validator.min_length
    if serializer is None:
        return params

    # The last step of a path is the position within the field's list of errors.
    field, value = _field_at(serializer, path[:-1])
    for name in ("max_length", "min_value", "max_value", "max_digits", "max_whole_digits"):
        params[name] = getattr(field, name, None)
    params["max_decimal_places"] = getattr(field, "decimal_places", None)
    params["value"] = str(value)
    if isinstance(field, serializers.FileField) and hasattr(value, "name"):
        params["length"] = len(value.name)
        params["extension"] = PurePath(value.name).suffix[1:].lower()
        for validator in field.validators:
            if isinstance(validator, FileExtensionValidator):
                params["allowed_extensions"] = ", ".join(validator.allowed_extensions)
    return params


def _library_reference(text, path, serializer, exc):
    candidates = LIBRARY_MESSAGES.get(getattr(text, "code", None), ())
    if not candidates:
        return None
    available = _library_params(serializer, path, exc)
    for code in candidates:
        names = placeholders(template(code, available))
        if any(available.get(name) is None for name in names):
            continue
        params = {name: available[name] for name in sorted(names)}
        if render(code, params) == str(text):
            return {"code": code, "params": params}
    return None


def _messages_in(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _messages_in(value, (*path, str(key)))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _messages_in(value, (*path, index))
    elif isinstance(node, str):
        yield path, node


def add_localization(data, *, serializer=None, exc=None):
    """A copy of an error body with the codes of its messages, if it has any."""
    entries = []
    for path, text in _messages_in(data):
        found = reference(text) or _library_reference(text, path, serializer, exc)
        if found is not None:
            entries.append({"path": list(path), **found})
    if not entries:
        return data
    data = data.copy()
    data[LOCALIZATION_KEY] = entries
    return data


def exception_handler(exc, context):
    response = rest_framework_exception_handler(exc, context)
    if response is not None and isinstance(response.data, dict):
        response.data = add_localization(
            response.data, serializer=getattr(response.data, "serializer", None), exc=exc
        )
    return response


def message_response(text, status):
    """``{"detail": ...}`` for a string made by ``message()``."""
    return Response(add_localization({"detail": text}), status=status)


def coded_error(code, status, **params):
    return message_response(message(code, **params), status)
