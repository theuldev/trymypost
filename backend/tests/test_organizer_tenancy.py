"""The organizer is per account: nobody reads, changes or schedules another account's posts, slots or settings."""
import sqlite3
from contextlib import closing

import pytest

API = "/api/v1/organizer"
SAO_PAULO = "America/Sao_Paulo"

ORGANIZER_ROUTES = [
    ("get", "/posts"),
    ("post", "/posts"),
    ("get", "/posts/some-id"),
    ("patch", "/posts/some-id"),
    ("delete", "/posts/some-id"),
    ("patch", "/posts/some-id/status"),
    ("put", "/posts/some-id/channels/tiktok"),
    ("delete", "/posts/some-id/channels/tiktok"),
    ("patch", "/posts/some-id/channels/tiktok/status"),
    ("get", "/slots"),
    ("get", "/slots/occurrences"),
    ("post", "/slots"),
    ("put", "/slots/some-id"),
    ("delete", "/slots/some-id"),
    ("post", "/schedule/preview"),
    ("post", "/schedule/apply"),
    ("get", "/settings"),
    ("put", "/settings"),
]


def _post(client, **overrides) -> dict:
    response = client.post(f"{API}/posts", json={"format": "short", "file_name": "video.mp4", **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def _slot(client, **overrides) -> dict:
    body = {
        "weekdays": [1, 2, 3, 4, 5, 6, 7],
        "time": "18:00",
        "format": "any",
        "platforms": [],
        "active": True,
        "timezone": SAO_PAULO,
        **overrides,
    }
    response = client.post(f"{API}/slots", json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(("method", "path"), ORGANIZER_ROUTES)
def test_every_organizer_route_requires_a_signed_in_account(api_app, method, path):
    from fastapi.testclient import TestClient

    response = TestClient(api_app).request(method, f"{API}{path}", json={})
    assert response.status_code == 401, (method, path, response.text)


def test_posts_are_private_to_their_owner(make_user_client):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    post = _post(alice, notes="alice only")

    assert bob.get(f"{API}/posts").json() == {"items": [], "total": 0}
    assert bob.get(f"{API}/posts", params={"q": "video"}).json()["total"] == 0
    for response in (
        bob.get(f"{API}/posts/{post['id']}"),
        bob.patch(f"{API}/posts/{post['id']}", json={"notes": "hijacked"}),
        bob.delete(f"{API}/posts/{post['id']}"),
        bob.patch(f"{API}/posts/{post['id']}/status", json={"status": "posted"}),
        bob.put(f"{API}/posts/{post['id']}/channels/tiktok", json={"title": "x"}),
        bob.delete(f"{API}/posts/{post['id']}/channels/tiktok"),
        bob.patch(f"{API}/posts/{post['id']}/channels/tiktok/status", json={"status": "posted"}),
    ):
        assert response.status_code == 404, response.text
        assert response.json() == {"detail": "post_not_found"}

    still_there = alice.get(f"{API}/posts/{post['id']}").json()
    assert still_there["notes"] == "alice only" and still_there["status"] == post["status"]


def test_slots_are_private_to_their_owner(make_user_client):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    slot = _slot(alice)
    body = {k: slot[k] for k in ("weekdays", "time", "format", "platforms", "active", "timezone")}

    assert bob.get(f"{API}/slots").json() == []
    assert bob.put(f"{API}/slots/{slot['id']}", json={**body, "time": "09:00"}).status_code == 404
    assert bob.delete(f"{API}/slots/{slot['id']}").status_code == 404
    window = {"from": "2030-01-07T00:00:00Z", "to": "2030-01-14T00:00:00Z"}
    assert bob.get(f"{API}/slots/occurrences", params=window).json() == []
    assert len(alice.get(f"{API}/slots/occurrences", params=window).json()) > 0
    assert alice.get(f"{API}/slots").json()[0]["time"] == "18:00"


def test_settings_are_per_account(make_user_client):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    defaults = bob.get(f"{API}/settings").json()
    saved = alice.put(
        f"{API}/settings",
        json={**defaults, "auto_move_on_posted": False, "poll_interval_seconds": 300},
    )
    assert saved.status_code == 200, saved.text

    assert alice.get(f"{API}/settings").json()["poll_interval_seconds"] == 300
    assert bob.get(f"{API}/settings").json() == defaults

    bob_saved = bob.put(f"{API}/settings", json={**defaults, "poll_interval_seconds": 90})
    assert bob_saved.status_code == 200, bob_saved.text
    assert alice.get(f"{API}/settings").json()["poll_interval_seconds"] == 300


def test_scheduling_never_reaches_another_accounts_posts_or_slots(make_user_client):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    alices_post = _post(alice)
    _slot(alice)
    bobs_slot = _slot(bob, time="10:00")

    # Bob's preview of Alice's post id finds nothing to schedule.
    preview = bob.post(f"{API}/schedule/preview", json={"post_ids": [alices_post["id"]]})
    assert preview.status_code == 200, preview.text
    assert preview.json()["assignments"] == []

    # Bob cannot apply a schedule to Alice's post, with his own slot or hers.
    applied = bob.post(
        f"{API}/schedule/apply",
        json={"assignments": [{
            "post_id": alices_post["id"],
            "scheduled_at": "2030-01-07T13:00:00Z",
            "slot_id": bobs_slot["id"],
        }]},
    )
    assert applied.status_code in (404, 409, 422), applied.text
    after = alice.get(f"{API}/posts/{alices_post['id']}").json()
    assert after["scheduled_at"] is None and after["status"] == alices_post["status"]

    # Alice's own preview does schedule it, so the rejection above came from isolation.
    own = alice.post(f"{API}/schedule/preview", json={"post_ids": [alices_post["id"]]})
    assert len(own.json()["assignments"]) == 1


def test_the_same_drive_file_can_belong_to_two_accounts(make_user_client, test_db_path):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    alice.get(f"{API}/posts")  # make sure the schema exists
    with closing(sqlite3.connect(test_db_path)) as connection:
        for post_id, owner in (("drive-a", alice.user_id), ("drive-b", bob.user_id)):
            connection.execute(
                "INSERT INTO content_posts (id, format, status, drive_file_id, file_name, sync_state, notes,"
                " created_at, updated_at, user_id) VALUES (?, 'short', 'new', 'shared-file', 'drive.mp4', 'ok', '',"
                " '2026-12-01 10:00:00.000000', '2026-12-01 10:00:00.000000', ?)",
                (post_id, owner),
            )
        connection.commit()

        with pytest.raises(sqlite3.IntegrityError):  # still unique inside one account
            connection.execute(
                "INSERT INTO content_posts (id, format, status, drive_file_id, file_name, sync_state, notes,"
                " created_at, updated_at, user_id) VALUES ('drive-dup', 'short', 'new', 'shared-file', 'drive.mp4',"
                " 'ok', '', '2026-12-01 10:00:00.000000', '2026-12-01 10:00:00.000000', ?)",
                (alice.user_id,),
            )

    assert [p["id"] for p in alice.get(f"{API}/posts").json()["items"]] == ["drive-a"]
    assert [p["id"] for p in bob.get(f"{API}/posts").json()["items"]] == ["drive-b"]
