"""Typed error hierarchy for OrgMind's provider-neutral AI layer (spec §18.7)."""

from __future__ import annotations


class AIProviderError(RuntimeError):
    """Base error raised by AI provider adapters and the provider registry."""

    http_status_code: int = 503
    error_code: str = "provider_error"

    def __init__(
        self,
        message: str,
        *,
        provider_id: str | None = None,
        model_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.provider_id = provider_id
        self.model_id = model_id


class ProviderUnavailable(AIProviderError):
    """Raised when the configured provider endpoint cannot be reached or returns 5xx."""

    http_status_code = 503
    error_code = "provider_unavailable"


class MissingCredentials(AIProviderError):
    """Raised when a hosted provider lacks configured API credentials or Admin opt-in."""

    http_status_code = 503
    error_code = "missing_credentials"


class UnsupportedModel(AIProviderError):
    """Raised when a provider or model is unknown, disabled, or mismatched for a capability."""

    http_status_code = 400
    error_code = "unsupported_model"


class Timeout(AIProviderError):
    """Raised when a provider request exceeds the configured timeout budget."""

    http_status_code = 503
    error_code = "timeout"


class RateLimited(AIProviderError):
    """Raised when an upstream AI provider returns HTTP 429 rate limiting."""

    http_status_code = 429
    error_code = "rate_limited"


class MalformedOutput(AIProviderError):
    """Raised when a provider emits invalid JSON or fails structured schema validation."""

    http_status_code = 400
    error_code = "malformed_output"


def ai_error_to_http_status(exc: AIProviderError) -> int:
    """Map typed AIProviderError subclasses onto actionable HTTP status codes (503/400/429)."""
    return getattr(exc, "http_status_code", 503)
