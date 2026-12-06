"""HTTP tests for the post organizer: posts, channels, slots, scheduling and settings."""
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

API = "/api/v1/organizer"
Z_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")
SAO_PAULO = "America/Sao_Paulo"
SHORT_CHANNELS = ["tiktok", "instagram_reels", "youtube_shorts"]


@pytest.fixture(scope="module")
def schema_template(tmp_path_factory):
    """A SQLite file with the full schema, built once. Creating ~40 tables costs more than
    most of these tests, so each test starts from a copy."""
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from trymypost_ai.infrastructure.db import models  # noqa: F401
    from trymypost_ai.infrastructure.db.session import Base

    template = tmp_path_factory.mktemp("organizer-schema") / "template.db"

    async def create_schema():
        engine = create_async_engine(f"sqlite+aiosqlite:///{template.as_posix()}", poolclass=NullPool)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(create_schema())
    return template


@pytest.fixture
def api_client(test_db_path, schema_template):
    """Like the shared `api_client`, but starts from a copy of a prebuilt schema. NullPool
    keeps connections out of the per-request event loops the TestClient creates."""
    import asyncio
    import shutil

    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from trymypost_ai.infrastructure.db.session import get_db
    from trymypost_ai.transport.http.app import app

    shutil.copyfile(schema_template, test_db_path)
    engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}", poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        from trymypost_ai.transport.http import auth_routes

        auth_routes._login_limiter._hits.clear()
        auth_routes._register_limiter._hits.clear()
        client = TestClient(app)
        registered = client.post(
            "/api/v1/auth/register", json={"email": "owner@example.com", "password": "correct-horse-battery"}
        )
        assert registered.status_code == 201, registered.text
        client.headers["Authorization"] = f"Bearer {registered.json()['access_token']}"
        client.user_id = registered.json()["user"]["id"]
        yield client
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def make_post(client, **overrides) -> dict:
    body = {"format": "short", "file_name": "video.mp4", **overrides}
    response = client.post(f"{API}/posts", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_slot(client, **overrides) -> dict:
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


def fill(client, post_id: str, platform: str, **fields) -> dict:
    response = client.put(f"{API}/posts/{post_id}/channels/{platform}", json=fields)
    assert response.status_code == 200, response.text
    return response.json()


def fill_ready(client, post: dict) -> dict:
    for channel in post["channels"]:
        fields = {"description": f"texto {channel['platform']}"}
        if channel["platform"] in ("youtube", "youtube_shorts"):
            fields["title"] = "Titulo"
        post = fill(client, post["id"], channel["platform"], **fields)
    return post


def get_post(client, post_id: str) -> dict:
    response = client.get(f"{API}/posts/{post_id}")
    assert response.status_code == 200, response.text
    return response.json()


def change_status(client, post_id: str, status: str, **extra):
    return client.patch(f"{API}/posts/{post_id}/status", json={"status": status, **extra})


def parse(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def run_sql(database, statement: str, parameters=()):
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute(statement, parameters).fetchall()
        connection.commit()
    return rows


def ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


# --------------------------------------------------------------------------- settings


def test_settings_default_to_the_contract_values(api_client):
    settings = api_client.get(f"{API}/settings").json()
    assert settings == {
        "folders": {
            "short_unposted": None,
            "short_posted": None,
            "long_unposted": None,
            "long_posted": None,
        },
        "auto_move_on_posted": True,
        "import_already_posted": True,
        "default_channels": {"short": SHORT_CHANNELS, "long": ["youtube"]},
        "poll_interval_seconds": 60,
        "ai_auto_generate": False,
        "youtube_category_id": "28",
        "youtube_add_shorts_tag": True,
        "youtube_notify_subscribers": True,
    }


def test_settings_round_trip_and_drive_folders_are_stored_as_refs(api_client):
    body = {
        "folders": {
            "short_unposted": {"id": "folder-a", "name": "Curtos / Nao postados"},
            "short_posted": {"id": "folder-b", "name": "Curtos / Postados"},
            "long_unposted": None,
            "long_posted": None,
        },
        "auto_move_on_posted": False,
        "import_already_posted": False,
        "default_channels": {"short": ["tiktok"], "long": []},
        "poll_interval_seconds": 120,
        "ai_auto_generate": True,
        "youtube_category_id": "27",
        "youtube_add_shorts_tag": False,
        "youtube_notify_subscribers": False,
    }
    assert api_client.put(f"{API}/settings", json=body).json() == body
    assert api_client.get(f"{API}/settings").json() == body


@pytest.mark.parametrize(
    "patch",
    [
        {"poll_interval_seconds": 29},
        {"poll_interval_seconds": 3601},
        {"default_channels": {"short": ["youtube"], "long": ["youtube"]}},
        {"default_channels": {"short": ["tiktok"], "long": ["tiktok"]}},
        {"default_channels": {"short": ["tiktok", "tiktok"], "long": ["youtube"]}},
        {"default_channels": {"short": ["facebook"], "long": ["youtube"]}},
        {"folders": {"short_unposted": {"name": "sem id"}}},
        {"folders": {"short_unposted": {"id": "", "name": "x"}}},
    ],
)
def test_settings_validation(api_client, patch):
    body = {**api_client.get(f"{API}/settings").json(), **patch}
    assert api_client.put(f"{API}/settings", json=body).status_code == 422


def test_poll_interval_bounds_are_accepted(api_client):
    for seconds in (30, 3600):
        response = api_client.put(f"{API}/settings", json={"poll_interval_seconds": seconds})
        assert response.status_code == 200
        assert response.json()["poll_interval_seconds"] == seconds


def test_changed_default_channels_apply_to_new_posts(api_client):
    api_client.put(f"{API}/settings", json={"default_channels": {"short": ["tiktok"], "long": ["youtube"]}})
    assert [channel["platform"] for channel in make_post(api_client)["channels"]] == ["tiktok"]


# --------------------------------------------------------------------------- create / read


def test_short_post_gets_the_default_channels_in_display_order(api_client):
    post = make_post(api_client, file_name="  Lancamento.mp4  ")
    assert post["file_name"] == "Lancamento.mp4"
    assert post["format"] == "short"
    assert post["status"] == "new"
    assert post["source"] == "manual"
    assert post["sync_state"] == "ok"
    assert post["has_thumbnail"] is False
    assert post["notes"] == ""
    assert post["scheduled_at"] is None and post["posted_at"] is None
    assert [channel["platform"] for channel in post["channels"]] == SHORT_CHANNELS
    assert all(channel["status"] == "pending" for channel in post["channels"])
    assert all(channel["title"] is None and channel["hashtags"] == [] for channel in post["channels"])
    for key in ("drive_file_id", "mime_type", "size_bytes", "duration_ms", "width", "height"):
        assert post[key] is None
    assert Z_TIMESTAMP.match(post["created_at"]) and Z_TIMESTAMP.match(post["updated_at"])
    assert post["readiness"] == {
        "ready": False,
        "missing": [
            {"code": "description", "platform": "tiktok"},
            {"code": "description", "platform": "instagram_reels"},
            {"code": "title", "platform": "youtube_shorts"},
            {"code": "description", "platform": "youtube_shorts"},
        ],
    }
    assert get_post(api_client, post["id"]) == post


def test_long_post_gets_a_youtube_channel(api_client):
    post = make_post(api_client, format="long")
    assert [channel["platform"] for channel in post["channels"]] == ["youtube"]
    assert post["readiness"]["missing"] == [
        {"code": "title", "platform": "youtube"},
        {"code": "description", "platform": "youtube"},
    ]


def test_explicit_channels_override_the_defaults_and_empty_means_none(api_client):
    post = make_post(
        api_client,
        notes="gravado na sexta",
        channels=[
            {"platform": "youtube_shorts", "title": " Titulo ", "description": "Desc", "hashtags": [" #a ", "", "#b"]},
            {"platform": "tiktok", "description": "Legenda"},
        ],
    )
    assert [channel["platform"] for channel in post["channels"]] == ["tiktok", "youtube_shorts"]
    shorts = post["channels"][1]
    assert shorts["title"] == "Titulo" and shorts["hashtags"] == ["#a", "#b"]
    assert post["status"] == "draft"  # notes and copy already exist
    assert post["readiness"] == {"ready": True, "missing": []}

    empty = make_post(api_client, channels=[])
    assert empty["channels"] == []
    assert empty["readiness"] == {"ready": False, "missing": [{"code": "no_channels", "platform": None}]}
    assert empty["status"] == "new"


def test_creating_with_a_schedule_makes_a_scheduled_post(api_client):
    post = make_post(api_client, scheduled_at="2026-12-01T18:00:00-03:00")
    assert post["status"] == "scheduled"
    assert post["scheduled_at"] == "2026-12-01T21:00:00Z"
    assert all(channel["scheduled_at"] is None for channel in post["channels"])


@pytest.mark.parametrize(
    "body",
    [
        {"format": "short", "file_name": ""},
        {"format": "short", "file_name": "   "},
        {"format": "short", "file_name": "x" * 256},
        {"format": "short"},
        {"file_name": "a.mp4"},
        {"format": "medium", "file_name": "a.mp4"},
        {"format": "short", "file_name": "a.mp4", "scheduled_at": "2026-12-01T18:00:00"},
        {"format": "short", "file_name": "a.mp4", "channels": [{"platform": "youtube"}]},
        {"format": "long", "file_name": "a.mp4", "channels": [{"platform": "tiktok"}]},
        {"format": "short", "file_name": "a.mp4", "channels": [{"platform": "facebook"}]},
        {"format": "short", "file_name": "a.mp4", "channels": [{"platform": "tiktok"}, {"platform": "tiktok"}]},
        {"format": "short", "file_name": "a.mp4", "channels": [{"platform": "tiktok", "title": "nao pode"}]},
        {"format": "short", "file_name": "a.mp4", "channels": [{"platform": "tiktok", "title": ""}]},
        {"format": "short", "file_name": "a.mp4", "channels": [{"platform": "tiktok", "scheduled_at": "2026-12-01T18:00:00"}]},
    ],
)
def test_create_validation(api_client, body):
    assert api_client.post(f"{API}/posts", json=body).status_code == 422


def test_a_255_character_file_name_is_accepted(api_client):
    assert len(make_post(api_client, file_name="x" * 255)["file_name"]) == 255


def test_unknown_post_is_404(api_client):
    assert api_client.get(f"{API}/posts/nope").status_code == 404
    assert api_client.patch(f"{API}/posts/nope", json={"notes": "x"}).status_code == 404
    assert api_client.delete(f"{API}/posts/nope").status_code == 404
    assert change_status(api_client, "nope", "draft").status_code == 404
    assert api_client.put(f"{API}/posts/nope/channels/tiktok", json={}).status_code == 404
    assert api_client.get(f"{API}/posts/nope/thumbnail").status_code == 404


@pytest.mark.skip(reason="the thumbnail route arrives with the Drive stage")
def test_thumbnail_is_a_stub(api_client):
    post = make_post(api_client)
    response = api_client.get(f"{API}/posts/{post['id']}/thumbnail")
    assert response.status_code == 404
    assert response.json() == {"detail": "no_thumbnail"}


# --------------------------------------------------------------------------- patch / delete


def test_patch_updates_only_the_sent_fields_and_null_clears_the_schedule(api_client):
    post = make_post(api_client, notes="n1")
    renamed = api_client.patch(f"{API}/posts/{post['id']}", json={"file_name": "  novo.mp4 "}).json()
    assert renamed["file_name"] == "novo.mp4" and renamed["notes"] == "n1"

    scheduled = api_client.patch(f"{API}/posts/{post['id']}", json={"scheduled_at": "2026-12-05T12:00:00Z"}).json()
    assert scheduled["status"] == "scheduled" and scheduled["scheduled_at"] == "2026-12-05T12:00:00Z"
    assert scheduled["file_name"] == "novo.mp4"

    cleared = api_client.patch(f"{API}/posts/{post['id']}", json={"scheduled_at": None}).json()
    assert cleared["scheduled_at"] is None
    assert cleared["status"] == "draft"  # it was scheduled, and notes exist


@pytest.mark.parametrize(
    "body",
    [{"file_name": ""}, {"file_name": None}, {"notes": None}, {"scheduled_at": "2026-12-05T12:00:00"}],
)
def test_patch_validation(api_client, body):
    post = make_post(api_client)
    assert api_client.patch(f"{API}/posts/{post['id']}", json=body).status_code == 422


def test_editing_notes_moves_a_new_post_to_draft(api_client):
    post = make_post(api_client)
    assert post["status"] == "new"
    assert api_client.patch(f"{API}/posts/{post['id']}", json={"file_name": "b.mp4"}).json()["status"] == "new"
    assert api_client.patch(f"{API}/posts/{post['id']}", json={"notes": "lembrar"}).json()["status"] == "draft"


def test_delete_manual_post_removes_it_and_its_channels(api_client, test_db_path):
    post = make_post(api_client)
    assert api_client.delete(f"{API}/posts/{post['id']}").status_code == 204
    assert api_client.get(f"{API}/posts/{post['id']}").status_code == 404
    assert run_sql(test_db_path, "SELECT COUNT(*) FROM content_post_channels") == [(0,)]


def insert_drive_post(test_db_path, owner_id, post_id="drive-1", sync_state="ok"):
    run_sql(
        test_db_path,
        "INSERT INTO content_posts (id, format, status, drive_file_id, file_name, sync_state, notes, created_at, updated_at, user_id) "
        "VALUES (?, 'short', 'new', ?, 'drive.mp4', ?, '', '2026-12-01 10:00:00.000000', '2026-12-01 10:00:00.000000', ?)",
        (post_id, f"file-{post_id}", sync_state, owner_id),
    )


def test_drive_linked_posts_cannot_be_deleted_unless_the_file_is_missing(api_client, test_db_path):
    api_client.get(f"{API}/posts")  # make sure the schema exists
    insert_drive_post(test_db_path, api_client.user_id)
    post = get_post(api_client, "drive-1")
    assert post["source"] == "drive" and post["drive_file_id"] == "file-drive-1"

    blocked = api_client.delete(f"{API}/posts/drive-1")
    assert blocked.status_code == 409 and blocked.json() == {"detail": "drive_linked"}

    run_sql(test_db_path, "UPDATE content_posts SET sync_state='missing' WHERE id='drive-1'")
    assert api_client.delete(f"{API}/posts/drive-1").status_code == 204
    assert api_client.get(f"{API}/posts/drive-1").status_code == 404


# --------------------------------------------------------------------------- channels


def test_put_channel_creates_updates_and_keeps_absent_fields(api_client):
    post = make_post(api_client, format="long", channels=[])
    created = fill(api_client, post["id"], "youtube", title="Titulo", description="Desc", hashtags=["#a"])
    assert created["channels"] == [
        {
            "platform": "youtube",
            "title": "Titulo",
            "description": "Desc",
            "hashtags": ["#a"],
            "scheduled_at": None,
            "status": "pending",
            "posted_at": None,
            "post_url": None,
            "ai_fields": [],
        }
    ]
    assert created["status"] == "draft"
    assert created["readiness"] == {"ready": True, "missing": []}

    updated = fill(api_client, post["id"], "youtube", description="Nova")
    channel = updated["channels"][0]
    assert (channel["title"], channel["description"], channel["hashtags"]) == ("Titulo", "Nova", ["#a"])

    cleared = fill(api_client, post["id"], "youtube", title=None, hashtags=[], scheduled_at="2026-12-02T10:00:00Z")
    channel = cleared["channels"][0]
    assert (channel["title"], channel["hashtags"], channel["scheduled_at"]) == (None, [], "2026-12-02T10:00:00Z")
    assert channel["description"] == "Nova"
    assert cleared["status"] == "scheduled"  # a pending channel has its own schedule

    unscheduled = fill(api_client, post["id"], "youtube", scheduled_at=None)
    assert unscheduled["channels"][0]["scheduled_at"] is None
    assert unscheduled["status"] == "draft"


def test_channel_defaults_when_created_with_an_empty_body(api_client):
    post = make_post(api_client, channels=[])
    channel = fill(api_client, post["id"], "tiktok")["channels"][0]
    assert channel["title"] is None and channel["description"] == "" and channel["hashtags"] == []


def test_channels_come_back_in_display_order(api_client):
    post = make_post(api_client, channels=[])
    for platform in ("youtube_shorts", "tiktok", "instagram_reels"):
        post = fill(api_client, post["id"], platform, description="x")
    assert [channel["platform"] for channel in post["channels"]] == SHORT_CHANNELS


def test_title_is_only_allowed_on_youtube_channels(api_client):
    post = make_post(api_client)
    for platform in ("tiktok", "instagram_reels"):
        rejected = api_client.put(f"{API}/posts/{post['id']}/channels/{platform}", json={"title": "x"})
        assert rejected.status_code == 422
        assert api_client.put(f"{API}/posts/{post['id']}/channels/{platform}", json={"title": None}).status_code == 200
    assert fill(api_client, post["id"], "youtube_shorts", title="ok")["channels"][2]["title"] == "ok"


def test_platform_must_match_the_post_format(api_client):
    short, long = make_post(api_client), make_post(api_client, format="long")
    assert api_client.put(f"{API}/posts/{short['id']}/channels/youtube", json={}).status_code == 422
    assert api_client.put(f"{API}/posts/{long['id']}/channels/tiktok", json={}).status_code == 422
    assert api_client.put(f"{API}/posts/{long['id']}/channels/facebook", json={}).status_code == 422


@pytest.mark.parametrize(
    "body",
    [{"description": None}, {"hashtags": "#a"}, {"scheduled_at": "2026-12-02T10:00:00"}, {"hashtags": ["x" * 101]}],
)
def test_channel_body_validation(api_client, body):
    post = make_post(api_client)
    assert api_client.put(f"{API}/posts/{post['id']}/channels/tiktok", json=body).status_code == 422


def test_delete_channel(api_client):
    post = make_post(api_client)
    after = api_client.delete(f"{API}/posts/{post['id']}/channels/tiktok")
    assert after.status_code == 200
    assert [channel["platform"] for channel in after.json()["channels"]] == ["instagram_reels", "youtube_shorts"]
    assert api_client.delete(f"{API}/posts/{post['id']}/channels/tiktok").status_code == 404
    assert api_client.delete(f"{API}/posts/missing/channels/tiktok").status_code == 404


def test_channel_status_posts_and_unposts_the_whole_post(api_client):
    post = fill_ready(api_client, make_post(api_client, scheduled_at="2026-12-01T21:00:00Z"))
    assert post["status"] == "scheduled"
    base = f"{API}/posts/{post['id']}/channels"

    first = api_client.patch(f"{base}/tiktok/status", json={"status": "posted", "posted_at": "2026-12-01T21:05:00Z", "post_url": " https://tiktok.example/1 "})
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "scheduled" and body["posted_at"] is None
    assert body["channels"][0]["status"] == "posted"
    assert body["channels"][0]["posted_at"] == "2026-12-01T21:05:00Z"
    assert body["channels"][0]["post_url"] == "https://tiktok.example/1"

    api_client.patch(f"{base}/instagram_reels/status", json={"status": "posted", "posted_at": "2026-12-01T22:00:00Z"})
    last = api_client.patch(f"{base}/youtube_shorts/status", json={"status": "posted", "posted_at": "2026-12-01T21:30:00Z"}).json()
    assert last["status"] == "posted"
    assert last["posted_at"] == "2026-12-01T22:00:00Z"  # latest channel posted_at

    unposted = api_client.patch(f"{base}/instagram_reels/status", json={"status": "pending"}).json()
    channel = unposted["channels"][1]
    assert channel["status"] == "pending" and channel["posted_at"] is None and channel["post_url"] is None
    assert unposted["status"] == "scheduled" and unposted["posted_at"] is None  # post-level schedule is kept

    api_client.patch(f"{API}/posts/{post['id']}", json={"scheduled_at": None})
    assert get_post(api_client, post["id"])["status"] == "draft"


def test_channel_status_defaults_posted_at_to_now(api_client):
    post = make_post(api_client, format="long")
    before = datetime.now(timezone.utc) - timedelta(seconds=2)
    body = api_client.patch(f"{API}/posts/{post['id']}/channels/youtube/status", json={"status": "posted"}).json()
    stamp = datetime.fromisoformat(body["channels"][0]["posted_at"].replace("Z", "+00:00"))
    assert before <= stamp <= datetime.now(timezone.utc) + timedelta(seconds=2)
    assert body["status"] == "posted" and body["posted_at"] == body["channels"][0]["posted_at"]


def test_channel_status_errors(api_client):
    post = make_post(api_client)
    url = f"{API}/posts/{post['id']}/channels"
    assert api_client.patch(f"{url}/youtube/status", json={"status": "posted"}).status_code == 404
    assert api_client.patch(f"{url}/tiktok/status", json={"status": "done"}).status_code == 422
    assert api_client.patch(f"{url}/tiktok/status", json={"status": "posted", "posted_at": "2026-12-01T10:00:00"}).status_code == 422
    assert api_client.patch(f"{API}/posts/missing/channels/tiktok/status", json={"status": "posted"}).status_code == 404


# --------------------------------------------------------------------------- status endpoint


def test_marking_posted_marks_every_channel_and_keeps_earlier_posted_at(api_client):
    post = make_post(api_client)
    api_client.patch(f"{API}/posts/{post['id']}/channels/tiktok/status", json={"status": "posted", "posted_at": "2026-12-01T10:00:00Z"})
    done = change_status(api_client, post["id"], "posted").json()
    assert done["status"] == "posted"
    assert all(channel["status"] == "posted" for channel in done["channels"])
    assert done["channels"][0]["posted_at"] == "2026-12-01T10:00:00Z"
    assert Z_TIMESTAMP.match(done["channels"][1]["posted_at"])
    assert parse(done["posted_at"]) == max(parse(channel["posted_at"]) for channel in done["channels"])
    again = change_status(api_client, post["id"], "posted").json()
    assert again["channels"] == done["channels"]


def test_marking_posted_needs_channels(api_client):
    post = make_post(api_client, channels=[])
    response = change_status(api_client, post["id"], "posted")
    assert response.status_code == 409 and response.json() == {"detail": "no_channels"}


def test_scheduling_needs_a_schedule_and_resets_posted_channels(api_client):
    post = make_post(api_client)
    assert change_status(api_client, post["id"], "scheduled").status_code == 422
    assert change_status(api_client, post["id"], "scheduled", scheduled_at=None).status_code == 422
    assert change_status(api_client, post["id"], "scheduled", scheduled_at="2026-12-01T10:00:00").status_code == 422
    assert get_post(api_client, post["id"])["status"] == "new"  # nothing changed by the failures

    scheduled = change_status(api_client, post["id"], "scheduled", scheduled_at="2026-12-04T15:00:00Z").json()
    assert scheduled["status"] == "scheduled" and scheduled["scheduled_at"] == "2026-12-04T15:00:00Z"

    change_status(api_client, post["id"], "posted")
    back = change_status(api_client, post["id"], "scheduled").json()  # keeps the existing schedule
    assert back["status"] == "scheduled" and back["posted_at"] is None
    assert all(c["status"] == "pending" and c["posted_at"] is None for c in back["channels"])

    moved = change_status(api_client, post["id"], "scheduled", scheduled_at="2026-12-09T15:00:00Z").json()
    assert moved["scheduled_at"] == "2026-12-09T15:00:00Z"


def test_a_channel_level_schedule_is_enough_to_schedule(api_client):
    post = make_post(api_client)
    fill(api_client, post["id"], "tiktok", scheduled_at="2026-12-03T10:00:00Z")
    change_status(api_client, post["id"], "draft")  # clears channel schedules
    assert get_post(api_client, post["id"])["channels"][0]["scheduled_at"] is None
    fill(api_client, post["id"], "tiktok", scheduled_at="2026-12-03T10:00:00Z")
    assert change_status(api_client, post["id"], "scheduled").json()["status"] == "scheduled"


def test_draft_clears_every_schedule_and_posted_state(api_client):
    post = make_post(api_client, scheduled_at="2026-12-04T15:00:00Z")
    fill(api_client, post["id"], "tiktok", scheduled_at="2026-12-05T15:00:00Z")
    change_status(api_client, post["id"], "posted")
    draft = change_status(api_client, post["id"], "draft").json()
    assert draft["status"] == "draft"
    assert draft["scheduled_at"] is None and draft["posted_at"] is None
    assert all(
        c["scheduled_at"] is None and c["status"] == "pending" and c["posted_at"] is None and c["post_url"] is None
        for c in draft["channels"]
    )


def test_draft_on_a_new_post_is_an_explicit_edit(api_client):
    post = make_post(api_client)
    assert change_status(api_client, post["id"], "draft").json()["status"] == "draft"


@pytest.mark.parametrize("status", ["new", "bogus", ""])
def test_status_endpoint_rejects_other_statuses(api_client, status):
    post = make_post(api_client)
    assert change_status(api_client, post["id"], status).status_code == 422


def test_full_lifecycle(api_client):
    post = make_post(api_client)
    assert post["status"] == "new"
    post = fill(api_client, post["id"], "tiktok", description="legenda")
    assert post["status"] == "draft"  # first edit
    post = api_client.patch(f"{API}/posts/{post['id']}", json={"scheduled_at": "2026-12-06T12:00:00Z"}).json()
    assert post["status"] == "scheduled"
    post = change_status(api_client, post["id"], "posted").json()
    assert post["status"] == "posted" and post["posted_at"]
    post = api_client.patch(f"{API}/posts/{post['id']}/channels/youtube_shorts/status", json={"status": "pending"}).json()
    assert post["status"] == "scheduled"  # un-posting returns to the schedule
    post = api_client.patch(f"{API}/posts/{post['id']}", json={"scheduled_at": None}).json()
    assert post["status"] == "draft"


# --------------------------------------------------------------------------- list


def seed_listing(client):
    alpha = make_post(client, file_name="alpha.mp4", scheduled_at="2026-12-03T21:00:00Z")
    beta = make_post(client, file_name="beta.mp4", scheduled_at="2026-12-02T21:00:00Z")
    acao = make_post(client, format="long", file_name="Ação do Dia.mp4")
    delta = make_post(client, file_name="delta.mp4")
    return alpha["id"], beta["id"], acao["id"], delta["id"]


def test_list_orders_by_schedule_then_newest_first(api_client):
    alpha, beta, acao, delta = seed_listing(api_client)
    response = api_client.get(f"{API}/posts")
    assert ids(response) == [beta, alpha, delta, acao]
    assert response.json()["total"] == 4


def test_list_filters_by_status_format_and_unscheduled(api_client):
    alpha, beta, acao, delta = seed_listing(api_client)
    assert ids(api_client.get(f"{API}/posts", params={"status": "scheduled"})) == [beta, alpha]
    assert ids(api_client.get(f"{API}/posts", params={"status": "new"})) == [delta, acao]
    assert ids(api_client.get(f"{API}/posts", params={"format": "long"})) == [acao]
    assert ids(api_client.get(f"{API}/posts", params={"unscheduled": "true"})) == [delta, acao]
    assert ids(api_client.get(f"{API}/posts", params={"unscheduled": "false"})) == [beta, alpha, delta, acao]
    assert api_client.get(f"{API}/posts", params={"status": "bogus"}).status_code == 422
    assert api_client.get(f"{API}/posts", params={"format": "bogus"}).status_code == 422


def test_list_text_search_is_case_and_accent_aware_over_names_notes_and_channels(api_client):
    alpha, beta, acao, delta = seed_listing(api_client)
    for term in ("AÇÃO", "ação", "dia.MP4"):
        assert ids(api_client.get(f"{API}/posts", params={"q": term})) == [acao]
    api_client.patch(f"{API}/posts/{alpha}", json={"notes": "Campanha de NATAL"})
    fill(api_client, delta, "tiktok", description="Super PROMOÇÃO")
    fill(api_client, beta, "youtube_shorts", title="Titulo Especial")
    assert ids(api_client.get(f"{API}/posts", params={"q": "natal"})) == [alpha]
    assert ids(api_client.get(f"{API}/posts", params={"q": "promoção"})) == [delta]
    assert ids(api_client.get(f"{API}/posts", params={"q": "especial"})) == [beta]
    assert ids(api_client.get(f"{API}/posts", params={"q": "inexistente"})) == []
    assert ids(api_client.get(f"{API}/posts", params={"q": "  "})) == [beta, alpha, delta, acao]


def test_list_schedule_range_is_inclusive_from_exclusive_to(api_client):
    alpha, beta, _, _ = seed_listing(api_client)
    window = {"scheduled_from": "2026-12-02T21:00:00Z", "scheduled_to": "2026-12-03T21:00:00Z"}
    assert ids(api_client.get(f"{API}/posts", params=window)) == [beta]
    assert ids(api_client.get(f"{API}/posts", params={"scheduled_from": "2026-12-03T00:00:00Z"})) == [alpha]
    assert ids(api_client.get(f"{API}/posts", params={"scheduled_to": "2026-12-03T00:00:00Z"})) == [beta]
    offset = {"scheduled_from": "2026-12-02T18:00:00-03:00", "scheduled_to": "2026-12-03T18:00:00-03:00"}
    assert ids(api_client.get(f"{API}/posts", params=offset)) == [beta]
    assert api_client.get(f"{API}/posts", params={"scheduled_from": "2026-12-02T21:00:00"}).status_code == 422


def test_list_uses_the_earliest_channel_schedule(api_client):
    alpha, beta, acao, delta = seed_listing(api_client)
    fill(api_client, delta, "tiktok", scheduled_at="2026-12-01T10:00:00Z")
    assert ids(api_client.get(f"{API}/posts")) == [delta, beta, alpha, acao]
    found = api_client.get(f"{API}/posts", params={"scheduled_to": "2026-12-02T00:00:00Z"})
    assert ids(found) == [delta]
    assert found.json()["items"][0]["status"] == "scheduled"
    assert ids(api_client.get(f"{API}/posts", params={"unscheduled": "true"})) == [acao]


def test_posted_posts_stay_on_the_calendar_but_do_not_occupy_slots(api_client):
    alpha, beta, _, _ = seed_listing(api_client)
    change_status(api_client, alpha, "posted")
    in_range = {"scheduled_from": "2026-12-03T00:00:00Z", "scheduled_to": "2026-12-04T00:00:00Z"}
    assert ids(api_client.get(f"{API}/posts", params=in_range)) == [alpha]
    assert alpha not in ids(api_client.get(f"{API}/posts", params={"unscheduled": "true"}))
    make_slot(api_client, time="18:00")
    window = {"from": "2026-12-03T00:00:00Z", "to": "2026-12-04T00:00:00Z"}
    (occurrence,) = api_client.get(f"{API}/slots/occurrences", params=window).json()
    assert occurrence["starts_at"] == "2026-12-03T21:00:00Z"  # where the posted alpha was scheduled
    assert occurrence["occupied_by"] == []
    window = {"from": "2026-12-02T00:00:00Z", "to": "2026-12-03T00:00:00Z"}
    assert api_client.get(f"{API}/slots/occurrences", params=window).json()[0]["occupied_by"] == [beta]


def test_list_pagination(api_client):
    alpha, beta, acao, delta = seed_listing(api_client)
    page = api_client.get(f"{API}/posts", params={"limit": 2, "offset": 1})
    assert ids(page) == [alpha, delta]
    assert page.json()["total"] == 4
    assert ids(api_client.get(f"{API}/posts", params={"limit": 2, "offset": 4})) == []
    for params in ({"limit": 0}, {"limit": 1001}, {"offset": -1}):
        assert api_client.get(f"{API}/posts", params=params).status_code == 422


# --------------------------------------------------------------------------- slots


def test_slot_crud_and_ordering(api_client):
    late = make_slot(api_client, time="21:30")
    early = make_slot(api_client, time="09:00", weekdays=[5, 1, 1], format="short", platforms=["youtube_shorts", "tiktok"])
    assert early["weekdays"] == [1, 5]
    assert early["platforms"] == ["tiktok", "youtube_shorts"]
    assert [slot["id"] for slot in api_client.get(f"{API}/slots").json()] == [early["id"], late["id"]]

    body = {"weekdays": [2], "time": "10:15", "format": "long", "platforms": ["youtube"], "active": False, "timezone": "America/New_York"}
    replaced = api_client.put(f"{API}/slots/{late['id']}", json=body)
    assert replaced.status_code == 200
    assert replaced.json() == {"id": late["id"], **body}
    assert [slot["id"] for slot in api_client.get(f"{API}/slots").json()] == [early["id"], late["id"]]

    assert api_client.delete(f"{API}/slots/{early['id']}").status_code == 204
    assert [slot["id"] for slot in api_client.get(f"{API}/slots").json()] == [late["id"]]
    assert api_client.delete(f"{API}/slots/{early['id']}").status_code == 404
    assert api_client.put(f"{API}/slots/{early['id']}", json=body).status_code == 404


def test_equal_times_keep_creation_order(api_client):
    first, second = make_slot(api_client), make_slot(api_client)
    assert [slot["id"] for slot in api_client.get(f"{API}/slots").json()] == [first["id"], second["id"]]


@pytest.mark.parametrize(
    "patch",
    [
        {"weekdays": []},
        {"weekdays": [0]},
        {"weekdays": [8]},
        {"weekdays": [1, 8]},
        {"time": "24:00"},
        {"time": "9:00"},
        {"time": "09:60"},
        {"time": "09:00:00"},
        {"time": ""},
        {"format": "medium"},
        {"format": "short", "platforms": ["youtube"]},
        {"format": "long", "platforms": ["tiktok"]},
        {"format": "any", "platforms": ["facebook"]},
        {"timezone": "Mars/Olympus"},
        {"timezone": ""},
        {"timezone": "../etc/passwd"},
        {"active": "maybe"},
    ],
)
def test_slot_validation(api_client, patch):
    body = {"weekdays": [1], "time": "18:00", "format": "any", "platforms": [], "active": True, "timezone": SAO_PAULO, **patch}
    assert api_client.post(f"{API}/slots", json=body).status_code == 422
    existing = make_slot(api_client)
    assert api_client.put(f"{API}/slots/{existing['id']}", json=body).status_code == 422


def test_any_format_slots_allow_all_four_platforms(api_client):
    slot = make_slot(api_client, platforms=["tiktok", "instagram_reels", "youtube_shorts", "youtube"])
    assert slot["platforms"] == ["tiktok", "instagram_reels", "youtube_shorts", "youtube"]


def test_occurrences_expand_in_the_slot_timezone(api_client):
    slot = make_slot(api_client, time="21:00", format="short", platforms=["tiktok"])
    make_slot(api_client, time="21:00", active=False)
    response = api_client.get(f"{API}/slots/occurrences", params={"from": "2026-12-01T12:00:00Z", "to": "2026-12-03T12:00:00Z"})
    assert response.status_code == 200
    assert response.json() == [
        {"slot_id": slot["id"], "starts_at": "2026-12-02T00:00:00Z", "format": "short", "platforms": ["tiktok"], "occupied_by": []},
        {"slot_id": slot["id"], "starts_at": "2026-12-03T00:00:00Z", "format": "short", "platforms": ["tiktok"], "occupied_by": []},
    ]


def test_occurrences_are_dst_correct_for_a_dst_zone(api_client):
    make_slot(api_client, time="02:30", timezone="America/New_York")
    response = api_client.get(f"{API}/slots/occurrences", params={"from": "2026-03-06T00:00:00Z", "to": "2026-03-11T00:00:00Z"})
    assert [item["starts_at"] for item in response.json()] == [
        "2026-03-06T07:30:00Z",
        "2026-03-07T07:30:00Z",
        "2026-03-09T06:30:00Z",
        "2026-03-10T06:30:00Z",
    ]


def test_occurrences_report_who_occupies_them(api_client):
    make_slot(api_client, time="21:00", format="short")
    window = {"from": "2026-12-01T12:00:00Z", "to": "2026-12-02T12:00:00Z"}
    short_post = make_post(api_client, scheduled_at="2026-12-02T00:00:00Z")
    long_post = make_post(api_client, format="long", scheduled_at="2026-12-02T00:00:00Z")
    by_channel = make_post(api_client, channels=[{"platform": "tiktok", "scheduled_at": "2026-12-02T00:00:30Z"}])
    elsewhere = make_post(api_client, scheduled_at="2026-12-02T00:01:00Z")
    posted = make_post(api_client, scheduled_at="2026-12-02T00:00:00Z")
    change_status(api_client, posted["id"], "posted")

    occupied = api_client.get(f"{API}/slots/occurrences", params=window).json()[0]["occupied_by"]
    assert occupied == sorted([short_post["id"], by_channel["id"]])
    assert long_post["id"] not in occupied and elsewhere["id"] not in occupied and posted["id"] not in occupied


def test_a_partially_posted_post_only_occupies_through_its_pending_channels(api_client):
    make_slot(api_client, time="21:00")
    post = make_post(api_client)
    fill(api_client, post["id"], "tiktok", scheduled_at="2026-12-02T00:00:00Z")
    fill(api_client, post["id"], "instagram_reels", scheduled_at="2026-12-03T00:00:00Z")
    api_client.patch(f"{API}/posts/{post['id']}/channels/tiktok/status", json={"status": "posted"})
    found = api_client.get(f"{API}/slots/occurrences", params={"from": "2026-12-01T12:00:00Z", "to": "2026-12-03T12:00:00Z"}).json()
    assert [item["occupied_by"] for item in found] == [[], [post["id"]]]


def test_occurrence_range_rules(api_client):
    make_slot(api_client)
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    ok = api_client.get(f"{API}/slots/occurrences", params={"from": start.isoformat().replace("+00:00", "Z"), "to": (start + timedelta(days=62)).isoformat().replace("+00:00", "Z")})
    assert ok.status_code == 200 and len(ok.json()) == 62
    too_long = api_client.get(f"{API}/slots/occurrences", params={"from": "2026-12-01T00:00:00Z", "to": "2027-02-01T00:00:01Z"})
    assert too_long.status_code == 422
    backwards = api_client.get(f"{API}/slots/occurrences", params={"from": "2026-12-02T00:00:00Z", "to": "2026-12-01T00:00:00Z"})
    assert backwards.status_code == 422
    assert api_client.get(f"{API}/slots/occurrences", params={"from": "2026-12-01T00:00:00", "to": "2026-12-02T00:00:00Z"}).status_code == 422
    assert api_client.get(f"{API}/slots/occurrences", params={"from": "2026-12-01T00:00:00Z"}).status_code == 422
    assert api_client.get(f"{API}/slots/occurrences").status_code == 422


def test_changing_slots_never_rewrites_scheduled_posts(api_client):
    slot = make_slot(api_client, time="21:00")
    post = make_post(api_client)
    plan = api_client.post(f"{API}/schedule/preview", json={"from": "2026-12-01T00:00:00Z"}).json()
    applied = api_client.post(f"{API}/schedule/apply", json={"assignments": plan["assignments"]}).json()
    scheduled_at = applied["items"][0]["scheduled_at"]
    api_client.put(f"{API}/slots/{slot['id']}", json={**slot, "time": "08:00", "active": False})
    api_client.delete(f"{API}/slots/{slot['id']}")
    assert get_post(api_client, post["id"])["scheduled_at"] == scheduled_at


# --------------------------------------------------------------------------- preview / apply


def preview(client, **body):
    response = client.post(f"{API}/schedule/preview", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_preview_assigns_oldest_posts_first_without_persisting(api_client):
    slot = make_slot(api_client, time="18:00")
    first, second, third = (make_post(api_client, file_name=f"v{index}.mp4") for index in range(3))
    plan = preview(api_client, **{"from": "2026-12-01T00:00:00Z"})
    assert plan == {
        "assignments": [
            {"post_id": first["id"], "scheduled_at": "2026-12-01T21:00:00Z", "slot_id": slot["id"]},
            {"post_id": second["id"], "scheduled_at": "2026-12-02T21:00:00Z", "slot_id": slot["id"]},
            {"post_id": third["id"], "scheduled_at": "2026-12-03T21:00:00Z", "slot_id": slot["id"]},
        ],
        "unassigned": [],
    }
    assert all(get_post(api_client, post["id"])["scheduled_at"] is None for post in (first, second, third))


def test_preview_defaults_to_now(api_client):
    make_slot(api_client)
    post = make_post(api_client)
    before = datetime.now(timezone.utc)
    plan = preview(api_client)
    assert [item["post_id"] for item in plan["assignments"]] == [post["id"]]
    assigned = parse(plan["assignments"][0]["scheduled_at"])
    assert before <= assigned <= datetime.now(timezone.utc) + timedelta(days=1, minutes=1)


def test_preview_skips_posts_that_are_not_new_or_draft_and_occupied_slots(api_client):
    make_slot(api_client, time="18:00")
    already = make_post(api_client, scheduled_at="2026-12-01T21:00:00Z")
    posted = make_post(api_client)
    change_status(api_client, posted["id"], "posted")
    draft = make_post(api_client, notes="rascunho")
    candidate = make_post(api_client)
    plan = preview(api_client, **{"from": "2026-12-01T00:00:00Z"})
    assert [(item["post_id"], item["scheduled_at"]) for item in plan["assignments"]] == [
        (draft["id"], "2026-12-02T21:00:00Z"),  # Dec 1 is taken by `already`
        (candidate["id"], "2026-12-03T21:00:00Z"),
    ]
    assert already["id"] not in plan["unassigned"] and posted["id"] not in plan["unassigned"]


def test_preview_with_explicit_post_ids_keeps_the_given_order(api_client):
    slot = make_slot(api_client, time="18:00")
    older, newer = make_post(api_client), make_post(api_client)
    scheduled = make_post(api_client, scheduled_at="2026-12-20T21:00:00Z")
    plan = preview(api_client, post_ids=[newer["id"], older["id"], newer["id"], scheduled["id"], "ghost"], **{"from": "2026-12-01T00:00:00Z"})
    assert [(item["post_id"], item["slot_id"]) for item in plan["assignments"]] == [(newer["id"], slot["id"]), (older["id"], slot["id"])]
    assert plan["assignments"][0]["scheduled_at"] == "2026-12-01T21:00:00Z"
    assert sorted(plan["unassigned"]) == sorted([scheduled["id"], "ghost"])


def test_preview_respects_slot_format_and_platforms(api_client):
    long_slot = make_slot(api_client, time="10:00", format="long")
    youtube_slot = make_slot(api_client, time="11:00", format="short", platforms=["youtube_shorts"])
    open_slot = make_slot(api_client, time="12:00", format="short")
    tiktok_only = make_post(api_client, channels=[{"platform": "tiktok"}])
    default_channels = make_post(api_client)
    long_post = make_post(api_client, format="long")
    plan = preview(api_client, **{"from": "2026-12-01T00:00:00Z"})
    by_post = {item["post_id"]: item["slot_id"] for item in plan["assignments"]}
    assert by_post[tiktok_only["id"]] == open_slot["id"]
    assert by_post[default_channels["id"]] == youtube_slot["id"]
    assert by_post[long_post["id"]] == long_slot["id"]


def test_posts_without_channels_use_the_default_channels_for_platform_matching(api_client):
    restricted = make_slot(api_client, time="11:00", format="short", platforms=["youtube_shorts"])
    bare = make_post(api_client, channels=[])
    assert preview(api_client, **{"from": "2026-12-01T00:00:00Z"})["assignments"][0]["slot_id"] == restricted["id"]
    api_client.put(f"{API}/settings", json={"default_channels": {"short": ["tiktok"], "long": ["youtube"]}})
    plan = preview(api_client, **{"from": "2026-12-01T00:00:00Z"})
    assert plan == {"assignments": [], "unassigned": [bare["id"]]}


def test_preview_only_ready_reports_incomplete_posts_as_unassigned(api_client):
    make_slot(api_client, time="18:00")
    incomplete = make_post(api_client)
    ready = fill_ready(api_client, make_post(api_client))
    plan = preview(api_client, only_ready=True, **{"from": "2026-12-01T00:00:00Z"})
    assert [item["post_id"] for item in plan["assignments"]] == [ready["id"]]
    assert plan["assignments"][0]["scheduled_at"] == "2026-12-01T21:00:00Z"  # the incomplete one used no slot
    assert plan["unassigned"] == [incomplete["id"]]
    assert len(preview(api_client, **{"from": "2026-12-01T00:00:00Z"})["assignments"]) == 2


def test_preview_searches_at_most_ninety_days_ahead(api_client):
    make_slot(api_client, weekdays=[1], time="12:00")  # Mondays only
    posts = [make_post(api_client, file_name=f"v{index}.mp4") for index in range(14)]
    plan = preview(api_client, **{"from": "2026-12-01T00:00:00Z"})
    # Mondays from 2026-12-07 to 2027-02-22 inclusive; 2027-03-01 is day 90, outside the window.
    assert len(plan["assignments"]) == 12
    assert plan["assignments"][-1]["scheduled_at"] == "2027-02-22T15:00:00Z"
    assert plan["unassigned"] == [posts[12]["id"], posts[13]["id"]]


def test_preview_without_slots_leaves_everything_unassigned(api_client):
    post = make_post(api_client)
    assert preview(api_client) == {"assignments": [], "unassigned": [post["id"]]}


def test_apply_schedules_the_previewed_posts_atomically(api_client):
    slot = make_slot(api_client, time="18:00")
    first, second = make_post(api_client), make_post(api_client)
    plan = preview(api_client, **{"from": "2026-12-01T00:00:00Z"})
    response = api_client.post(f"{API}/schedule/apply", json={"assignments": plan["assignments"]})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [first["id"], second["id"]]
    assert [item["status"] for item in body["items"]] == ["scheduled", "scheduled"]
    assert [item["scheduled_at"] for item in body["items"]] == ["2026-12-01T21:00:00Z", "2026-12-02T21:00:00Z"]
    assert get_post(api_client, first["id"])["scheduled_at"] == "2026-12-01T21:00:00Z"

    occupied = api_client.get(f"{API}/slots/occurrences", params={"from": "2026-12-01T12:00:00Z", "to": "2026-12-03T12:00:00Z"}).json()
    assert [item["occupied_by"] for item in occupied] == [[first["id"]], [second["id"]]]
    assert occupied[0]["slot_id"] == slot["id"]
    assert api_client.post(f"{API}/schedule/apply", json={"assignments": []}).json() == {"items": [], "total": 0}


def test_apply_conflict_is_all_or_nothing(api_client):
    slot = make_slot(api_client, time="18:00")
    free, blocked = make_post(api_client), make_post(api_client)
    make_post(api_client, scheduled_at="2026-12-02T21:00:00Z")  # takes Dec 2
    assignments = [
        {"post_id": free["id"], "scheduled_at": "2026-12-01T21:00:00Z", "slot_id": slot["id"]},
        {"post_id": blocked["id"], "scheduled_at": "2026-12-02T21:00:00Z", "slot_id": slot["id"]},
    ]
    response = api_client.post(f"{API}/schedule/apply", json={"assignments": assignments})
    assert response.status_code == 409 and response.json() == {"detail": "slot_taken"}
    assert get_post(api_client, free["id"])["scheduled_at"] is None
    assert get_post(api_client, free["id"])["status"] == "new"


def test_apply_rejects_two_posts_for_the_same_occurrence(api_client):
    slot = make_slot(api_client, time="18:00")
    one, two = make_post(api_client), make_post(api_client)
    at = "2026-12-01T21:00:00Z"
    response = api_client.post(
        f"{API}/schedule/apply",
        json={"assignments": [{"post_id": one["id"], "scheduled_at": at, "slot_id": slot["id"]}, {"post_id": two["id"], "scheduled_at": at, "slot_id": slot["id"]}]},
    )
    assert response.status_code == 409 and response.json() == {"detail": "slot_taken"}
    assert get_post(api_client, one["id"])["scheduled_at"] is None


def test_apply_revalidates_posts_and_slots(api_client):
    slot = make_slot(api_client, time="18:00", format="long", platforms=["youtube"])
    short = make_post(api_client)
    scheduled = make_post(api_client, scheduled_at="2026-12-09T21:00:00Z")
    posted = make_post(api_client)
    change_status(api_client, posted["id"], "posted")
    long_post = make_post(api_client, format="long")
    at = "2026-12-01T21:00:00Z"

    def attempt(post_id, when=at, slot_id=slot["id"]):
        return api_client.post(f"{API}/schedule/apply", json={"assignments": [{"post_id": post_id, "scheduled_at": when, "slot_id": slot_id}]})

    for response in (
        attempt(short["id"]),  # format does not fit the slot
        attempt(scheduled["id"]),  # already scheduled
        attempt(posted["id"]),  # posted
        attempt("ghost"),  # unknown post
        attempt(long_post["id"], slot_id="ghost"),  # unknown slot
        attempt(long_post["id"], when="2026-12-01T21:07:00Z"),  # not an occurrence of the slot
    ):
        assert response.status_code == 409 and response.json() == {"detail": "slot_taken"}
    assert attempt(long_post["id"]).status_code == 200


def test_apply_rejects_inactive_slots_and_duplicate_posts(api_client):
    slot = make_slot(api_client, time="18:00")
    post = make_post(api_client)
    at = "2026-12-01T21:00:00Z"
    entry = {"post_id": post["id"], "scheduled_at": at, "slot_id": slot["id"]}
    assert api_client.post(f"{API}/schedule/apply", json={"assignments": [entry, entry]}).status_code == 422
    api_client.put(f"{API}/slots/{slot['id']}", json={**slot, "active": False})
    assert api_client.post(f"{API}/schedule/apply", json={"assignments": [entry]}).status_code == 409


def test_apply_validation(api_client):
    slot = make_slot(api_client)
    post = make_post(api_client)
    base = {"post_id": post["id"], "slot_id": slot["id"]}
    assert api_client.post(f"{API}/schedule/apply", json={"assignments": [{**base, "scheduled_at": "2026-12-01T21:00:00"}]}).status_code == 422
    assert api_client.post(f"{API}/schedule/apply", json={"assignments": [{**base}]}).status_code == 422
    assert api_client.post(f"{API}/schedule/apply", json={}).status_code == 422


def test_apply_accepts_offsets_and_stores_utc(api_client):
    slot = make_slot(api_client, time="18:00")
    post = make_post(api_client)
    response = api_client.post(
        f"{API}/schedule/apply",
        json={"assignments": [{"post_id": post["id"], "scheduled_at": "2026-12-01T18:00:00-03:00", "slot_id": slot["id"]}]},
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["scheduled_at"] == "2026-12-01T21:00:00Z"


def test_previews_are_always_applicable(api_client):
    make_slot(api_client, time="09:00", format="short")
    make_slot(api_client, time="09:00", format="short", platforms=["tiktok"])
    make_slot(api_client, time="18:00", format="any")
    make_slot(api_client, time="18:00", format="long")
    for index in range(6):
        make_post(api_client, file_name=f"s{index}.mp4")
    for index in range(3):
        make_post(api_client, format="long", file_name=f"l{index}.mp4")
    plan = preview(api_client, **{"from": "2026-12-01T00:00:00Z"})
    assert len(plan["assignments"]) == 9 and plan["unassigned"] == []
    assert api_client.post(f"{API}/schedule/apply", json={"assignments": plan["assignments"]}).status_code == 200
    assert preview(api_client, **{"from": "2026-12-01T00:00:00Z"}) == {"assignments": [], "unassigned": []}

