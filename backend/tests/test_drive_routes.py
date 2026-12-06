"""HTTP tests for the Drive connection, sync, retry and thumbnail routes.

The app is exercised in-process through ``httpx.ASGITransport`` on the test's own event loop
(so background tasks behave as in the server). The requests run as the harness' account (the login
dependency is replaced by one that signs that account in; the real one is covered by
``test_drive_tenancy``). Drive is FakeDrive behind a MockTransport, Google's OAuth endpoints are a
scripted stub, credentials live in the in-memory store.
"""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from tests.fakes.drive_harness import (  # noqa: F401
    ACCESS_TOKEN,
    CLIENT_ID,
    CLIENT_SECRET,
    REFRESH_TOKEN,
    SECRETS,
    Harness,
    dated_folder_of,
    harness,
    ready,
    schema_template,
)
from trymypost_ai.application.organizer import drive_state, service
from trymypost_ai.application.organizer.drive_engine import get_drive_engine, get_drive_oauth_manager
from trymypost_ai.infrastructure.db.models.organizer import ContentPost, DriveConnection
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.db.tenancy import set_current_user_id, use_user
from trymypost_ai.integrations.drive import DRIVE_SCOPE
from trymypost_ai.integrations.drive_credentials import create_drive_oauth_manager

DRIVE = "/api/v1/integrations/drive"
ORG = "/api/v1/organizer"
Z_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")


class Api:
    """The ASGI client plus a record of every response body (to prove no secret leaks)."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.bodies: list[str] = []

    async def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        response = await self.client.request(method, url, **kwargs)
        self.bodies.append(response.text + " " + " ".join(f"{k}:{v}" for k, v in response.headers.items()))
        return response

    async def get(self, url: str, **kwargs):
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs):
        return await self.request("POST", url, **kwargs)

    async def put(self, url: str, **kwargs):
        return await self.request("PUT", url, **kwargs)

    async def patch(self, url: str, **kwargs):
        return await self.request("PATCH", url, **kwargs)

    async def delete(self, url: str, **kwargs):
        return await self.request("DELETE", url, **kwargs)

    def assert_no_secrets(self) -> None:
        for body in self.bodies:
            for secret in SECRETS:
                assert secret not in body
            assert "lh3.googleusercontent.com" not in body and "/thumb/" not in body


@pytest.fixture
async def api(harness):
    from trymypost_ai.transport.http.app import app
    from trymypost_ai.transport.http.auth_dependencies import require_user

    async def on_authorized(user_id, account) -> None:
        with use_user(user_id):  # the callback has no session: it runs as the account that started the flow
            await harness.engine.handle_authorized(account)

    manager = create_drive_oauth_manager(on_authorized, transport=harness.stub.transport())

    async def override_get_db():
        async with harness.session_factory() as session:
            yield session

    async def signed_in() -> None:
        set_current_user_id(harness.owner_id)

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_user] = signed_in
    app.dependency_overrides[get_drive_engine] = lambda: harness.engine
    app.dependency_overrides[get_drive_oauth_manager] = lambda: manager
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        try:
            yield Api(client)
        finally:
            await manager.close()
            app.dependency_overrides.clear()


async def callback(api: Api, query: str) -> httpx.Response:
    """What the browser does after Google's consent screen: GET the public callback."""
    return await api.get(f"{DRIVE}/oauth/callback?{query}")


async def start_oauth(api: Api) -> tuple[str, dict[str, list[str]]]:
    response = await api.post(
        f"{DRIVE}/oauth/start", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"transaction_id", "authorization_url"}
    return body["transaction_id"], parse_qs(urlparse(body["authorization_url"]).query)


async def imported(h: Harness, name: str = "a.mp4", folder: str | None = None, **video):
    created = h.fake.add_video(name, folder or h.tree.short_new, **video)
    await h.sync()
    return created, await h.post_for(created.id)


# --------------------------------------------------------------------------- connection


async def test_connection_status_when_nothing_is_connected(api):
    response = await api.get(DRIVE)

    assert response.status_code == 200
    assert response.json() == {"connected": False, "email": None, "needs_reconnect": False}


async def test_oauth_flow_stores_secrets_in_the_store_and_only_a_reference_in_the_database(api, harness):
    h = harness
    transaction_id, query = await start_oauth(api)
    assert query["scope"][0].split() >= ["openid", "email", DRIVE_SCOPE]
    assert query["code_challenge_method"] == ["S256"] and query["access_type"] == ["offline"]
    assert CLIENT_SECRET not in json.dumps(query)

    pending = await api.get(f"{DRIVE}/oauth/{transaction_id}")
    assert pending.json() == {"status": "pending", "email": None, "error": None}

    response = await callback(api, f"code=auth-code&state={query['state'][0]}")
    assert response.status_code == 200 and "Autorização concluída" in response.text

    done = await api.get(f"{DRIVE}/oauth/{transaction_id}")
    assert done.json() == {"status": "connected", "email": "owner@example.com", "error": None}
    assert (await api.get(DRIVE)).json() == {
        "connected": True, "email": "owner@example.com", "needs_reconnect": False
    }

    connection = await h.connection()
    assert connection.account_email == "owner@example.com"
    assert connection.scopes and DRIVE_SCOPE in connection.scopes
    assert connection.needs_reconnect is False and connection.connected_at is not None
    # the database keeps an opaque reference; the secrets live in the credential store
    assert re.fullmatch(r"[0-9a-f-]{36}", connection.credential_ref)
    assert list(h.store.values) == [connection.credential_ref]
    stored = json.loads(h.store.values[connection.credential_ref])
    assert stored == {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "refresh_token": REFRESH_TOKEN}
    for column in (connection.account_email, connection.credential_ref, str(connection.scopes)):
        assert CLIENT_SECRET not in column and REFRESH_TOKEN not in column
    api.assert_no_secrets()


async def test_reconnecting_clears_the_flag_resets_the_cursor_and_replaces_the_credentials(api, harness):
    h = harness
    await h.connect()
    await h.configure()
    await imported(h)
    old_reference = (await h.connection()).credential_ref
    await h.engine.flag_needs_reconnect()
    assert (await api.get(DRIVE)).json()["needs_reconnect"] is True
    assert (await h.sync_state()).changes_page_token is not None
    kept = await h.posts()

    transaction_id, query = await start_oauth(api)
    response = await callback(api, f"code=auth-code&state={query['state'][0]}")
    assert response.status_code == 200 and "Autorização concluída" in response.text

    assert (await api.get(f"{DRIVE}/oauth/{transaction_id}")).json()["status"] == "connected"
    connection = await h.connection()
    assert connection.needs_reconnect is False
    assert connection.credential_ref != old_reference
    assert list(h.store.values) == [connection.credential_ref]  # the old stored credentials is gone
    state = await h.sync_state()
    assert state.changes_page_token is None and state.last_error is None  # next run is a full import
    assert await h.posts() == kept
    status = (await api.get(f"{ORG}/sync/status")).json()
    assert status["state"] == "idle"

    again = await h.sync()  # the next loop pass re-imports idempotently
    assert again.report.mode == "full" and again.report.created == 0


async def test_oauth_start_validates_and_rejects_a_second_pending_flow(api):
    short = await api.post(f"{DRIVE}/oauth/start", json={"client_id": "x", "client_secret": "y"})
    assert short.status_code == 422

    await start_oauth(api)
    second = await api.post(
        f"{DRIVE}/oauth/start", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    )
    assert second.status_code == 409 and second.json() == {"detail": "oauth_already_pending"}


async def test_oauth_can_be_cancelled_and_unknown_transactions_expire(api):
    transaction_id, _ = await start_oauth(api)

    cancelled = await api.post(f"{DRIVE}/oauth/{transaction_id}/cancel")

    assert cancelled.status_code == 200 and cancelled.json() == {"status": "cancelled"}
    status = (await api.get(f"{DRIVE}/oauth/{transaction_id}")).json()
    assert status == {"status": "failed", "email": None, "error": "oauth_cancelled"}
    unknown = (await api.get(f"{DRIVE}/oauth/does-not-exist")).json()
    assert unknown["status"] == "expired" and unknown["email"] is None


async def test_a_bad_state_never_connects(api, harness):
    transaction_id, query = await start_oauth(api)

    forged = await callback(api, "code=auth-code&state=forged")
    missing = await callback(api, "code=auth-code")

    assert forged.status_code == 400 and missing.status_code == 400
    assert "Link inválido" in forged.text
    # a stranger cannot fail (or finish) somebody else's attempt: it keeps waiting for the real callback
    assert (await api.get(f"{DRIVE}/oauth/{transaction_id}")).json()["status"] == "pending"
    assert (await api.get(DRIVE)).json()["connected"] is False
    assert harness.store.values == {}
    assert harness.stub.requests == []  # Google was never asked to redeem anything


# --------------------------------------------------------------------------- disconnect


async def test_disconnect_forgets_the_login_but_keeps_posts_copy_and_settings(api, harness):
    h = harness
    await h.connect()
    await h.configure()
    video, post = await imported(h)
    async with h.session_factory() as session:
        await service.upsert_channel(session, post["id"], "tiktok", {"description": "minha legenda"})
    queued = await h.set_status(post["id"], "posted")  # a move that never ran
    assert queued["sync_state"] == "moving"
    kept = await h.posts()
    reference = (await h.connection()).credential_ref
    assert reference in h.store.values
    h.fake.clear_requests()

    response = await api.delete(DRIVE)

    assert response.status_code == 204 and response.content == b""
    assert await h.connection() is None
    assert h.store.values == {}
    revoke = h.stub.requests_to("/revoke")
    assert len(revoke) == 1 and parse_qs(revoke[0].content.decode())["token"] == [REFRESH_TOKEN]
    # nothing local was deleted
    after = await h.posts()
    assert {p["id"] for p in after} == {p["id"] for p in kept}
    survivor = await h.post(post["id"])
    assert survivor["drive_file_id"] == video.id and survivor["status"] == "posted"
    assert next(c for c in survivor["channels"] if c["platform"] == "tiktok")["description"] == "minha legenda"
    assert survivor["sync_state"] == "ok"  # the move that never ran was cancelled
    assert [j.state for j in await h.jobs(post["id"])] == ["cancelled"]
    async with h.session_factory() as session:
        assert (await service.get_settings(session))["folders"]["short_unposted"]["id"] == h.tree.short_new
    assert (await h.sync_state()).changes_page_token is None
    # syncing stops: no Drive calls, and the status says so
    assert (await h.sync()).status == "disconnected" and h.fake.requests == []
    assert (await api.get(f"{ORG}/sync/status")).json()["state"] == "disconnected"
    assert (await api.post(f"{ORG}/sync")).json() == {"detail": "drive_not_connected"}
    api.assert_no_secrets()


async def test_disconnect_is_idempotent_and_survives_google_being_unreachable(api, harness):
    h = harness
    await h.connect()
    h.stub.revoke_status = 500

    first = await api.delete(DRIVE)
    second = await api.delete(DRIVE)

    assert first.status_code == 204 and second.status_code == 204
    assert await h.connection() is None and h.store.values == {}


async def test_disconnect_works_when_the_stored_credentials_are_already_gone(api, harness):
    h = harness
    await h.connect()
    h.store.values.clear()

    assert (await api.delete(DRIVE)).status_code == 204
    assert await h.connection() is None
    assert h.stub.requests_to("/revoke") == []  # no token to revoke


# --------------------------------------------------------------------------- folders


async def test_folders_need_a_connection(api):
    response = await api.get(f"{DRIVE}/folders")

    assert response.status_code == 409 and response.json() == {"detail": "drive_not_connected"}


async def test_folder_browser_lists_only_folders_sorted_by_name(api, harness):
    h = harness
    await h.connect()
    h.fake.add_folder("Zeta")
    h.fake.add_folder("alfa")
    h.fake.add_video("solto.mp4", "root")
    h.fake.add_file("nota.txt", "root")
    trashed = h.fake.add_folder("Lixeira")
    h.fake.trash(trashed.id)

    root = await api.get(f"{DRIVE}/folders")

    assert root.status_code == 200
    body = root.json()
    assert body["parent"] is None and body["next_page_token"] is None
    assert [item["name"] for item in body["items"]] == ["alfa", "Vídeos curtos", "Vídeos longos", "Zeta"]
    assert all(set(item) == {"id", "name", "can_move"} and item["can_move"] is True for item in body["items"])

    inside = await api.get(f"{DRIVE}/folders", params={"parent": h.tree.short_root})
    assert inside.json()["parent"] == {"id": h.tree.short_root, "name": "Vídeos curtos", "can_move": True}
    assert [item["name"] for item in inside.json()["items"]] == ["Não postados", "Postados"]
    api.assert_no_secrets()


async def test_folder_browser_paginates(api, harness):
    h = harness
    await h.connect()
    for name in ("a", "b", "c"):
        h.fake.add_folder(name, h.tree.short_root)
    h.fake.page_size_limit = 2

    names: list[str] = []
    pages = 0
    token = None
    while True:
        params = {"parent": h.tree.short_root, **({"page_token": token} if token else {})}
        page = (await api.get(f"{DRIVE}/folders", params=params)).json()
        names.extend(item["name"] for item in page["items"])
        pages += 1
        token = page["next_page_token"]
        if token is None:
            break

    assert pages == 3 and len(names) == 5
    assert sorted(names) == sorted(["a", "b", "c", "Não postados", "Postados"])


@pytest.mark.parametrize("parent", ["a/b", "x y", "..", "a" * 201, "id'; drop"])
async def test_folder_browser_rejects_odd_parent_ids(api, harness, parent):
    await harness.connect()
    response = await api.get(f"{DRIVE}/folders", params={"parent": parent})
    assert response.status_code == 422
    assert harness.fake.requests == []  # never reaches Drive


async def test_folder_browser_404s_for_unknown_or_non_folder_parents(api, harness):
    h = harness
    await h.connect()
    video = h.fake.add_video("v.mp4", "root")

    missing = await api.get(f"{DRIVE}/folders", params={"parent": "nope"})
    not_a_folder = await api.get(f"{DRIVE}/folders", params={"parent": video.id})

    assert missing.status_code == 404 and missing.json() == {"detail": "folder_not_found"}
    assert not_a_folder.status_code == 404


async def test_folder_browser_reports_a_dead_login_and_keeps_data(api, harness):
    h = harness
    await h.connect()
    h.fake.fail_auth(None)

    response = await api.get(f"{DRIVE}/folders")

    assert response.status_code == 409 and response.json() == {"detail": "needs_reconnect"}
    assert (await h.connection()).needs_reconnect is True
    again = await api.get(f"{DRIVE}/folders")
    assert again.json() == {"detail": "needs_reconnect"}


async def test_folder_browser_maps_drive_outages_to_503(api, harness):
    h = harness
    await h.connect()
    h.fake.fail_server(None)

    response = await api.get(f"{DRIVE}/folders")

    assert response.status_code == 503 and response.json() == {"detail": "drive_unavailable"}


async def test_folder_items_tell_whether_files_can_be_moved_in_and_out(api, harness):
    h = harness
    await h.connect()
    h.fake.add_folder("Somente leitura", h.tree.short_root, can_edit=False)
    h.fake.add_folder("So adiciona", h.tree.short_root, can_remove_children=False)

    page = (await api.get(f"{DRIVE}/folders", params={"parent": h.tree.short_root})).json()

    assert {item["name"]: item["can_move"] for item in page["items"]} == {
        "Não postados": True, "Postados": True, "Somente leitura": False, "So adiciona": False,
    }


async def test_can_move_is_null_when_google_does_not_report_permissions(api, harness):
    h = harness
    await h.connect()
    h.fake.omit_capabilities = True

    root = (await api.get(f"{DRIVE}/folders")).json()
    inside = (await api.get(f"{DRIVE}/folders", params={"parent": h.tree.short_root})).json()

    assert [item["can_move"] for item in root["items"]] == [None, None]
    assert inside["parent"]["can_move"] is None and all(item["can_move"] is None for item in inside["items"])


async def test_the_parent_of_a_listing_carries_its_own_permission(api, harness):
    h = harness
    await h.connect()
    shared = h.fake.build_shared_organizer_tree(can_edit=False)

    page = (await api.get(f"{DRIVE}/folders", params={"parent": shared.short_root})).json()

    assert page["parent"] == {"id": shared.short_root, "name": "Vídeos curtos", "can_move": False}
    assert [(item["name"], item["can_move"]) for item in page["items"]] == [
        ("Não postados", False), ("Postados", False)
    ]


@pytest.mark.parametrize(
    "failure",
    [
        {"status": 503, "reason": "backendError"},
        {"status": 429, "reason": "rateLimitExceeded"},
        {"status": 403, "reason": "forbidden"},
        {"status": 500, "reason": None},
    ],
)
async def test_a_failed_parent_lookup_does_not_fail_the_listing(api, harness, failure):
    h = harness
    await h.connect()
    parent = h.tree.short_root
    h.fake.fail_next(failure["status"], times=None, reason=failure["reason"], path_contains=f"/files/{parent}")

    response = await api.get(f"{DRIVE}/folders", params={"parent": parent})

    assert response.status_code == 200
    page = response.json()
    assert [item["name"] for item in page["items"]] == ["Não postados", "Postados"]
    assert page["parent"] == {"id": parent, "name": "", "can_move": None}  # name and permission unknown
    assert (await h.connection()).needs_reconnect is False


async def test_a_dead_login_during_the_parent_lookup_still_asks_to_reconnect(api, harness):
    h = harness
    await h.connect()
    parent = h.tree.short_root
    h.fake.fail_next(401, times=None, reason="authError", path_contains=f"/files/{parent}")

    response = await api.get(f"{DRIVE}/folders", params={"parent": parent})

    assert response.status_code == 409 and response.json() == {"detail": "needs_reconnect"}
    assert (await h.connection()).needs_reconnect is True


async def test_a_trashed_parent_is_not_found(api, harness):
    h = harness
    await h.connect()
    folder = h.fake.add_folder("Antiga")
    h.fake.trash(folder.id)

    response = await api.get(f"{DRIVE}/folders", params={"parent": folder.id})

    assert response.status_code == 404 and response.json() == {"detail": "folder_not_found"}


# --------------------------------------------------------------------------- shared with me


SHARED = f"{DRIVE}/folders/shared"
RESOLVE = f"{DRIVE}/folders/resolve"
REAL_ID = "14a9u-Orf-yVEWws_k00VLqDPogh4EA9z"


async def test_shared_folders_need_a_connection(api, harness):
    response = await api.get(SHARED)

    assert response.status_code == 409 and response.json() == {"detail": "drive_not_connected"}
    assert harness.fake.requests == []


async def test_shared_folders_list_what_others_shared_sorted_with_a_null_parent(api, harness):
    h = harness
    await h.connect()
    zeta = h.fake.add_shared_folder("Zeta", id="zeta-shared-folder-id")
    reader = h.fake.add_shared_folder("alfa (leitura)", can_edit=False, id="alfa-shared-folder-id")
    h.fake.add_folder("Minha pasta")  # My Drive: not in this list
    h.fake.add_private_folder("Sem acesso")  # never shared
    trashed = h.fake.add_shared_folder("Lixeira")
    h.fake.trash(trashed.id)

    response = await api.get(SHARED)

    assert response.status_code == 200
    assert response.json() == {
        "parent": None,
        "items": [
            {"id": reader.id, "name": "alfa (leitura)", "can_move": False},
            {"id": zeta.id, "name": "Zeta", "can_move": True},
        ],
        "next_page_token": None,
    }
    [request] = h.fake.requests
    assert request.params["q"] == (
        "sharedWithMe = true and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    api.assert_no_secrets()


async def test_shared_folders_page_with_a_token(api, harness):
    h = harness
    await h.connect()
    for number in range(5):
        h.fake.add_shared_folder(f"pasta {number}")
    h.fake.page_size_limit = 2

    names: list[str] = []
    pages, token = 0, None
    while True:
        response = await api.get(SHARED, params={"page_token": token} if token else None)
        assert response.status_code == 200 and response.json()["parent"] is None
        names += [item["name"] for item in response.json()["items"]]
        pages += 1
        token = response.json()["next_page_token"]
        if token is None:
            break

    assert pages == 3 and names == [f"pasta {number}" for number in range(5)]


async def test_shared_folders_reject_a_page_token_that_is_too_long(api, harness):
    await harness.connect()

    response = await api.get(SHARED, params={"page_token": "x" * 513})

    assert response.status_code == 422 and harness.fake.requests == []


async def test_the_shared_list_is_not_mistaken_for_a_folder_id(api, harness):
    h = harness
    await h.connect()
    h.fake.add_shared_folder("Compartilhada")

    shared = await api.get(SHARED)
    as_parent = await api.get(f"{DRIVE}/folders", params={"parent": "shared"})

    assert [item["name"] for item in shared.json()["items"]] == ["Compartilhada"]
    assert as_parent.status_code == 404  # "shared" is just an unknown folder id there


async def test_shared_folders_report_a_dead_login_and_outages(api, harness):
    h = harness
    await h.connect()
    h.fake.fail_server(None)

    outage = await api.get(SHARED)
    assert outage.status_code == 503 and outage.json() == {"detail": "drive_unavailable"}

    h.fake.clear_failures()
    h.fake.fail_auth(None)
    dead = await api.get(SHARED)
    assert dead.status_code == 409 and dead.json() == {"detail": "needs_reconnect"}
    assert (await h.connection()).needs_reconnect is True
    assert (await api.get(SHARED)).json() == {"detail": "needs_reconnect"}


async def test_a_shared_folder_can_be_opened_down_to_its_organizer_folders(api, harness):
    h = harness
    await h.connect()
    shared = h.fake.build_shared_organizer_tree(name="Conteúdo da marca")

    [entry] = (await api.get(SHARED)).json()["items"]
    top = await api.get(f"{DRIVE}/folders", params={"parent": entry["id"]})
    short = await api.get(f"{DRIVE}/folders", params={"parent": shared.short_root})

    assert entry["name"] == "Conteúdo da marca" and entry["can_move"] is True
    assert top.json()["parent"] == {"id": entry["id"], "name": "Conteúdo da marca", "can_move": True}
    assert [item["name"] for item in top.json()["items"]] == ["Vídeos curtos", "Vídeos longos"]
    assert [item["id"] for item in short.json()["items"]] == [shared.short_new, shared.short_posted]
    root = (await api.get(f"{DRIVE}/folders")).json()
    assert entry["id"] not in {item["id"] for item in root["items"]}  # not under My Drive


# --------------------------------------------------------------------------- resolve a pasted link


async def test_resolve_needs_a_connection_and_checks_it_before_the_text(api, harness):
    valid = await api.post(RESOLVE, json={"reference": REAL_ID})
    invalid = await api.post(RESOLVE, json={"reference": "not a link"})

    for response in (valid, invalid):
        assert response.status_code == 409 and response.json() == {"detail": "drive_not_connected"}
    assert harness.fake.requests == []


@pytest.mark.parametrize(
    "reference",
    [
        f"https://drive.google.com/drive/folders/{REAL_ID}?hl=pt-br",
        f"  https://drive.google.com/drive/folders/{REAL_ID}?usp=sharing&resourcekey=0-SECRET \n",
        f"https://drive.google.com/drive/u/1/folders/{REAL_ID}",
        f"https://drive.google.com/open?id={REAL_ID}",
        REAL_ID,
    ],
)
async def test_resolve_opens_the_folder_a_link_or_id_points_to(api, harness, reference):
    h = harness
    await h.connect()
    h.fake.add_shared_folder("Conteúdo da marca", id=REAL_ID)

    response = await api.post(RESOLVE, json={"reference": reference})

    assert response.status_code == 200
    assert response.json() == {"id": REAL_ID, "name": "Conteúdo da marca", "can_move": True}
    # only the id was asked of Drive: one metadata read, nothing from the pasted text but the id
    [request] = h.fake.requests
    assert (request.method, request.path) == ("GET", f"/drive/v3/files/{REAL_ID}")
    assert set(request.params) == {"fields", "supportsAllDrives"}
    assert "resourcekey" not in str(request) and "SECRET" not in str(request)
    api.assert_no_secrets()


async def test_resolve_reports_read_only_unknown_and_my_drive_permissions(api, harness):
    h = harness
    await h.connect()
    reader = h.fake.add_shared_folder("Leitura", can_edit=False)
    mine = h.fake.add_folder("Minha")

    read_only = await api.post(RESOLVE, json={"reference": reader.id})
    own = await api.post(RESOLVE, json={"reference": f"https://drive.google.com/drive/folders/{mine.id}"})
    h.fake.omit_capabilities = True
    unknown = await api.post(RESOLVE, json={"reference": reader.id})

    assert read_only.json() == {"id": reader.id, "name": "Leitura", "can_move": False}
    assert own.json() == {"id": mine.id, "name": "Minha", "can_move": True}
    assert unknown.json() == {"id": reader.id, "name": "Leitura", "can_move": None}


@pytest.mark.parametrize(
    "reference",
    [
        "   ",
        "root",
        "texto qualquer",
        "http://drive.google.com/drive/folders/" + REAL_ID,
        f"https://evil.example/drive/folders/{REAL_ID}",
        f"https://drive.google.com@evil.example/drive/folders/{REAL_ID}",
        f"https://drive.google.com/file/d/{REAL_ID}/view",
        f"https://drive.google.com/drive/folders/{REAL_ID} https://drive.google.com/drive/folders/{REAL_ID}",
        f"javascript:alert('{REAL_ID}')",
        "file:///C:/Users/x/folders/" + REAL_ID,
    ],
)
async def test_resolve_rejects_text_without_a_drive_folder_reference_before_asking_drive(api, harness, reference):
    await harness.connect()

    response = await api.post(RESOLVE, json={"reference": reference})

    assert response.status_code == 422 and response.json() == {"detail": "invalid_folder_reference"}
    assert harness.fake.requests == []


@pytest.mark.parametrize("body", [{}, {"reference": ""}, {"reference": "a" * 2049}, {"reference": 5}, {"link": REAL_ID}])
async def test_resolve_validates_the_request_body(api, harness, body):
    await harness.connect()

    response = await api.post(RESOLVE, json=body)

    assert response.status_code == 422 and harness.fake.requests == []


async def test_resolve_does_not_tell_a_missing_folder_from_one_it_cannot_see(api, harness):
    h = harness
    await h.connect()
    private = h.fake.add_private_folder("De outra pessoa", id=REAL_ID)
    trashed = h.fake.add_shared_folder("Na lixeira")
    h.fake.trash(trashed.id)

    no_access = await api.post(RESOLVE, json={"reference": f"https://drive.google.com/drive/folders/{private.id}"})
    missing = await api.post(RESOLVE, json={"reference": "this-folder-does-not-exist-1234"})
    in_trash = await api.post(RESOLVE, json={"reference": trashed.id})

    for response in (no_access, missing, in_trash):
        assert response.status_code == 404 and response.json() == {"detail": "folder_not_found"}
    assert no_access.content == missing.content


async def test_resolve_refuses_a_file(api, harness):
    h = harness
    await h.connect()
    video = h.fake.add_video("clip.mp4", h.tree.short_new)

    response = await api.post(RESOLVE, json={"reference": f"https://drive.google.com/open?id={video.id}"})

    assert response.status_code == 422 and response.json() == {"detail": "not_a_folder"}


async def test_resolve_reports_a_dead_login_and_outages(api, harness):
    h = harness
    await h.connect()
    h.fake.add_shared_folder("Compartilhada", id=REAL_ID)
    h.fake.fail_server(None)

    outage = await api.post(RESOLVE, json={"reference": REAL_ID})
    assert outage.status_code == 503 and outage.json() == {"detail": "drive_unavailable"}

    h.fake.clear_failures()
    h.fake.fail_next(403, times=None, reason="insufficientPermissions")
    refused = await api.post(RESOLVE, json={"reference": REAL_ID})
    assert refused.status_code == 502 and refused.json() == {"detail": "drive_error"}

    h.fake.clear_failures()
    h.fake.fail_auth(None)
    dead = await api.post(RESOLVE, json={"reference": REAL_ID})
    assert dead.status_code == 409 and dead.json() == {"detail": "needs_reconnect"}
    assert (await h.connection()).needs_reconnect is True
    h.fake.clear_requests()
    again = await api.post(RESOLVE, json={"reference": REAL_ID})
    assert again.json() == {"detail": "needs_reconnect"} and h.fake.requests == []


async def test_resolved_folders_can_be_listed_and_never_leak_the_link_into_logs(api, harness, caplog):
    h = harness
    await h.connect()
    shared = h.fake.build_shared_organizer_tree(name="Pasta secreta da marca")
    top = h.fake.get(h.fake.get(shared.short_root).parents[0])
    link = f"https://drive.google.com/drive/folders/{top.id}?resourcekey=0-ChaveSecretaDoLink&usp=sharing"

    with caplog.at_level("DEBUG"):
        resolved = await api.post(RESOLVE, json={"reference": link})
        listing = await api.get(f"{DRIVE}/folders", params={"parent": resolved.json()["id"]})
        await api.post(RESOLVE, json={"reference": f"{link} {link}"})  # rejected
        await api.post(RESOLVE, json={"reference": "https://drive.google.com/drive/folders/nao-existe-1234567"})

    assert resolved.json() == {"id": top.id, "name": "Pasta secreta da marca", "can_move": True}
    assert [item["name"] for item in listing.json()["items"]] == ["Vídeos curtos", "Vídeos longos"]
    # (the test client's own "HTTP Request: GET http://test/..." lines are not the sidecar's logs)
    sidecar_logs = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("trymypost_ai") or "googleapis" in record.getMessage()
    )
    for private in ("ChaveSecretaDoLink", "Pasta secreta", ACCESS_TOKEN):
        assert private not in caplog.text
    for private in (top.id, shared.short_new, "resourcekey"):
        assert private not in sidecar_logs
    # the resource key in the pasted link is never forwarded to Drive either
    assert all("resourcekey" not in str(request) and "ChaveSecreta" not in str(request) for request in h.fake.requests)
    api.assert_no_secrets()


# --------------------------------------------------------------------------- sync status and sync now


async def test_sync_status_follows_the_connection_lifecycle(api, harness):
    h = harness
    status = (await api.get(f"{ORG}/sync/status")).json()
    assert status == {
        "state": "disconnected", "last_sync_at": None, "last_error": None,
        "pending_moves": 0, "failed_moves": 0, "last_import": None,
    }

    await h.connect()
    assert (await api.get(f"{ORG}/sync/status")).json()["state"] == "not_configured"

    await h.configure()
    assert (await api.get(f"{ORG}/sync/status")).json()["state"] == "idle"

    h.fake.add_video("a.mp4", h.tree.short_new)
    h.fake.add_video("b.mp4", h.tree.long_new)
    await h.sync()
    done = (await api.get(f"{ORG}/sync/status")).json()
    assert done["state"] == "idle" and done["last_error"] is None
    assert Z_TIMESTAMP.match(done["last_sync_at"]) and Z_TIMESTAMP.match(done["last_import"]["at"])
    assert done["last_import"]["count"] == 2

    h.fake.fail_server(None)
    await h.sync()
    errored = (await api.get(f"{ORG}/sync/status")).json()
    assert errored["state"] == "error" and errored["last_error"] == "drive_unavailable"
    assert errored["last_import"]["count"] == 2  # kept

    await h.engine.flag_needs_reconnect()
    assert (await api.get(f"{ORG}/sync/status")).json()["state"] == "needs_reconnect"
    api.assert_no_secrets()


async def test_sync_now_conflicts(api, harness):
    h = harness
    missing = await api.post(f"{ORG}/sync")
    assert (missing.status_code, missing.json()) == (409, {"detail": "drive_not_connected"})

    await h.connect()
    unconfigured = await api.post(f"{ORG}/sync")
    assert (unconfigured.status_code, unconfigured.json()) == (409, {"detail": "not_configured"})

    await h.configure()
    await h.engine.flag_needs_reconnect()
    stale = await api.post(f"{ORG}/sync")
    assert (stale.status_code, stale.json()) == (409, {"detail": "needs_reconnect"})
    assert h.fake.requests == []


async def test_sync_now_returns_syncing_and_finishes_in_the_background(ready, api):
    h = ready
    h.fake.add_video("a.mp4", h.tree.short_new)

    response = await api.post(f"{ORG}/sync")

    assert response.status_code == 200 and response.json()["state"] == "syncing"
    await h.engine.drain()
    final = (await api.get(f"{ORG}/sync/status")).json()
    assert final["state"] == "idle" and final["last_import"]["count"] == 1
    assert len(await h.posts()) == 1


async def test_saving_a_new_folder_mapping_over_http_resets_the_cursor(ready, api):
    h = ready
    h.fake.add_video("a.mp4", h.tree.short_new)
    await h.sync()
    assert (await h.sync_state()).changes_page_token is not None
    settings = (await api.get(f"{ORG}/settings")).json()

    same = await api.put(f"{ORG}/settings", json=settings)
    assert same.status_code == 200 and (await h.sync_state()).changes_page_token is not None

    other = h.fake.add_folder("Outra")
    settings["folders"]["long_posted"] = {"id": other.id, "name": "Outra"}
    changed = await api.put(f"{ORG}/settings", json=settings)
    assert changed.status_code == 200 and (await h.sync_state()).changes_page_token is None

    settings["folders"]["long_unposted"] = settings["folders"]["short_unposted"]
    duplicate = await api.put(f"{ORG}/settings", json=settings)
    assert duplicate.status_code == 422 and duplicate.json() == {"detail": "duplicate_folder"}


# --------------------------------------------------------------------------- moves over http


async def test_marking_posted_over_http_moves_the_file_right_after_the_request(ready, api):
    h = ready
    video, post = await imported(h)

    response = await api.patch(f"{ORG}/posts/{post['id']}/status", json={"status": "posted"})

    assert response.status_code == 200
    assert response.json()["status"] == "posted" and response.json()["sync_state"] == "moving"
    await h.engine.drain()
    dated_folder_of(h, video, h.tree.short_posted)
    assert (await api.get(f"{ORG}/posts/{post['id']}")).json()["sync_state"] == "ok"
    status = (await api.get(f"{ORG}/sync/status")).json()
    assert (status["pending_moves"], status["failed_moves"]) == (0, 0)


async def test_marking_the_last_channel_posted_over_http_moves_the_file(ready, api):
    h = ready
    video, post = await imported(h)
    for platform in ("tiktok", "instagram_reels"):
        step = await api.patch(
            f"{ORG}/posts/{post['id']}/channels/{platform}/status", json={"status": "posted"}
        )
        assert step.json()["sync_state"] == "ok"
    last = await api.patch(
        f"{ORG}/posts/{post['id']}/channels/youtube_shorts/status", json={"status": "posted"}
    )
    assert last.json()["sync_state"] == "moving"
    await h.engine.drain()

    dated_folder_of(h, video, h.tree.short_posted)

    undo = await api.patch(f"{ORG}/posts/{post['id']}/channels/tiktok/status", json={"status": "pending"})
    assert undo.json()["sync_state"] == "moving"
    await h.engine.drain()
    assert h.fake.get(video.id).parents == [h.tree.short_new]


async def test_a_failure_to_start_the_worker_never_fails_the_request(ready, api, monkeypatch):
    h = ready
    _, post = await imported(h)

    def broken():
        raise RuntimeError("no event loop")

    monkeypatch.setattr(h.engine, "kick_moves", broken)

    response = await api.patch(f"{ORG}/posts/{post['id']}/status", json={"status": "posted"})

    assert response.status_code == 200 and response.json()["status"] == "posted"
    assert len(await h.jobs(post["id"])) == 1  # the loop will run it


async def test_retry_endpoint(ready, api):
    h = ready
    video, post = await imported(h, can_edit=False)
    nothing = await api.post(f"{ORG}/posts/{post['id']}/drive/retry")
    assert nothing.status_code == 409 and nothing.json() == {"detail": "no_failed_move"}
    unknown = await api.post(f"{ORG}/posts/unknown/drive/retry")
    assert unknown.status_code == 404 and unknown.json() == {"detail": "post_not_found"}

    await api.patch(f"{ORG}/posts/{post['id']}/status", json={"status": "posted"})
    await h.engine.drain()
    failed = await api.get(f"{ORG}/posts/{post['id']}")
    assert failed.json()["sync_state"] == "move_failed"
    assert (await api.get(f"{ORG}/sync/status")).json()["failed_moves"] == 1

    h.fake.get(video.id).can_edit = True
    retried = await api.post(f"{ORG}/posts/{post['id']}/drive/retry")

    assert retried.status_code == 200
    assert retried.json()["id"] == post["id"] and retried.json()["sync_state"] == "moving"
    await h.engine.drain()
    dated_folder_of(h, video, h.tree.short_posted)
    assert (await api.get(f"{ORG}/posts/{post['id']}")).json()["sync_state"] == "ok"
    assert (await api.get(f"{ORG}/sync/status")).json()["failed_moves"] == 0


async def test_auto_move_off_over_http_marks_posted_without_touching_drive(ready, api):
    h = ready
    video, post = await imported(h)
    settings = (await api.get(f"{ORG}/settings")).json()
    settings["auto_move_on_posted"] = False
    assert (await api.put(f"{ORG}/settings", json=settings)).status_code == 200
    h.fake.clear_requests()

    response = await api.patch(f"{ORG}/posts/{post['id']}/status", json={"status": "posted"})
    await h.engine.drain()

    assert response.json()["status"] == "posted" and response.json()["sync_state"] == "ok"
    assert h.fake.requests == [] and h.fake.get(video.id).parents == [h.tree.short_new]


# --------------------------------------------------------------------------- thumbnails


def thumb_path(h: Harness, post_id: str):
    return h.engine.cache_dir / "organizer" / "thumbs" / f"{post_id}.jpg"


async def test_thumbnail_is_served_from_the_cache(ready, api):
    h = ready
    _, post = await imported(h)
    h.fake.clear_requests()

    response = await api.get(f"{ORG}/posts/{post['id']}/thumbnail")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "private, max-age=300"
    assert response.content[:3] == b"\xff\xd8\xff"
    assert response.content == thumb_path(h, post["id"]).read_bytes()
    assert h.fake.requests == []  # served locally, Drive not asked


async def test_a_missing_cache_file_is_refetched_once_then_served(ready, api):
    h = ready
    video, post = await imported(h)
    thumb_path(h, post["id"]).unlink()
    h.fake.clear_requests()

    first = await api.get(f"{ORG}/posts/{post['id']}/thumbnail")
    second = await api.get(f"{ORG}/posts/{post['id']}/thumbnail")

    assert first.status_code == 200 and first.content[:3] == b"\xff\xd8\xff"
    assert second.content == first.content
    assert thumb_path(h, post["id"]).is_file()
    assert len(h.fake.requests_to("GET", f"/files/{video.id}")) == 1  # get_file once
    assert len([r for r in h.fake.requests if "/thumb/" in r.path]) == 1
    api.assert_no_secrets()


async def test_thumbnail_404s_when_there_is_none(ready, api):
    h = ready
    async with h.session_factory() as session:
        manual = await service.create_post(session, {"format": "short", "file_name": "m.mp4"})
    manual_response = await api.get(f"{ORG}/posts/{manual['id']}/thumbnail")
    assert manual_response.status_code == 404 and manual_response.json() == {"detail": "no_thumbnail"}

    video = h.fake.add_video("sem.mp4", h.tree.short_new, thumbnail=False)
    await h.sync()
    post = await h.post_for(video.id)
    assert post["has_thumbnail"] is False
    h.fake.clear_requests()
    first = await api.get(f"{ORG}/posts/{post['id']}/thumbnail")
    second = await api.get(f"{ORG}/posts/{post['id']}/thumbnail")
    assert first.status_code == second.status_code == 404
    assert first.json() == {"detail": "no_thumbnail"}
    # the miss is remembered for a while: one Drive call, not one per view
    assert len(h.fake.requests_to("GET", f"/files/{video.id}")) == 1

    unknown = await api.get(f"{ORG}/posts/00000000-0000-0000-0000-000000000000/thumbnail")
    assert unknown.status_code == 404 and unknown.json() == {"detail": "post_not_found"}


async def test_thumbnail_requests_with_hostile_ids_never_touch_the_filesystem(ready, api, tmp_path):
    h = ready
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"\xff\xd8\xff secret")
    for hostile in ("..%2F..%2Fsecret", "%2E%2E%5C%2E%2E%5Csecret", "..", "C:%5Cwindows", "a%00b"):
        response = await api.get(f"{ORG}/posts/{hostile}/thumbnail")
        assert response.status_code == 404
        assert b"secret" not in response.content
    assert not (h.engine.cache_dir / "organizer").exists() or not list(
        (h.engine.cache_dir / "organizer").rglob("*secret*")
    )


async def test_thumbnail_is_not_refetched_while_a_reconnect_is_pending(ready, api):
    h = ready
    video, post = await imported(h)
    thumb_path(h, post["id"]).unlink()
    await h.engine.flag_needs_reconnect()
    h.fake.clear_requests()

    response = await api.get(f"{ORG}/posts/{post['id']}/thumbnail")

    assert response.status_code == 404 and h.fake.requests == []
    assert (await h.post(post["id"]))["id"] == post["id"]  # the post itself is untouched


async def test_a_dead_login_during_a_thumbnail_refetch_asks_for_a_reconnect(ready, api):
    h = ready
    _, post = await imported(h)
    thumb_path(h, post["id"]).unlink()
    h.fake.fail_auth(None)

    response = await api.get(f"{ORG}/posts/{post['id']}/thumbnail")

    assert response.status_code == 404
    assert (await h.connection()).needs_reconnect is True
    assert (await h.post(post["id"]))["status"] == "new"


async def test_deleting_a_missing_post_also_removes_its_cached_thumbnail(ready, api):
    h = ready
    video, post = await imported(h)
    assert thumb_path(h, post["id"]).is_file()
    h.fake.delete(video.id)
    await h.sync()

    response = await api.delete(f"{ORG}/posts/{post['id']}")

    assert response.status_code == 204
    assert not thumb_path(h, post["id"]).exists()
    blocked = await imported(h, "outro.mp4")
    conflict = await api.delete(f"{ORG}/posts/{blocked[1]['id']}")
    assert conflict.status_code == 409 and conflict.json() == {"detail": "drive_linked"}


async def test_the_thumbnail_cache_lives_under_the_cache_dir_not_the_data_dir(ready, api, tmp_path):
    h = ready
    await imported(h)
    files = [p for p in tmp_path.rglob("*.jpg")]
    assert files and all(h.cache_dir in p.parents for p in files)
