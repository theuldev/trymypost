"""Classify external provider failures without persisting their response text."""

from __future__ import annotations

from typing import Any

PROVIDER_ERROR_CODES = frozenset(
    {
        "provider_missing_credentials",
        "provider_rate_limited",
        "provider_unavailable",
        "provider_rejected",
        "operation_failed",
    }
)


class ProviderFailure(RuntimeError):
    """A safe, stable provider error that never carries provider response text."""

    def __init__(self, code: str):
        if code not in PROVIDER_ERROR_CODES:
            raise ValueError("Unsupported provider error code")
        self.code = code
        super().__init__(code)


def _http_status(error: BaseException) -> int | None:
    for candidate in (error, getattr(error, "response", None)):
        if candidate is None:
            continue
        for attribute in ("status_code", "status"):
            value: Any = getattr(candidate, attribute, None)
            if isinstance(value, int):
                return value
    return None


def _exception_chain(error: BaseException):
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def classify_provider_error(error: BaseException) -> str:
    """Return a stable public code; never return exception/provider text."""
    for current in _exception_chain(error):
        code = getattr(current, "code", None)
        if isinstance(code, str) and code in PROVIDER_ERROR_CODES:
            return code

        status = _http_status(current)
        if status in (408, 425):
            return "provider_unavailable"
        if status == 429:
            return "provider_rate_limited"
        if status in (401, 403):
            return "provider_rejected"
        if status is not None and status >= 500:
            return "provider_unavailable"
        if status is not None and status >= 400:
            return "provider_rejected"

        class_name = type(current).__name__.lower()
        if any(term in class_name for term in ("timeout", "connectionerror", "connecterror")):
            return "provider_unavailable"

        # Inspect only for classification. The value is never returned or logged.
        message = str(current).lower()
        if any(
            term in message
            for term in (
                "api key is missing",
                "api key must be provided",
                "api key must be set",
                "api key is required",
                "api key required for gemini developer api",
                "api key not configured",
                "missing api key",
                "no api key provided",
                "credentials are required",
                "credentials are missing",
            )
        ):
            return "provider_missing_credentials"
        if any(
            term in message
            for term in ("timed out", "timeout", "connection refused", "connection error", "network is unreachable")
        ):
            return "provider_unavailable"
        if any(term in message for term in ("429", "rate limit", "resource_exhausted", "quota exceeded")):
            return "provider_rate_limited"
        if any(term in message for term in ("invalid api key", "unauthorized", "authentication failed", "forbidden")):
            return "provider_rejected"

    return "operation_failed"
