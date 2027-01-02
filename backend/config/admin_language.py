"""Nepali for the Django administration, and only for it.

The API always answers in English with message codes, so no other page may turn a
translation on. The Nepali text is in backend/locale/ne/ and is a draft: see
docs/LOCALIZATION.md.
"""

from django.apps import apps
from django.conf import settings
from django.utils import translation
from django.utils.cache import patch_vary_headers
from django.utils.functional import Promise
from django.utils.translation import gettext, gettext_lazy

from .api_messages import reference, template

NEPALI = "ne"
APPS = (
    "accounts",
    "applications",
    "jobs",
    "profiles",
    "taxonomy",
    "token_blacklist",
)


# Django writes these image descriptions in English in every language. They are all
# that a screen reader says for a yes/no column and for the search box. Quotes in
# stored text are escaped, so it can never look like this.
FIXED_DESCRIPTIONS = {
    b' alt="True">': ' alt="हो">'.encode(),
    b' alt="False">': ' alt="होइन">'.encode(),
    b' alt="None">': ' alt="थाहा छैन">'.encode(),
    b' alt="Search">': ' alt="खोज्नुहोस्">'.encode(),
}


class AdminLanguageMiddleware:
    """Show the administration in Nepali to whoever chose it there.

    The language of the browser is not used, as on the website.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith(settings.LANGUAGE_COOKIE_PATH):
            return self.get_response(request)

        if request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME) == NEPALI:
            with translation.override(NEPALI):
                response = self.get_response(request)
            response.headers.setdefault("Content-Language", NEPALI)
            self.translate_descriptions(response)
        else:
            response = self.get_response(request)
        patch_vary_headers(response, ("Cookie",))
        return response

    @staticmethod
    def translate_descriptions(response):
        if response.streaming or not response.get("Content-Type", "").startswith("text/html"):
            return
        for english, nepali in FIXED_DESCRIPTIONS.items():
            response.content = response.content.replace(english, nepali)
        if response.has_header("Content-Length"):
            response["Content-Length"] = len(response.content)


def _lazy(text):
    # Django's own names are lazy already, and "" would return the catalogue header.
    return gettext_lazy(text) if text and not isinstance(text, Promise) else text


def translate_model_names():
    """Make the names of apps, models, fields and choices translatable.

    Most of these names are not written anywhere: Django makes them from the code.
    Writing out all of them in the models would need migrations that change nothing.
    Stored values stay the same, and so do the English names.
    """

    for label in APPS:
        app = apps.get_app_config(label)
        app.verbose_name = _lazy(app.verbose_name)
        for model in app.get_models():
            options = model._meta
            if not isinstance(options.verbose_name, Promise):
                # Without a plural in the code, Django adds an "s" to the singular,
                # also to a Nepali one.
                plural = options.original_attrs.get(
                    "verbose_name_plural", f"{options.verbose_name}s"
                )
                options.verbose_name = _lazy(options.verbose_name)
                options.verbose_name_plural = _lazy(plural)
            for field in (*options.local_fields, *options.local_many_to_many):
                field.verbose_name = _lazy(field.verbose_name)
                field.help_text = _lazy(field.help_text)
                if field.choices:
                    field.choices = [
                        (value, _lazy(name)) for value, name in field.flatchoices
                    ]


def translate_message(text):
    """An API message in the language of the page."""
    found = reference(text)
    if found is None:
        return gettext(str(text))
    return gettext(template(found["code"], found["params"])).format(**found["params"])
