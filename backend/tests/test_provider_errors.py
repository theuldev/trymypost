from trymypost_ai.infrastructure.provider_errors import classify_provider_error


class ProviderFailure(Exception):
    pass


def test_classifies_missing_credentials_without_returning_exception_text():
    error = ProviderFailure("API key is missing: secret-value-must-not-escape")

    assert classify_provider_error(error) == "provider_missing_credentials"
    assert "secret-value-must-not-escape" not in classify_provider_error(error)


def test_classifies_timeout_and_network_unavailability():
    timeout = TimeoutError("request timed out with token=private")
    connection = ConnectionError("connection refused")

    assert classify_provider_error(timeout) == "provider_unavailable"
    assert classify_provider_error(connection) == "provider_unavailable"


def test_classifies_rate_limit_and_provider_rejection_from_status():
    class StatusError(Exception):
        status_code = 429

    class UnauthorizedError(Exception):
        status_code = 401

    assert classify_provider_error(StatusError("secret response")) == "provider_rate_limited"
    assert classify_provider_error(UnauthorizedError("secret response")) == "provider_rejected"


def test_classifies_provider_server_errors_and_unknown_failures_safely():
    class ServerError(Exception):
        status_code = 503

    assert classify_provider_error(ServerError("private response")) == "provider_unavailable"
    assert classify_provider_error(RuntimeError("private response")) == "operation_failed"


def test_does_not_classify_local_sidecar_errors_as_provider_errors():
    assert classify_provider_error(RuntimeError("desktop backend is not ready")) == "operation_failed"
