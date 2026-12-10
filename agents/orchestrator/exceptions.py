"""Error classification distinguishing recoverable infrastructure failures from permanent errors."""

from __future__ import annotations

from typing import Any


class PipelineOrchestrationError(RuntimeError):
    """Base error raised during pipeline orchestration."""

    def __init__(
        self,
        message: str,
        *,
        stage: str = "orchestrator",
        retryable: bool = False,
        error_type: str | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.retryable = retryable
        self.error_type = error_type or self.__class__.__name__


class RecoverableStageError(PipelineOrchestrationError):
    """Transient DB, Neo4j, ChromaDB, or upstream rate-limit/timeout failure safe to retry."""

    def __init__(self, message: str, *, stage: str, error_type: str | None = None) -> None:
        super().__init__(message, stage=stage, retryable=True, error_type=error_type)


class PermanentStageError(PipelineOrchestrationError):
    """Permanent validation, credential, or eligibility failure that must NOT be retried."""

    def __init__(self, message: str, *, stage: str, error_type: str | None = None) -> None:
        super().__init__(message, stage=stage, retryable=False, error_type=error_type)


_PERMANENT_TYPE_NAMES = frozenset(
    {
        "ExtractorCredentialsError",
        "ExtractorOutputError",
        "ExtractionEligibilityError",
        "ExtractionNotFoundError",
        "CleanerNotFoundError",
        "ClassificationNotFoundError",
        "LinkingNotFoundError",
        "GraphNotFoundError",
        "EmbeddingCredentialsError",
        "EmbeddingDimensionError",
        "EmbeddingNotFoundError",
        "ValidationError",
        "ValueError",
        "KeyError",
        "TypeError",
        "PermanentStageError",
    }
)

_RECOVERABLE_TYPE_NAMES = frozenset(
    {
        "OperationalError",
        "TimeoutError",
        "ConnectionError",
        "ServiceUnavailable",
        "SessionExpired",
        "TransientError",
        "GraphBuilderPersistenceError",
        "EmbedderPersistenceError",
        "ExtractorProviderError",
        "EmbeddingProviderError",
        "RecoverableStageError",
    }
)


def classify_stage_exception(stage: str, exc: Exception) -> tuple[bool, str, str]:
    """Return `(retryable, error_type, sanitized_message)` for any stage exception."""
    if isinstance(exc, PipelineOrchestrationError):
        return exc.retryable, exc.error_type, _sanitize_error_message(str(exc))

    err_type = type(exc).__name__
    msg = _sanitize_error_message(str(exc) or err_type)

    # Check MRO names carefully (e.g. ExtractorCredentialsError is subclass of ExtractorProviderError)
    mro_names = [cls.__name__ for cls in type(exc).__mro__]
    for name in mro_names:
        if name in _PERMANENT_TYPE_NAMES:
            return False, err_type, msg
        if name in _RECOVERABLE_TYPE_NAMES:
            return True, err_type, msg

    return False, err_type, msg


def _sanitize_error_message(raw_msg: str) -> str:
    """Truncate and strip potential key-like tokens before persisting error summaries."""
    cleaned = " ".join(raw_msg.split())
    for marker in ("sk-", "sk-ant-", "x-api-key", "Bearer "):
        if marker in cleaned:
            idx = cleaned.find(marker)
            cleaned = cleaned[:idx] + f"{marker}[REDACTED]"
    return cleaned[:400]


def make_error_record(stage: str, exc: Exception) -> dict[str, Any]:
    retryable, err_type, msg = classify_stage_exception(stage, exc)
    return {
        "stage": stage,
        "error_type": err_type,
        "message": msg,
        "retryable": retryable,
    }
