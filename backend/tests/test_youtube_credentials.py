"""Tests for YouTube credential storage and the access-token provider (no keyring, no network)."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from tests.fakes.drive_fake import InMemoryCredentialStore
from tests.fakes.fake_youtube import FakeYouTube
from trymypost_ai.infrastructure.credentials import CredentialReference, CredentialStoreError
from trymypost_ai.integrations import youtube_credentials
from trymypost_ai.integrations.google_oauth import AuthorizedAccount
from trymypost_ai.integrations.youtube import (
    YoutubeAuthError,
    YoutubeClient,
    YoutubeTransientError,
)
from trymypost_ai.integrations.youtube_credentials import (
    YOUTUBE_OAUTH_SCOPES,
    YOUTUBE_SCOPE,
    YoutubeCredentials,
    YoutubeCredentialsUnavailableError,
    create_youtube_oauth_manager,
    delete_youtube_credentials,
    load_youtube_credentials,
    make_youtube_token_provider,
    replace_youtube_credentials,
    store_youtube_credentials,
)


CREDENTIALS = YoutubeCredentials("client-id.apps.googleusercontent.com", "client-secret-value", "1//refresh-token-value")
METADATA = {"snippet": {"title": "t"}, "status": {"privacyStatus": "private"}}


class TokenEndpoint:
    """Stand-in for https://oauth2.googleapis.com/token (refresh grant)."""

    def __init__(self, *tokens: str, expires_in: int = 3600) -> None:
        self.tokens = list(tokens) or ["access-1", "access-2", "access-3", "access-4"]
        self.expires_in = expires_in
        self.calls: list[dict[str, str]] = []
        self.status = 200
        self.body: dict | None = None
        self.error: Exception | None = None
        self.fail_first = 0  # answer 503 to the first N calls

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://oauth2.googleapis.com/token"
        self.calls.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
        if self.error is not None:
            raise self.error
        if len(self.calls) <= self.fail_first:
            return httpx.Response(503, json={})
        if self.body is not None or self.status != 200:
            return httpx.Response(self.status, json=self.body or {})
        token = self.tokens[min(len(self.calls), len(self.tokens)) - 1]
        return httpx.Response(200, json={"access_token": token, "expires_in": self.expires_in, "token_type": "Bearer"})


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def provider_for(store: InMemoryCredentialStore, endpoint: TokenEndpoint, clock: Clock | None = None):
    reference = await store_youtube_credentials(CREDENTIALS, store=store)
    return make_youtube_token_provider(reference, store=store, transport=endpoint.transport(), clock=clock or Clock()), reference


# --------------------------------------------------------------------------- scope


def test_the_only_scope_is_the_upload_permission():
    assert YOUTUBE_SCOPE == "https://www.googleapis.com/auth/youtube.upload"
    assert YOUTUBE_OAUTH_SCOPES == (YOUTUBE_SCOPE,)


# --------------------------------------------------------------------------- vault


async def test_credentials_are_stored_as_one_json_blob_under_a_new_reference():
    store = InMemoryCredentialStore()

    reference = await store_youtube_credentials(CREDENTIALS, store=store)

    assert isinstance(reference, CredentialReference)
    assert list(store.values) == [str(reference)]
    assert json.loads(store.values[str(reference)]) == {
        "client_id": CREDENTIALS.client_id,
        "client_secret": CREDENTIALS.client_secret,
        "refresh_token": CREDENTIALS.refresh_token,
    }
    assert await load_youtube_credentials(reference, store=store) == CREDENTIALS
    assert (await store_youtube_credentials(CREDENTIALS, store=store)) != reference


async def test_secrets_never_appear_in_repr_or_errors():
    text = repr(CREDENTIALS)
    assert CREDENTIALS.client_id in text
    assert CREDENTIALS.client_secret not in text and CREDENTIALS.refresh_token not in text

    store = InMemoryCredentialStore()
    reference = CredentialReference.new()
    store.values[str(reference)] = '{"client_id":"a","client_secret":"super-secret","refresh_token":""}'
    with pytest.raises(YoutubeCredentialsUnavailableError) as caught:
        await load_youtube_credentials(reference, store=store)
    assert "super-secret" not in str(caught.value) and "super-secret" not in repr(caught.value)


@pytest.mark.parametrize(
    "fields",
    [("", "s", "r"), ("c", " ", "r"), ("c", "s", ""), ("c\nx", "s", "r"), ("c", "s\r", "r")],
)
def test_incomplete_or_multiline_credentials_are_rejected(fields):
    with pytest.raises(ValueError):
        YoutubeCredentials(*fields)


async def test_missing_credentials_raise_an_auth_error_telling_to_reconnect():
    store = InMemoryCredentialStore()
    with pytest.raises(YoutubeCredentialsUnavailableError) as caught:
        await load_youtube_credentials(CredentialReference.new(), store=store)
    assert isinstance(caught.value, YoutubeAuthError) and caught.value.reason == "credentials_missing"


@pytest.mark.parametrize(
    "blob",
    [
        "not json",
        "[]",
        "null",
        '{"client_id": "a"}',
        '{"client_id": "a", "client_secret": "", "refresh_token": "x"}',
        '{"client_id": 1, "client_secret": "b", "refresh_token": "x"}',
    ],
)
async def test_corrupt_blobs_are_reported_as_unavailable(blob):
    store = InMemoryCredentialStore()
    reference = CredentialReference.new()
    store.values[str(reference)] = blob
    with pytest.raises(YoutubeCredentialsUnavailableError) as caught:
        await load_youtube_credentials(reference, store=store)
    assert caught.value.reason == "credentials_invalid"


async def test_replace_and_delete():
    store = InMemoryCredentialStore()
    reference = await store_youtube_credentials(CREDENTIALS, store=store)
    updated = YoutubeCredentials(CREDENTIALS.client_id, CREDENTIALS.client_secret, "1//rotated")

    await replace_youtube_credentials(reference, updated, store=store)
    assert (await load_youtube_credentials(reference, store=store)).refresh_token == "1//rotated"
    assert len(store.values) == 1

    await delete_youtube_credentials(reference, store=store)
    await delete_youtube_credentials(reference, store=store)  # idempotent
    assert store.values == {}


async def test_vault_failures_are_not_disguised_as_auth_errors():
    class BrokenStore(InMemoryCredentialStore):
        def get(self, reference):
            raise CredentialStoreError("Could not read the credential from Windows Credential Manager")

        def set(self, reference, secret):
            raise CredentialStoreError("Could not store the credential in Windows Credential Manager")

    with pytest.raises(CredentialStoreError):
        await store_youtube_credentials(CREDENTIALS, store=BrokenStore())
    with pytest.raises(CredentialStoreError):
        await load_youtube_credentials(CredentialReference.new(), store=BrokenStore())


async def test_default_store_is_resolved_lazily(monkeypatch):
    store = InMemoryCredentialStore()
    monkeypatch.setattr(youtube_credentials, "get_credential_store", lambda: store)

    reference = await store_youtube_credentials(CREDENTIALS)

    assert (await load_youtube_credentials(reference)) == CREDENTIALS
    assert len(store.values) == 1


def test_the_module_shares_no_state_with_the_drive_credentials():
    from trymypost_ai.integrations import drive_credentials

    assert YoutubeCredentials is not drive_credentials.DriveCredentials
    assert not issubclass(YoutubeCredentialsUnavailableError, drive_credentials.DriveCredentialsUnavailableError)


# --------------------------------------------------------------------------- token provider


async def test_first_call_refreshes_with_the_stored_credentials_then_serves_from_cache():
    store, endpoint, clock = InMemoryCredentialStore(), TokenEndpoint(), Clock()
    provider, _ = await provider_for(store, endpoint, clock)

    assert await provider() == "access-1"
    assert await provider() == "access-1"

    assert len(endpoint.calls) == 1
    assert endpoint.calls[0] == {
        "client_id": CREDENTIALS.client_id,
        "client_secret": CREDENTIALS.client_secret,
        "refresh_token": CREDENTIALS.refresh_token,
        "grant_type": "refresh_token",
    }


async def test_token_is_cached_until_sixty_seconds_before_expiry():
    store, endpoint, clock = InMemoryCredentialStore(), TokenEndpoint(expires_in=3600), Clock()
    provider, _ = await provider_for(store, endpoint, clock)

    assert await provider() == "access-1"
    clock.now += 3539.9
    assert await provider() == "access-1"
    assert len(endpoint.calls) == 1

    clock.now += 0.1  # exactly 60 s before expiry
    assert await provider() == "access-2"
    assert len(endpoint.calls) == 2


async def test_credentials_are_read_from_the_vault_only_once():
    reads = []

    class CountingStore(InMemoryCredentialStore):
        def get(self, reference):
            reads.append(reference)
            return super().get(reference)

    store, endpoint, clock = CountingStore(), TokenEndpoint(), Clock()
    provider, _ = await provider_for(store, endpoint, clock)

    await provider()
    clock.now += 4000
    await provider()

    assert len(endpoint.calls) == 2 and len(reads) == 1


async def test_a_token_shorter_lived_than_the_margin_is_never_cached():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint(expires_in=30)
    provider, _ = await provider_for(store, endpoint)

    assert await provider() == "access-1"
    assert await provider() == "access-2"


async def test_concurrent_callers_share_a_single_refresh():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider, _ = await provider_for(store, endpoint)

    tokens = await asyncio.gather(*(provider() for _ in range(12)))

    assert set(tokens) == {"access-1"} and len(endpoint.calls) == 1


async def test_invalidate_forces_the_next_call_to_refresh():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider, _ = await provider_for(store, endpoint)

    assert await provider() == "access-1"
    provider.invalidate()
    assert await provider() == "access-2"


async def test_invalid_grant_raises_youtube_auth_error_and_is_not_remembered():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider, _ = await provider_for(store, endpoint)
    endpoint.status, endpoint.body = 400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}

    with pytest.raises(YoutubeAuthError) as caught:
        await provider()

    assert caught.value.reason == "invalid_grant" and caught.value.status is None
    assert CREDENTIALS.refresh_token not in str(caught.value) and "expired or revoked" not in str(caught.value)
    assert not isinstance(caught.value, YoutubeCredentialsUnavailableError)

    # Another call asks Google again (e.g. the person re-consented with the same client).
    endpoint.status, endpoint.body = 200, None
    assert await provider() == "access-2"


async def test_a_rejected_oauth_client_is_an_auth_error():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider, _ = await provider_for(store, endpoint)
    endpoint.status, endpoint.body = 401, {"error": "invalid_client"}

    with pytest.raises(YoutubeAuthError) as caught:
        await provider()

    assert caught.value.reason == "oauth_provider_rejected"


@pytest.mark.parametrize(
    "configure,reason",
    [
        (lambda e: setattr(e, "status", 503), "oauth_provider_unavailable"),
        (lambda e: setattr(e, "status", 429), "oauth_provider_unavailable"),
        (lambda e: setattr(e, "error", httpx.ReadTimeout("slow")), "oauth_provider_timeout"),
        (lambda e: setattr(e, "error", httpx.ConnectError("down")), "oauth_connection_failed"),
    ],
)
async def test_google_outages_are_transient_not_auth_errors(configure, reason):
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider, _ = await provider_for(store, endpoint)
    configure(endpoint)

    with pytest.raises(YoutubeTransientError) as caught:
        await provider()

    assert caught.value.reason == reason and not isinstance(caught.value, YoutubeAuthError)


async def test_missing_credentials_fail_before_any_token_request():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider = make_youtube_token_provider(CredentialReference.new(), store=store, transport=endpoint.transport())

    with pytest.raises(YoutubeCredentialsUnavailableError):
        await provider()

    assert endpoint.calls == []


async def test_vault_errors_propagate_unchanged():
    class BrokenStore(InMemoryCredentialStore):
        def get(self, reference):
            raise CredentialStoreError("Could not read the credential from Windows Credential Manager")

    provider = make_youtube_token_provider(CredentialReference.new(), store=BrokenStore(), transport=TokenEndpoint().transport())
    with pytest.raises(CredentialStoreError):
        await provider()


async def test_provider_reuses_an_injected_http_client():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    reference = await store_youtube_credentials(CREDENTIALS, store=store)
    async with httpx.AsyncClient(transport=endpoint.transport()) as http:
        provider = make_youtube_token_provider(reference, store=store, http=http)
        assert await provider() == "access-1"
        assert not http.is_closed


# --------------------------------------------------------------------------- with YoutubeClient


async def test_youtube_client_refreshes_through_the_provider_after_a_401():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint("stale", "fresh")
    provider, _ = await provider_for(store, endpoint)
    fake = FakeYouTube()
    fake.accepted_token = "fresh"
    client = YoutubeClient(provider, http=fake.http_client())

    await client.start_upload(METADATA, size=10)
    assert [r.authorization for r in fake.requests] == ["Bearer stale", "Bearer fresh"]
    assert len(endpoint.calls) == 2

    fake.requests.clear()
    await client.start_upload(METADATA, size=10)  # the fresh token is cached: no further refresh
    assert len(endpoint.calls) == 2 and len(fake.requests) == 1


async def test_youtube_client_surfaces_invalid_grant_without_calling_youtube():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider, _ = await provider_for(store, endpoint)
    endpoint.status, endpoint.body = 400, {"error": "invalid_grant"}
    fake = FakeYouTube()
    client = YoutubeClient(provider, http=fake.http_client())

    with pytest.raises(YoutubeAuthError) as caught:
        await client.start_upload(METADATA, size=10)

    assert caught.value.reason == "invalid_grant"
    assert fake.requests == [] and len(endpoint.calls) == 1  # not retried by the client


async def test_youtube_client_retries_a_transient_token_endpoint_failure_when_starting():
    store, endpoint = InMemoryCredentialStore(), TokenEndpoint()
    provider, _ = await provider_for(store, endpoint)
    endpoint.fail_first = 2
    sleeps: list[float] = []

    async def sleep(delay: float) -> None:
        sleeps.append(delay)

    client = YoutubeClient(provider, http=FakeYouTube().http_client(), sleep=sleep, jitter=lambda: 0.0)

    assert await client.start_upload(METADATA, size=10)
    assert sleeps == [0.5, 1.0] and len(endpoint.calls) == 3


# --------------------------------------------------------------------------- OAuth wiring


REDIRECT = "https://api.example.test/api/v1/integrations/youtube/oauth/callback"


def _google_transport(*, scope: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={
                "access_token": "a", "refresh_token": "1//new-refresh", "expires_in": 3599, "scope": scope,
            })
        return httpx.Response(200, json={"email": "boss@example.com", "email_verified": True})

    return httpx.MockTransport(handler)


async def test_youtube_oauth_manager_requests_the_upload_scope_and_hands_credentials_to_the_store():
    store = InMemoryCredentialStore()
    references: list[CredentialReference] = []

    async def on_authorized(user_id: str, account: AuthorizedAccount) -> None:
        references.append(
            await store_youtube_credentials(YoutubeCredentials.from_authorized_account(account), store=store)
        )

    manager = create_youtube_oauth_manager(
        on_authorized,
        transport=_google_transport(scope=f"openid https://www.googleapis.com/auth/userinfo.email {YOUTUBE_SCOPE}"),
    )
    try:
        transaction_id, url = await manager.start("user-1", "cid", "csecret", REDIRECT)
        query = parse_qs(urlparse(url).query)
        assert url.startswith("https://accounts.google.com/o/oauth2/")
        # only the upload permission (plus the identity scopes): never Drive, never full YouTube
        assert set(query["scope"][0].split()) == {"openid", "email", YOUTUBE_SCOPE}
        assert query["access_type"] == ["offline"] and query["prompt"] == ["consent"]
        assert query["code_challenge_method"] == ["S256"]
        assert query["redirect_uri"] == [REDIRECT]

        await manager.complete(query["state"][0], "abc", None)

        assert manager.status("user-1", transaction_id) == {"status": "connected", "email": "boss@example.com", "error": None}
        assert await load_youtube_credentials(references[0], store=store) == YoutubeCredentials(
            "cid", "csecret", "1//new-refresh"
        )
    finally:
        await manager.close()


async def test_youtube_oauth_fails_and_stores_nothing_when_the_person_unticks_the_upload_permission():
    store = InMemoryCredentialStore()
    called: list[AuthorizedAccount] = []

    async def on_authorized(user_id: str, account: AuthorizedAccount) -> None:
        called.append(account)
        await store_youtube_credentials(YoutubeCredentials.from_authorized_account(account), store=store)

    manager = create_youtube_oauth_manager(
        on_authorized, transport=_google_transport(scope="openid https://www.googleapis.com/auth/userinfo.email")
    )
    try:
        transaction_id, url = await manager.start("user-1", "cid", "csecret", REDIRECT)
        query = parse_qs(urlparse(url).query)
        await manager.complete(query["state"][0], "abc", None)

        assert manager.status("user-1", transaction_id) == {"status": "failed", "email": None, "error": "oauth_scope_missing"}
        assert store.values == {} and called == []
    finally:
        await manager.close()


async def test_a_grant_for_another_scope_does_not_count():
    """A grant that only covers Drive (the same client, ticked on another consent) is not enough."""
    store = InMemoryCredentialStore()

    async def on_authorized(user_id: str, account: AuthorizedAccount) -> None:
        await store_youtube_credentials(YoutubeCredentials.from_authorized_account(account), store=store)

    manager = create_youtube_oauth_manager(
        on_authorized,
        transport=_google_transport(scope="openid https://www.googleapis.com/auth/userinfo.email https://www.googleapis.com/auth/drive"),
    )
    try:
        transaction_id, url = await manager.start("user-1", "cid", "csecret", REDIRECT)
        query = parse_qs(urlparse(url).query)
        await manager.complete(query["state"][0], "abc", None)

        assert manager.status("user-1", transaction_id)["error"] == "oauth_scope_missing"
        assert store.values == {}
    finally:
        await manager.close()
