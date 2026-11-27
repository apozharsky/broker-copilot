"""Provider-level failures. Every one of them ends in a fallback record, never in a lost or blocked ticket."""
from __future__ import annotations


class ProviderError(Exception):
    reason = "provider_error"

    def __init__(self, message: str = "", attempts: int = 1):
        super().__init__(message or self.reason)
        self.attempts = attempts


class ProviderTimeout(ProviderError):
    reason = "provider_timeout"


class ProviderUnavailable(ProviderError):      # 429, 5xx, connection errors after retries
    reason = "provider_unavailable"


class ProviderRejected(ProviderError):         # 4xx other than 429: bad request, auth, unknown model
    reason = "provider_rejected"


class InvalidModelOutput(ProviderError):       # not JSON, wrong schema, invalid enum, broken citations after one repair
    reason = "invalid_model_output"


class CostCapExceeded(ProviderError):
    reason = "cost_cap_exceeded"
