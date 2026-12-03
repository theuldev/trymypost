from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.security import tokens
from trymypost_ai.infrastructure.security.passwords import hash_password, verify_password
from trymypost_ai.infrastructure.security.rate_limit import SlidingWindowLimiter

API = "/api/v1"
PASSWORD = "correct-horse-battery"


@pytest.fixture
def anon(api_app) -> TestClient:
    return TestClient(api_app)


def _register(client: TestClient, email="ana@example.com", password=PASSWORD, **extra):
    return client.post(f"{API}/auth/register", json={"email": email, "password": password, **extra})


def test_health_is_public(anon):
    assert anon.get(f"{API}/health").json() == {"status": "ok", "version": "1.0.0"}


def test_register_returns_token_and_profile(anon):
    response = _register(anon, "Ana@Example.com", display_name="Ana")

    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == get_settings().access_token_minutes * 60
    assert body["user"]["email"] == "ana@example.com"
    assert body["user"]["display_name"] == "Ana"
    assert "password" not in response.text and "password_hash" not in response.text


def test_register_rejects_duplicate_email_case_insensitively(anon):
    assert _register(anon, "ana@example.com").status_code == 201
    duplicate = _register(anon, "ANA@example.com")

    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "email_already_registered"


@pytest.mark.parametrize("password", ["short", "x" * 257])
def test_register_rejects_weak_or_oversized_passwords(anon, password):
    assert _register(anon, password=password).status_code == 422


def test_register_can_be_closed(anon, monkeypatch):
    monkeypatch.setenv("REGISTRATION_OPEN", "false")
    get_settings.cache_clear()
    try:
        response = _register(anon)
    finally:
        monkeypatch.delenv("REGISTRATION_OPEN")
        get_settings.cache_clear()

    assert response.status_code == 403
    assert response.json()["detail"] == "registration_closed"


def test_login_me_and_wrong_password(anon):
    _register(anon)

    bad = anon.post(f"{API}/auth/login", json={"email": "ana@example.com", "password": "wrong-password"})
    unknown = anon.post(f"{API}/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()  # no account enumeration

    login = anon.post(f"{API}/auth/login", json={"email": "ana@example.com", "password": PASSWORD})
    assert login.status_code == 200
    me = anon.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "ana@example.com"


def test_login_is_rate_limited_per_account(anon):
    _register(anon)
    for _ in range(8):
        assert anon.post(f"{API}/auth/login", json={"email": "ana@example.com", "password": "bad-password"}).status_code == 401

    blocked = anon.post(f"{API}/auth/login", json={"email": "ana@example.com", "password": PASSWORD})
    assert blocked.status_code == 429


@pytest.mark.parametrize(
    "path",
    ["/auth/me", "/history", "/settings", "/resume-evaluation/documents", "/company-profile", "/candidate-profile", "/code-presets"],
)
def test_protected_routes_require_a_token(anon, path):
    response = anon.get(f"{API}{path}")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_tampered_expired_and_foreign_tokens_are_rejected(anon, api_app):
    user_id = _register(anon).json()["user"]["id"]
    good, _ = tokens.create_access_token(user_id)
    expired, _ = tokens.create_access_token(user_id, now=datetime.now(timezone.utc) - timedelta(days=30))
    forged = jwt.encode({"sub": user_id, "iss": "trymypost", "exp": 4102444800}, "another-secret", algorithm="HS256")
    no_exp = jwt.encode({"sub": user_id, "iss": "trymypost"}, "test-only-secret-not-for-production-use", algorithm="HS256")
    ghost, _ = tokens.create_access_token("00000000-0000-0000-0000-000000000000")

    assert anon.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {good}"}).status_code == 200
    for token in (expired, forged, no_exp, ghost, good + "x", "not-a-jwt"):
        response = anon.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, token


def test_password_hashing_round_trip():
    stored = hash_password(PASSWORD)

    assert stored != PASSWORD and stored.startswith("$argon2")
    assert verify_password(PASSWORD, stored) is True
    assert verify_password("other-password", stored) is False
    assert verify_password(PASSWORD, None) is False


def test_sliding_window_limiter_expires_old_hits():
    now = [0.0]
    limiter = SlidingWindowLimiter(limit=2, window_seconds=10, clock=lambda: now[0])

    limiter.record("k")
    limiter.record("k")
    assert limiter.blocked("k") is True
    now[0] = 10.0
    assert limiter.blocked("k") is False
    limiter.record("k")
    limiter.reset("k")
    assert limiter.blocked("k") is False
