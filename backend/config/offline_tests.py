"""Keeps automated tests away from live AI providers and the internet.

A developer's ``.env`` may enable Groq, Gemini, Geoapify or E5 for the local application.
Tests must ignore that, whichever settings module they run with:

* ``offline_ai_settings`` switches every provider off and drops the API keys and
  shared quota files. The test settings modules apply it explicitly.
* ``OfflineTestRunner`` (``settings.TEST_RUNNER``, read only by ``manage.py test``)
  applies it again for any other settings module, and refuses connections that
  leave this machine.

Tests of a provider still work: they override its settings and use a fake client.
Live evaluation commands do not use the runner, so they are unaffected.
"""

import ipaddress
import os
import socket

from django.conf import settings
from django.test.runner import DiscoverRunner, ParallelTestSuite, _init_worker
from django.test.utils import override_settings

# Read by the Hugging Face libraries when they are first imported.
_HUGGING_FACE_OFFLINE = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")

_PROVIDER_OFF = {"ENABLED": False, "API_KEY": "", "QUOTA_LEDGER_PATH": "", "CIRCUIT_BREAKER_PATH": ""}


def offline_ai_settings(current):
    """Return the settings that disable live AI, based on a mapping of current ones."""
    return {
        "NLP_ENABLED": False,
        "NLP_PROVIDER": "gemini",
        "GEMINI_NLP": {**current["GEMINI_NLP"], **_PROVIDER_OFF, "MODEL": "gemini-4-hydrogen"},
        "GROQ_NLP": {**current["GROQ_NLP"], **_PROVIDER_OFF, "DIAGNOSTIC_STATE_PATH": ""},
        "GROQ_DIAGNOSTIC": {**current["GROQ_DIAGNOSTIC"], "API_KEY": ""},
        "GEOAPIFY_ROUTING": {**current["GEOAPIFY_ROUTING"], "ENABLED": False, "API_KEY": ""},
        # The real model is never loaded in the unit suite - see
        # taxonomy/test_embeddings.py, which mocks the embedding backend.
        "EMBEDDINGS": {
            **current["EMBEDDINGS"],
            "ENABLED": False,
            "PRELOAD": False,
            "INDEX_DIR": "/tmp/karmasheel-test-embeddings-index-unused",
        },
    }


class LiveRequestBlocked(BaseException):
    """A test tried to leave this machine.

    Not an ``Exception``: the providers turn those into an ordinary "unavailable"
    result, which would hide the attempt instead of failing the test.
    """


_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo


def _require_local(host):
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host in (None, "", "localhost"):
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    raise LiveRequestBlocked(f"Tests must not connect to {host!r}. Use a fake client.")


def _guarded_getaddrinfo(host, *args, **kwargs):
    _require_local(host)
    return _real_getaddrinfo(host, *args, **kwargs)


def _guarded_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _require_local(address[0])
    return _real_connect(self, address)


def _guarded_connect_ex(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _require_local(address[0])
    return _real_connect_ex(self, address)


def network_is_blocked():
    return socket.getaddrinfo is _guarded_getaddrinfo and socket.socket.connect is _guarded_connect


class Offline:
    """Switch live AI off and refuse outside connections; restore everything on exit.

    A plain class: nothing is undone if a context is entered and never exited,
    which is what a worker process needs.
    """

    def __enter__(self):
        self._environment = {name: os.environ.get(name) for name in _HUGGING_FACE_OFFLINE}
        self._network = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex
        self._settings = None
        try:
            os.environ.update(dict.fromkeys(_HUGGING_FACE_OFFLINE, "1"))
            socket.getaddrinfo = _guarded_getaddrinfo
            socket.socket.connect = _guarded_connect
            socket.socket.connect_ex = _guarded_connect_ex
            names = ("GEMINI_NLP", "GROQ_NLP", "GROQ_DIAGNOSTIC", "GEOAPIFY_ROUTING", "EMBEDDINGS")
            override = override_settings(**offline_ai_settings({name: getattr(settings, name) for name in names}))
            override.enable()
            self._settings = override
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc_info):
        try:
            if self._settings is not None:
                self._settings.disable()
        finally:
            socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = self._network
            for name, value in self._environment.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def _init_offline_worker(*args):
    # Forked workers inherit the parent's protection. Others start without it, and
    # Django's initializer loads the applications and runs the system checks.
    if not network_is_blocked():
        Offline().__enter__()  # until the worker process ends
    try:
        _init_worker(*args)
    except LiveRequestBlocked as exc:
        # Django reports only an Exception here; anything else restarts workers forever.
        raise RuntimeError(f"Worker initialization was blocked: {exc}") from exc


class OfflineParallelTestSuite(ParallelTestSuite):
    init_worker = _init_offline_worker


class OfflineTestRunner(DiscoverRunner):
    parallel_test_suite = OfflineParallelTestSuite

    def run_tests(self, *args, **kwargs):
        # Not setup/teardown_test_environment(): Django skips the teardown when
        # building the suite or the databases fails.
        with Offline():
            return super().run_tests(*args, **kwargs)
