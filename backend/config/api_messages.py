"""Messages for people that clients can show in their own language.

``api_messages.json`` maps each stable code to its English text. The API keeps
sending that text; the code and its parameters travel beside it, so a client can
word the message itself or fall back to the English. See docs/API_MESSAGES.md.
"""

import json
from pathlib import Path
from string import Formatter

from rest_framework.exceptions import ErrorDetail

MESSAGES = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))


class MessageCode(str):
    """A code together with its parameters.

    REST framework and Django rebuild errors from their text and code alone, so
    the parameters have to be part of the code to survive.
    """

    def __new__(cls, code, params=None):
        self = super().__new__(cls, code)
        self.params = params or {}
        return self


def template(code, params):
    text = MESSAGES[code]
    return text if isinstance(text, str) else text["one" if params["count"] == 1 else "other"]


def placeholders(text):
    return {name for _, name, _, _ in Formatter().parse(text) if name}


def _display(value):
    if isinstance(value, dict):
        return value["name"]
    if isinstance(value, list):
        return ", ".join(str(_display(item)) for item in value)
    return value


def render(code, params):
    return template(code, params).format(**{name: _display(value) for name, value in params.items()})


def message(code, **params):
    """The English text of ``code``: a string that also carries code and params.

    Use it wherever the plain sentence was used. Parameters may only hold what
    the sentence already tells, because clients receive them.
    """
    return ErrorDetail(render(code, params), MessageCode(code, params))


def reference(text):
    """``{"code", "params"}`` of a string made by ``message()``, else ``None``."""
    code = getattr(text, "code", None)
    if isinstance(code, MessageCode):
        return {"code": str(code), "params": code.params}
    return None


def skill_reference(skill):
    """A skill as a parameter, with its Nepali display name if it has one."""
    found = {"id": skill.pk, "name": skill.name}
    if skill.name_ne:
        found["name_ne"] = skill.name_ne
    return found
