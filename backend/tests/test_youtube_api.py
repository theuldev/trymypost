"""HTTP tests for publishing to YouTube from the organizer: the three routes, the ``youtube``
block of every post, the settings, and what is checked (and in which order) before queueing.

The login state and the worker are stubs injected as FastAPI dependencies, so nothing here needs
a Google account, a network or the real runtime; the database is a copy of a prebuilt schema.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

API = "/api/v1/organizer"
SECRET_SESSION = "https://upload.googleapis.com/upload/youtube/v3/videos?upload_id=SECRET-SESSION-ID"
UTC = timezone.utc


# --------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def schema_template(tmp_path_factory):
    """A SQLite file with the full schema, built once; each test starts from a copy."""
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from trymypost_ai.infrastructure.db import models  # noqa: F401
    from trymypost_ai.infrastructure.db.session import Base

    template = tmp_path_factory.mktemp("youtube-api-schema") / "template.db"

    async def create_schema():
        engine = create_async_engine(f"sqlite+aiosqlite:///{template.as_posix()}", poolclass=NullPool)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(create_schema())
    return template


class StubRuntime:
    """What the routes use of ``YoutubeRuntime``: only the login state."""

    def __init__(self) -> None:
        self.state = "connected"
        self.broken = False

    async def connection_state(self, db) -> str:
        if self.broken:
            raise RuntimeError("the vault is down")
        return self.state


class StubEngine:
    def __init__(self) -> None:
        self.wakes = 0

    def wake(self) -> None:
        self.wakes += 1


@pytest.fixture
def api(test_db_path, schema_template):
    import asyncio
    import shutil

    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from trymypost_ai.application.organizer.youtube_engine import get_youtube_engine
    from trymypost_ai.application.organizer.youtube_runtime import get_youtube_runtime
    from trymypost_ai.infrastructure.db.session import get_db
    from trymypost_ai.transport.http.app import app

    shutil.copyfile(schema_template, test_db_path)
    engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}", poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    runtime, worker = StubRuntime(), StubEngine()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    from trymypost_ai.transport.http import auth_routes

    auth_routes._login_limiter._hits.clear()
    auth_routes._register_limiter._hits.clear()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_youtube_runtime] = lambda: runtime
    app.dependency_overrides[get_youtube_engine] = lambda: worker
    try:
        client = TestClient(app)
        registered = client.post(
            "/api/v1/auth/register", json={"email": "owner@example.com", "password": "correct-horse-battery"}
        )
        assert registered.status_code == 201, registered.text
        client.headers["Authorization"] = f"Bearer {registered.json()['access_token']}"
        yield SimpleNamespace(
            client=client, runtime=runtime, worker=worker, db=test_db_path, user_id=registered.json()["user"]["id"]
        )
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


# --------------------------------------------------------------------------- helpers


def run_sql(database, statement: str, parameters=()):
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute(statement, parameters).fetchall()
        connection.commit()
    return rows


def make_post(client, **overrides) -> dict:
    response = client.post(f"{API}/posts", json={"format": "short", "file_name": "video.mp4", **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def fill(client, post_id: str, platform: str = "youtube_shorts", **fields) -> dict:
    response = client.put(f"{API}/posts/{post_id}/channels/{platform}", json=fields)
    assert response.status_code == 200, response.text
    return response.json()


def get_post(client, post_id: str) -> dict:
    response = client.get(f"{API}/posts/{post_id}")
    assert response.status_code == 200, response.text
    return response.json()


def drive_video(
    api,
    post_id: str = "drive-1",
    *,
    format: str = "short",
    size_bytes: int | None = 5_000_000,
    sync_state: str = "ok",
    text: bool = True,
    **channel,
) -> dict:
    """A Drive-linked post (as the sync would create it); its YouTube channel gets a title and a
    description unless ``text=False``."""
    run_sql(
        api.db,
        "INSERT INTO content_posts (id, format, status, drive_file_id, file_name, sync_state, notes, "
        "mime_type, duration_ms, size_bytes, created_at, updated_at, user_id) "
        "VALUES (?, ?, 'new', ?, 'drive.mp4', ?, '', 'video/mp4', 60000, ?, "
        "'2026-12-01 10:00:00.000000', '2026-12-01 10:00:00.000000', ?)",
        (post_id, format, f"file-{post_id}", sync_state, size_bytes, api.user_id),
    )
    platforms = ["tiktok", "instagram_reels", "youtube_shorts"] if format == "short" else ["youtube"]
    for platform in platforms:
        run_sql(
            api.db,
            "INSERT INTO content_post_channels (post_id, platform, description, hashtags, status, user_id) "
            "VALUES (?, ?, '', '[]', 'pending', ?)",
            (post_id, platform, api.user_id),
        )
    youtube = "youtube_shorts" if format == "short" else "youtube"
    if text:
        fields = {"title": "Titulo", "description": "Descricao", "hashtags": ["tag"], **channel}
        fill(api.client, post_id, youtube, **fields)
    elif channel:
        fill(api.client, post_id, youtube, **channel)
    return get_post(api.client, post_id)


def add_job(api, post_id: str = "drive-1", platform: str = "youtube_shorts", state: str = "queued", **columns):
    values = {
        "id": f"job-{post_id}-{platform}",
        "post_id": post_id,
        "platform": platform,
        "state": state,
        "privacy": "public",
        "publish_at": None,
        "attempts": 0,
        "last_error": None,
        "next_attempt_at": None,
        "session_uri": None,
        "bytes_sent": 0,
        "bytes_total": None,
        "video_id": None,
        "created_at": "2026-12-01 10:00:00.000000",
        "updated_at": "2026-12-01 10:00:00.000000",
        "user_id": api.user_id,
        **columns,
    }
    run_sql(
        api.db,
        f"INSERT INTO youtube_upload_jobs ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
        tuple(values.values()),
    )
    return values["id"]


def jobs(api) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(api.db)) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM youtube_upload_jobs ORDER BY id")]


def url(post_id: str, action: str, platform: str = "youtube_shorts") -> str:
    return f"{API}/posts/{post_id}/channels/{platform}/youtube/{action}"


def publish(api, post_id: str = "drive-1", platform: str = "youtube_shorts", **body):
    return api.client.post(url(post_id, "publish", platform), json={"mode": "now", **body})


def detail(response) -> str:
    return response.json()["detail"]


def in_a_day() -> str:
    """Tomorrow, to the second (the API answers with milliseconds at most)."""
    return (datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)).isoformat().replace("+00:00", "Z")


NEUTRAL_BLOCK = {
    "platform": "youtube_shorts",
    "connection": "connected",
    "status": None,
    "error": None,
    "bytes_sent": 0,
    "bytes_total": None,
    "video_id": None,
    "video_url": None,
    "privacy": None,
    "publish_at": None,
    "eligible": True,
    "ineligible_reason": None,
}


# --------------------------------------------------------------------------- the youtube block


def test_a_fresh_drive_post_has_a_neutral_block_and_is_eligible_once_it_has_text(api):
    bare = drive_video(api, text=False)
    assert bare["youtube"] == {**NEUTRAL_BLOCK, "eligible": False, "ineligible_reason": "youtube_title_required"}

    ready_post = drive_video(api, "drive-2")
    assert ready_post["youtube"] == NEUTRAL_BLOCK


def test_a_manual_post_has_no_file_and_a_long_video_has_the_youtube_channel(api):
    manual = make_post(api.client)
    assert manual["youtube"] == {**NEUTRAL_BLOCK, "eligible": False, "ineligible_reason": "youtube_no_file"}
    long_video = drive_video(api, "drive-long", format="long")
    assert long_video["youtube"] == {**NEUTRAL_BLOCK, "platform": "youtube"}


def test_a_post_without_its_youtube_channel_has_no_platform(api):
    post = drive_video(api)
    removed = api.client.delete(f"{API}/posts/{post['id']}/channels/youtube_shorts").json()

    assert removed["youtube"] == {
        **NEUTRAL_BLOCK,
        "platform": None,
        "eligible": False,
        "ineligible_reason": "youtube_invalid_platform",
    }


def test_the_block_reports_the_login_but_eligibility_ignores_it(api):
    post = drive_video(api)
    for state in ("connected", "needs_reconnect", "not_connected"):
        api.runtime.state = state
        block = get_post(api.client, post["id"])["youtube"]
        assert (block["connection"], block["eligible"], block["ineligible_reason"]) == (state, True, None)


def test_a_login_lookup_that_breaks_never_breaks_the_response(api):
    post = drive_video(api)
    api.runtime.broken = True

    response = api.client.get(f"{API}/posts/{post['id']}")

    assert response.status_code == 200
    assert response.json()["youtube"]["connection"] == "not_connected"


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        ({"title": "t" * 101}, "youtube_title_too_long"),
        ({"title": ""}, "youtube_title_required"),
        ({"description": "x" * 6000}, "youtube_description_too_long"),
        ({"description": "a <b> c"}, "youtube_invalid_characters"),
    ],
)
def test_eligibility_runs_the_same_validation_as_a_publish_request(api, edit, reason):
    post = drive_video(api)
    fill(api.client, post["id"], **edit)

    block = get_post(api.client, post["id"])["youtube"]
    assert (block["eligible"], block["ineligible_reason"]) == (False, reason)
    refused = publish(api, post["id"])
    assert (refused.status_code, detail(refused)) == (422, reason)


def test_a_file_over_two_gibibytes_or_gone_is_not_eligible(api):
    huge = drive_video(api, "huge", size_bytes=2 * 1024**3 + 1)
    missing = drive_video(api, "gone", sync_state="missing")
    detached = drive_video(api, "free", sync_state="detached")

    assert huge["youtube"]["ineligible_reason"] == "youtube_file_too_large"
    assert missing["youtube"]["ineligible_reason"] == "youtube_no_file"
    assert detached["youtube"]["ineligible_reason"] == "youtube_no_file"
    unknown_size = drive_video(api, "nosize", size_bytes=None)
    assert unknown_size["youtube"]["eligible"] is True


ROUTES_THAT_RETURN_A_POST = {
    "create": lambda api, post: api.client.post(f"{API}/posts", json={"format": "short", "file_name": "x.mp4"}),
    "get": lambda api, post: api.client.get(f"{API}/posts/{post['id']}"),
    "patch": lambda api, post: api.client.patch(f"{API}/posts/{post['id']}", json={"notes": "n"}),
    "status": lambda api, post: api.client.patch(f"{API}/posts/{post['id']}/status", json={"status": "draft"}),
    "put_channel": lambda api, post: api.client.put(
        f"{API}/posts/{post['id']}/channels/youtube_shorts", json={"description": "d"}
    ),
    "channel_status": lambda api, post: api.client.patch(
        f"{API}/posts/{post['id']}/channels/youtube_shorts/status", json={"status": "pending"}
    ),
    "delete_channel": lambda api, post: api.client.delete(f"{API}/posts/{post['id']}/channels/tiktok"),
    "publish": lambda api, post: api.client.post(url(post["id"], "publish"), json={"mode": "now"}),
    "cancel": lambda api, post: api.client.post(url(post["id"], "cancel")),
}


@pytest.mark.parametrize("route", sorted(ROUTES_THAT_RETURN_A_POST))
def test_every_route_that_returns_a_post_carries_the_youtube_block_with_the_login_state(api, route):
    post = drive_video(api)
    api.runtime.state = "needs_reconnect" if route != "publish" else "connected"

    response = ROUTES_THAT_RETURN_A_POST[route](api, post)

    assert response.status_code in (200, 201, 202), response.text
    block = response.json()["youtube"]
    assert set(block) == set(NEUTRAL_BLOCK)
    assert block["connection"] == api.runtime.state


def test_the_list_decorates_each_post_with_its_own_job_in_one_page(api):
    first = drive_video(api, "drive-1")
    second = drive_video(api, "drive-2")
    add_job(api, "drive-2", state="uploading", bytes_sent=300, bytes_total=1000)

    items = {item["id"]: item for item in api.client.get(f"{API}/posts").json()["items"]}

    assert items[first["id"]]["youtube"]["status"] is None
    shown = items[second["id"]]["youtube"]
    assert (shown["status"], shown["bytes_sent"], shown["bytes_total"]) == ("uploading", 300, 1000)


def test_schedule_apply_also_carries_the_block(api):
    post = drive_video(api)
    api.client.post(
        f"{API}/slots",
        json={"weekdays": [1, 2, 3, 4, 5, 6, 7], "time": "18:00", "format": "any", "platforms": [], "timezone": "UTC"},
    )
    plan = api.client.post(f"{API}/schedule/preview", json={"post_ids": [post["id"]]}).json()
    applied = api.client.post(f"{API}/schedule/apply", json={"assignments": plan["assignments"]})

    assert applied.status_code == 200
    assert applied.json()["items"][0]["youtube"]["connection"] == "connected"


@pytest.mark.parametrize(
    ("columns", "expected"),
    [
        (
            {"state": "queued"},
            {"status": "queued", "error": None, "privacy": "public"},
        ),
        (
            {"state": "queued", "last_error": "youtube_quota_exceeded", "next_attempt_at": "2026-12-02 08:00:00.000000"},
            {"status": "queued", "error": "youtube_quota_exceeded"},
        ),
        (
            {"state": "uploading", "last_error": "youtube_unavailable", "bytes_sent": 5, "bytes_total": 10},
            {"status": "uploading", "error": None, "bytes_sent": 5, "bytes_total": 10},
        ),
        (
            {"state": "failed", "last_error": "youtube_rejected"},
            {"status": "failed", "error": "youtube_rejected"},
        ),
        (
            {"state": "failed", "last_error": "youtube_title_required"},
            {"status": "failed", "error": "youtube_title_required"},
        ),
        (
            {"state": "failed", "last_error": "some provider text or a path C:/secret"},
            {"status": "failed", "error": "operation_failed"},
        ),
        (
            {"state": "unknown", "last_error": "youtube_outcome_unknown"},
            {"status": "unknown", "error": "youtube_outcome_unknown"},
        ),
        (
            {"state": "bogus", "last_error": "youtube_rejected"},
            {"status": None, "error": None},
        ),
        (
            {"state": "queued", "privacy": "friends"},
            {"status": "queued", "privacy": None},
        ),
        (
            {"state": "queued", "publish_at": "2026-12-25 21:30:00.000000", "privacy": "private"},
            {"status": "queued", "publish_at": "2026-12-25T21:30:00Z", "privacy": "private"},
        ),
    ],
)
def test_the_block_maps_the_job_row_to_short_values(api, columns, expected):
    post = drive_video(api)
    add_job(api, post["id"], **columns)

    block = get_post(api.client, post["id"])["youtube"]

    assert {key: block[key] for key in expected} == expected
    assert block["eligible"] is True and block["video_id"] is None and block["video_url"] is None


def test_a_published_job_shows_the_video_and_is_no_longer_eligible_even_after_undoing_posted(api):
    post = drive_video(api)
    add_job(api, post["id"], state="published", video_id="AbCdEfGhIjK", bytes_sent=10, bytes_total=10, privacy="unlisted")

    block = get_post(api.client, post["id"])["youtube"]

    assert block["status"] == "published" and block["error"] is None
    assert block["video_id"] == "AbCdEfGhIjK"
    assert block["video_url"] == "https://www.youtube.com/watch?v=AbCdEfGhIjK"
    assert (block["eligible"], block["ineligible_reason"]) == (False, "youtube_already_published")
    assert block["privacy"] == "unlisted"


def test_a_video_id_that_is_not_an_id_is_never_turned_into_a_link(api):
    post = drive_video(api)
    add_job(api, post["id"], state="published", video_id="x?y=1&z=http://evil")

    block = get_post(api.client, post["id"])["youtube"]

    assert (block["video_id"], block["video_url"]) == (None, None)


def test_no_response_ever_carries_the_session_uri(api):
    post = drive_video(api)
    add_job(api, post["id"], state="unknown", last_error="youtube_outcome_unknown", session_uri=SECRET_SESSION)

    bodies = [
        api.client.get(f"{API}/posts/{post['id']}").text,
        api.client.get(f"{API}/posts").text,
        api.client.post(url(post["id"], "retry")).text,  # queued again, session kept in the row
        api.client.post(url(post["id"], "publish"), json={"mode": "now"}).text,  # already queued: 200
        api.client.post(url(post["id"], "cancel")).text,
        api.client.post(url(post["id"], "cancel")).text,
    ]
    assert all(SECRET_SESSION not in body and "SECRET-SESSION" not in body and "upload_id" not in body for body in bodies)


# --------------------------------------------------------------------------- publish: success


def test_publish_now_queues_the_upload_and_wakes_the_worker(api):
    post = drive_video(api)

    response = publish(api, post["id"])

    assert response.status_code == 202
    block = response.json()["youtube"]
    assert (block["status"], block["privacy"], block["publish_at"], block["error"]) == ("queued", "public", None, None)
    assert block["bytes_sent"] == 0 and block["bytes_total"] is None
    assert api.worker.wakes == 1
    [job] = jobs(api)
    assert (job["post_id"], job["platform"], job["state"], job["privacy"], job["attempts"]) == (
        post["id"], "youtube_shorts", "queued", "public", 0
    )
    assert job["video_id"] is None and job["session_uri"] is None and job["publish_at"] is None
    assert get_post(api.client, post["id"])["youtube"]["status"] == "queued"
    # publishing does not mark the channel posted: that happens when the upload finishes
    assert get_post(api.client, post["id"])["channels"][-1]["status"] == "pending"


@pytest.mark.parametrize("privacy", ["public", "unlisted", "private"])
def test_each_privacy_is_kept(api, privacy):
    post = drive_video(api)

    response = publish(api, post["id"], privacy=privacy)

    assert response.status_code == 202 and response.json()["youtube"]["privacy"] == privacy


def test_the_default_privacy_is_public(api):
    post = drive_video(api)
    assert api.client.post(url(post["id"], "publish"), json={"mode": "now"}).json()["youtube"]["privacy"] == "public"


def test_publishing_a_long_video_uses_the_youtube_channel(api):
    post = drive_video(api, "drive-long", format="long")

    response = api.client.post(url(post["id"], "publish", "youtube"), json={"mode": "now"})

    assert response.status_code == 202 and response.json()["youtube"]["platform"] == "youtube"
    assert jobs(api)[0]["platform"] == "youtube"


def test_a_repeated_request_is_a_no_op_with_status_200(api):
    post = drive_video(api)
    first = publish(api, post["id"], privacy="unlisted")
    again = publish(api, post["id"], privacy="private")  # a different body changes nothing

    assert (first.status_code, again.status_code) == (202, 200)
    assert again.json()["youtube"]["privacy"] == "unlisted" and again.json()["youtube"]["status"] == "queued"
    assert len(jobs(api)) == 1 and api.worker.wakes == 1


def test_a_repeated_request_during_the_upload_is_a_no_op_even_if_the_login_is_gone(api):
    post = drive_video(api)
    add_job(api, post["id"], state="uploading", bytes_sent=100, bytes_total=1000)
    api.runtime.state = "not_connected"

    response = publish(api, post["id"])

    assert response.status_code == 200 and response.json()["youtube"]["status"] == "uploading"
    assert api.worker.wakes == 0 and jobs(api)[0]["state"] == "uploading"


# --------------------------------------------------------------------------- publish: scheduling


def test_schedule_uploads_private_and_publishes_at_the_channels_time(api):
    when = in_a_day()
    post = drive_video(api, scheduled_at=when)

    response = publish(api, post["id"], mode="schedule", privacy="public")

    assert response.status_code == 202
    block = response.json()["youtube"]
    assert (block["status"], block["privacy"], block["publish_at"]) == ("queued", "private", when)
    [job] = jobs(api)
    assert job["privacy"] == "private" and job["publish_at"] is not None


def test_schedule_falls_back_to_the_posts_own_schedule_and_the_channels_overrides_it(api):
    post = drive_video(api)
    api.client.patch(f"{API}/posts/{post['id']}", json={"scheduled_at": "2030-01-01T10:00:00Z"})

    fallback = publish(api, post["id"], mode="schedule")
    assert fallback.json()["youtube"]["publish_at"] == "2030-01-01T10:00:00Z"
    api.client.post(url(post["id"], "cancel"))
    fill(api.client, post["id"], scheduled_at="2030-02-02T09:00:00Z")

    own = publish(api, post["id"], mode="schedule")
    assert own.json()["youtube"]["publish_at"] == "2030-02-02T09:00:00Z"


# --------------------------------------------------------------------------- publish: refusals


def test_a_missing_post_is_404(api):
    refused = publish(api, "nope")
    assert (refused.status_code, detail(refused)) == (404, "post_not_found")


def test_a_platform_that_is_not_youtube_is_422_before_anything_else_about_the_channel(api):
    post = drive_video(api)
    refused = publish(api, post["id"], platform="tiktok")
    assert (refused.status_code, detail(refused)) == (422, "youtube_invalid_platform")
    long_video = drive_video(api, "drive-long", format="long")
    assert detail(publish(api, long_video["id"], platform="tiktok")) == "youtube_invalid_platform"
    assert jobs(api) == [] and api.worker.wakes == 0


def test_a_channel_the_post_does_not_have_is_404(api):
    post = drive_video(api)
    refused = publish(api, post["id"], platform="youtube")  # a short has youtube_shorts, not youtube
    assert (refused.status_code, detail(refused)) == (404, "channel_not_found")
    api.client.delete(f"{API}/posts/{post['id']}/channels/youtube_shorts")
    assert detail(publish(api, post["id"])) == "channel_not_found"


@pytest.mark.parametrize(
    ("state", "code"),
    [("not_connected", "youtube_not_connected"), ("needs_reconnect", "youtube_needs_reconnect")],
)
def test_without_a_usable_login_publishing_is_409(api, state, code):
    post = drive_video(api)
    api.runtime.state = state

    refused = publish(api, post["id"])

    assert (refused.status_code, detail(refused)) == (409, code)
    assert jobs(api) == [] and api.worker.wakes == 0


def test_the_login_is_checked_before_the_text(api):
    post = drive_video(api, text=False)  # no title either
    api.runtime.state = "not_connected"
    assert detail(publish(api, post["id"])) == "youtube_not_connected"


REFUSALS = [
    ("no file", lambda api: make_post(api.client), {}, "youtube_no_file"),
    ("file gone", lambda api: drive_video(api, sync_state="missing"), {}, "youtube_no_file"),
    ("too large", lambda api: drive_video(api, size_bytes=2 * 1024**3 + 1), {}, "youtube_file_too_large"),
    ("no title", lambda api: drive_video(api, text=False), {}, "youtube_title_required"),
    ("long title", lambda api: drive_video(api, title="t" * 101), {}, "youtube_title_too_long"),
    ("long description", lambda api: drive_video(api, description="d" * 5001), {}, "youtube_description_too_long"),
    ("brackets", lambda api: drive_video(api, title="a < b"), {}, "youtube_invalid_characters"),
    ("no schedule", lambda api: drive_video(api), {"mode": "schedule"}, "youtube_schedule_required"),
    (
        "schedule in the past",
        lambda api: drive_video(api, scheduled_at=(datetime.now(UTC) + timedelta(minutes=1)).isoformat()),
        {"mode": "schedule"},
        "youtube_schedule_in_past",
    ),
    (
        "schedule far in the past",
        lambda api: drive_video(api, scheduled_at="2020-01-01T00:00:00Z"),
        {"mode": "schedule"},
        "youtube_schedule_in_past",
    ),
]


@pytest.mark.parametrize(("name", "setup", "body", "code"), REFUSALS, ids=[case[0] for case in REFUSALS])
def test_every_refusal_is_a_422_with_its_code_and_nothing_is_queued(api, name, setup, body, code):
    post = setup(api)

    refused = publish(api, post["id"], **body)

    assert (refused.status_code, detail(refused)) == (422, code)
    assert jobs(api) == [] and api.worker.wakes == 0


def test_the_refusals_come_in_the_documented_order(api):
    """Each fix reveals the next refusal: file, size, title, title length, description, brackets,
    schedule."""
    post = make_post(api.client)  # manual: no file
    fill(api.client, post["id"], title="<" + "t" * 100, description="<" + "d" * 5001, scheduled_at="2020-01-01T00:00:00Z")
    run_sql(api.db, "UPDATE content_posts SET size_bytes=?, drive_file_id=NULL WHERE id=?", (2 * 1024**3 + 1, post["id"]))

    def code() -> str:
        return detail(publish(api, post["id"], mode="schedule"))

    assert code() == "youtube_no_file"
    run_sql(api.db, "UPDATE content_posts SET drive_file_id='file-x' WHERE id=?", (post["id"],))
    assert code() == "youtube_file_too_large"
    run_sql(api.db, "UPDATE content_posts SET size_bytes=100 WHERE id=?", (post["id"],))
    run_sql(api.db, "UPDATE content_post_channels SET title='' WHERE post_id=?", (post["id"],))
    assert code() == "youtube_title_required"
    run_sql(api.db, "UPDATE content_post_channels SET title=? WHERE post_id=?", ("<" + "t" * 100, post["id"]))
    assert code() == "youtube_title_too_long"
    run_sql(api.db, "UPDATE content_post_channels SET title='<ok' WHERE post_id=?", (post["id"],))
    assert code() == "youtube_description_too_long"
    run_sql(api.db, "UPDATE content_post_channels SET description='<x' WHERE post_id=?", (post["id"],))
    assert code() == "youtube_invalid_characters"
    run_sql(api.db, "UPDATE content_post_channels SET title='ok', description='ok' WHERE post_id=?", (post["id"],))
    assert code() == "youtube_schedule_in_past"
    run_sql(api.db, "UPDATE content_post_channels SET scheduled_at=NULL WHERE post_id=?", (post["id"],))
    assert code() == "youtube_schedule_required"
    assert publish(api, post["id"]).status_code == 202  # mode now needs no schedule


def test_the_shorts_tag_setting_decides_whether_a_long_description_fits(api):
    post = drive_video(api, description="d" * 4992)  # 4992 bytes + "\n\n#tag #Shorts" is over 5000
    assert detail(publish(api, post["id"])) == "youtube_description_too_long"

    settings = api.client.get(f"{API}/settings").json()
    api.client.put(f"{API}/settings", json={**settings, "youtube_add_shorts_tag": False})

    assert publish(api, post["id"]).status_code == 202


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"privacy": "public"},
        {"mode": "later"},
        {"mode": "now", "privacy": "friends"},
        {"mode": "now", "privacy": None},
        {"mode": "now", "extra": 1},
        {"mode": 1},
    ],
)
def test_a_malformed_body_is_a_validation_error(api, body):
    post = drive_video(api)
    assert api.client.post(url(post["id"], "publish"), json=body).status_code == 422
    assert jobs(api) == []


def test_a_published_video_is_never_published_again_even_without_a_login(api):
    post = drive_video(api)
    add_job(api, post["id"], state="published", video_id="AbCdEfGhIjK")
    api.runtime.state = "not_connected"

    refused = publish(api, post["id"])

    assert (refused.status_code, detail(refused)) == (409, "youtube_already_published")
    assert [job["video_id"] for job in jobs(api)] == ["AbCdEfGhIjK"] and api.worker.wakes == 0


def test_a_job_with_a_video_id_is_never_reused_whatever_its_state(api):
    post = drive_video(api)
    add_job(api, post["id"], state="failed", video_id="AbCdEfGhIjK")

    assert detail(publish(api, post["id"])) == "youtube_already_published"
    assert detail(api.client.post(url(post["id"], "retry"))) == "youtube_already_published"


# --------------------------------------------------------------------------- publish: reusing a job


def test_a_failed_job_is_reused_with_everything_reset(api):
    post = drive_video(api)
    job_id = add_job(
        api, post["id"], state="failed", attempts=3, last_error="youtube_rejected", bytes_sent=500,
        bytes_total=1000, session_uri=SECRET_SESSION, next_attempt_at="2026-12-02 08:00:00.000000",
    )

    response = publish(api, post["id"], privacy="unlisted")

    assert response.status_code == 202
    [job] = jobs(api)
    assert (job["id"], job["state"], job["attempts"], job["last_error"], job["next_attempt_at"]) == (
        job_id, "queued", 0, None, None
    )
    assert (job["session_uri"], job["bytes_sent"], job["bytes_total"], job["privacy"]) == (None, 0, None, "unlisted")
    assert api.worker.wakes == 1


def test_an_unknown_job_keeps_its_session_so_the_outcome_can_be_resolved(api):
    post = drive_video(api)
    add_job(
        api, post["id"], state="unknown", attempts=1, last_error="youtube_outcome_unknown",
        bytes_sent=1000, bytes_total=1000, session_uri=SECRET_SESSION,
    )

    response = publish(api, post["id"])

    assert response.status_code == 202
    [job] = jobs(api)
    assert (job["state"], job["attempts"], job["last_error"]) == ("queued", 0, None)
    assert (job["session_uri"], job["bytes_sent"], job["bytes_total"]) == (SECRET_SESSION, 1000, 1000)


# --------------------------------------------------------------------------- cancel


@pytest.mark.parametrize("state", ["queued", "failed"])
def test_a_queued_or_failed_upload_can_be_cancelled(api, state):
    post = drive_video(api)
    add_job(api, post["id"], state=state, last_error="youtube_rejected" if state == "failed" else None)

    response = api.client.post(url(post["id"], "cancel"))

    assert response.status_code == 200
    assert response.json()["youtube"]["status"] is None and jobs(api) == []


@pytest.mark.parametrize("state", ["uploading", "unknown", "published"])
def test_an_upload_that_may_exist_on_youtube_cannot_be_cancelled(api, state):
    post = drive_video(api)
    add_job(api, post["id"], state=state, video_id="AbCdEfGhIjK" if state == "published" else None)

    refused = api.client.post(url(post["id"], "cancel"))

    assert (refused.status_code, detail(refused)) == (409, "youtube_cannot_cancel")
    assert [job["state"] for job in jobs(api)] == [state]


def test_a_job_with_a_video_id_survives_a_cancel_whatever_its_state(api):
    post = drive_video(api)
    add_job(api, post["id"], state="queued", video_id="AbCdEfGhIjK")

    assert api.client.post(url(post["id"], "cancel")).status_code == 409
    assert len(jobs(api)) == 1


def test_cancelling_twice_or_with_nothing_queued_changes_nothing(api):
    post = drive_video(api)
    add_job(api, post["id"], state="queued")

    assert api.client.post(url(post["id"], "cancel")).status_code == 200
    again = api.client.post(url(post["id"], "cancel"))

    assert again.status_code == 200 and again.json()["youtube"]["status"] is None


def test_cancel_errors(api):
    post = drive_video(api)
    assert api.client.post(url("nope", "cancel")).status_code == 404
    refused = api.client.post(url(post["id"], "cancel", "tiktok"))
    assert (refused.status_code, detail(refused)) == (422, "youtube_invalid_platform")


def test_a_cancelled_upload_can_be_queued_again(api):
    post = drive_video(api)
    assert publish(api, post["id"]).status_code == 202
    api.client.post(url(post["id"], "cancel"))

    assert publish(api, post["id"]).status_code == 202
    assert len(jobs(api)) == 1


# --------------------------------------------------------------------------- retry


def test_a_failed_upload_is_retried_from_scratch(api):
    post = drive_video(api)
    add_job(api, post["id"], state="failed", attempts=3, last_error="youtube_unavailable", session_uri=SECRET_SESSION, bytes_sent=5)

    response = api.client.post(url(post["id"], "retry"))

    assert response.status_code == 202 and response.json()["youtube"]["status"] == "queued"
    [job] = jobs(api)
    assert (job["state"], job["attempts"], job["last_error"], job["session_uri"], job["bytes_sent"]) == (
        "queued", 0, None, None, 0
    )
    assert api.worker.wakes == 1


def test_an_unknown_upload_is_retried_through_its_session(api):
    post = drive_video(api)
    add_job(api, post["id"], state="unknown", last_error="youtube_outcome_unknown", session_uri=SECRET_SESSION,
            bytes_sent=1000, bytes_total=1000)

    response = api.client.post(url(post["id"], "retry"))

    assert response.status_code == 202
    [job] = jobs(api)
    assert (job["state"], job["last_error"], job["session_uri"], job["bytes_sent"]) == ("queued", None, SECRET_SESSION, 1000)


def test_a_retry_keeps_what_was_asked_the_first_time(api):
    when = datetime.now(UTC) + timedelta(days=2)
    post = drive_video(api)
    add_job(api, post["id"], state="failed", privacy="private", publish_at=when.strftime("%Y-%m-%d %H:%M:%S.000000"))

    block = api.client.post(url(post["id"], "retry")).json()["youtube"]

    assert block["privacy"] == "private" and block["publish_at"] is not None


@pytest.mark.parametrize("state", ["queued", "uploading"])
def test_retrying_an_upload_that_is_already_running_is_a_no_op(api, state):
    post = drive_video(api)
    add_job(api, post["id"], state=state)

    response = api.client.post(url(post["id"], "retry"))

    assert response.status_code == 200 and response.json()["youtube"]["status"] == state
    assert api.worker.wakes == 0


def test_retry_refusals(api):
    post = drive_video(api)

    nothing = api.client.post(url(post["id"], "retry"))
    assert (nothing.status_code, detail(nothing)) == (409, "youtube_cannot_retry")
    assert api.client.post(url("nope", "retry")).status_code == 404
    assert detail(api.client.post(url(post["id"], "retry", "tiktok"))) == "youtube_invalid_platform"
    assert detail(api.client.post(url(post["id"], "retry", "youtube"))) == "channel_not_found"

    add_job(api, post["id"], state="published", video_id="AbCdEfGhIjK")
    assert detail(api.client.post(url(post["id"], "retry"))) == "youtube_already_published"


@pytest.mark.parametrize(
    ("state", "code"),
    [("not_connected", "youtube_not_connected"), ("needs_reconnect", "youtube_needs_reconnect")],
)
def test_retry_needs_a_usable_login(api, state, code):
    post = drive_video(api)
    add_job(api, post["id"], state="failed")
    api.runtime.state = state

    refused = api.client.post(url(post["id"], "retry"))

    assert (refused.status_code, detail(refused)) == (409, code)
    assert jobs(api)[0]["state"] == "failed"


def test_retry_checks_the_text_and_a_schedule_that_has_passed(api):
    post = drive_video(api)
    add_job(api, post["id"], state="failed")
    fill(api.client, post["id"], title="")
    assert detail(api.client.post(url(post["id"], "retry"))) == "youtube_title_required"
    fill(api.client, post["id"], title="Titulo")
    run_sql(api.db, "UPDATE youtube_upload_jobs SET publish_at='2020-01-01 00:00:00.000000'")

    refused = api.client.post(url(post["id"], "retry"))

    assert (refused.status_code, detail(refused)) == (422, "youtube_schedule_in_past")
    assert jobs(api)[0]["state"] == "failed"


# --------------------------------------------------------------------------- settings


def test_the_youtube_settings_default_round_trip_and_are_replaced_by_a_put(api):
    defaults = api.client.get(f"{API}/settings").json()
    assert (defaults["youtube_category_id"], defaults["youtube_add_shorts_tag"], defaults["youtube_notify_subscribers"]) == (
        "28", True, True
    )

    changed = {**defaults, "youtube_category_id": "22", "youtube_add_shorts_tag": False, "youtube_notify_subscribers": False}
    assert api.client.put(f"{API}/settings", json=changed).json() == changed
    assert api.client.get(f"{API}/settings").json() == changed

    replaced = api.client.put(f"{API}/settings", json={"poll_interval_seconds": 120}).json()
    assert (replaced["youtube_category_id"], replaced["youtube_add_shorts_tag"], replaced["youtube_notify_subscribers"]) == (
        "28", True, True
    )  # a PUT replaces everything


def test_a_page_that_predates_the_youtube_settings_keeps_what_is_stored_when_saved_through_the_service(api):
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from trymypost_ai.application.organizer import service

    settings = api.client.get(f"{API}/settings").json()
    api.client.put(
        f"{API}/settings", json={**settings, "youtube_category_id": "24", "youtube_notify_subscribers": False}
    )
    legacy = {key: value for key, value in settings.items() if not key.startswith("youtube_")}

    async def save() -> dict:
        from trymypost_ai.infrastructure.db.tenancy import use_user

        engine = create_async_engine(f"sqlite+aiosqlite:///{api.db.as_posix()}", poolclass=NullPool)
        try:
            with use_user(api.user_id):
                async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                    return await service.save_settings(db, legacy)
        finally:
            await engine.dispose()

    saved = asyncio.run(save())

    assert (saved["youtube_category_id"], saved["youtube_notify_subscribers"]) == ("24", False)


# --------------------------------------------------------------------------- deleting a post


def test_deleting_a_post_removes_its_upload_job(api):
    post = make_post(api.client)  # a manual post can be deleted
    add_job(api, post["id"], state="failed")
    other = drive_video(api, "drive-1")
    add_job(api, other["id"], state="queued")

    assert api.client.delete(f"{API}/posts/{post['id']}").status_code == 204

    assert [job["post_id"] for job in jobs(api)] == ["drive-1"]


def test_the_openapi_schema_has_the_new_routes_and_the_block(api):
    schema = api.client.app.openapi()
    for action in ("publish", "cancel", "retry"):
        assert any(path.endswith(f"/youtube/{action}") for path in schema["paths"])
    assert "YoutubeOut" in schema["components"]["schemas"]
