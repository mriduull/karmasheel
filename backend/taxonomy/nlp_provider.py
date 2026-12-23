"""Provider-neutral occupational NLP contracts and errors."""

from contextlib import AbstractContextManager
from typing import Any, Protocol, runtime_checkable


class NLPProviderError(Exception):
    code = "provider_error"


class NLPDisabledError(NLPProviderError):
    code = "feature_disabled"


class NLPConfigurationError(NLPProviderError):
    code = "not_configured"


class NLPQuotaError(NLPProviderError):
    code = "quota_exhausted"


class NLPQuotaDeferredError(NLPQuotaError):
    code = "quota_deferred"

    def __init__(self, message, *, restriction, retry_after_seconds):
        super().__init__(message)
        self.restriction = restriction
        self.retry_after_seconds = max(float(retry_after_seconds), 0.0)


class NLPRequestBudgetError(NLPQuotaError):
    code = "evaluation_budget_exhausted"


class NLPTimeoutError(NLPProviderError):
    code = "timeout"


class NLPResponseError(NLPProviderError):
    code = "invalid_response"


class NLPUnavailableError(NLPProviderError):
    code = "provider_unavailable"


@runtime_checkable
class OccupationalNLPProvider(Protocol):
    provider_name: str

    @property
    def model_id(self) -> str: ...

    def analysis_scope(self, max_attempts: int = 2) -> AbstractContextManager: ...
    def extract(self, text: str, *, context: str) -> Any: ...
    def disambiguate_batch(self, requests: list[dict], *, context: str) -> Any: ...
    def telemetry(self) -> dict: ...
