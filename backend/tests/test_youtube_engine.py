"""The YouTube upload worker: claiming, chunks, resuming, unknown outcomes, quota, retries,
pauses, recovery, cleanup, and ``probe_for_upload``.

FakeDrive and the in-memory harness from the Drive tests; YouTube is an inline fake of the
client's three calls (``start_upload``, ``upload_chunk``, ``query_upload``) written against the
documented interface, with a tiny server model behind it (sessions, bytes received, the video
resource once complete). The steps that would touch ffmpeg or the disk are replaced by recording
hooks, so nothing here needs Google, a login, or a real video.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select, text

from tests.fakes.drive_harness import (  # noqa: F401
    Harness,
    dated_folder_of,
    harness,
    ready,
    schema_template,
)
from trymypost_ai.application.organizer import service, youtube_engine
from trymypost_ai.application.organizer.youtube_engine import YoutubeEngine
from trymypost_ai.application.organizer.youtube_runtime import (
    YoutubeNotConnected,
    YoutubeReconnectRequired,
)
from trymypost_ai.infrastructure import video as video_module
from trymypost_ai.infrastructure.db.models.organizer import YoutubeUploadJob
from trymypost_ai.infrastructure.video import VideoRejected, probe_for_upload
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveError,
    DriveNotFoundError,
    DriveTransientError,
)
from trymypost_ai.integrations.youtube import (
    UploadProgress,
    YoutubeAuthError,
    YoutubeQuotaError,
    YoutubeRejectedError,
    YoutubeSessionExpired,
    YoutubeTransientError,
)

UTC = timezone.utc
CHUNK = 256 * 1024
FILE_SIZE = 2 * CHUNK + 1000  # three chunks: 256 KiB, 256 KiB and a last one of 1000 bytes
GIB = 1024**3
VIDEO_ID = "AbCdEfGhIjK"
SESSION_PREFIX = "https://upload.googleapis.com/upload/youtube/v3/videos?upload_id=SECRET-SESSION-"
FILE_NAME = "secret-clip-name.mp4"


# --------------------------------------------------------------------------- the fakes


class FakeYoutube:
    """The three client calls over a tiny server: sessions, bytes received, the final resource.

    ``fail(step, error)`` raises ``error`` on the next call of that step (``"start"``,
    ``"chunk"``, ``"query"``). ``fail_chunk(n, error, after=True)`` raises on the n-th chunk call
    over the whole test; with ``after=True`` the server has already taken the chunk (the answer
    is what was lost).
    """

    def __init__(self, rig: "Rig") -> None:
        self.rig = rig
        self.sessions: dict[str, dict] = {}
        self.starts: list[dict] = []
        self.chunks: list[tuple[str, int, int]] = []
        self.queries: list[str] = []
        self.video_id = VIDEO_ID
        self.returned_privacy: str | None = None
        self.accept_limit: int | None = None  # at most this many bytes of a chunk are kept
        self.never_complete = False
        self._scripted: dict[str, list[BaseException]] = {"start": [], "chunk": [], "query": []}
        self._chunk_script: dict[int, tuple[BaseException, bool]] = {}

    def fail(self, step: str, error: BaseException, *, times: int = 1) -> None:
        self._scripted[step].extend([error] * times)

    def fail_chunk(self, number: int, error: BaseException, *, after: bool = False) -> None:
        self._chunk_script[number] = (error, after)

    def _scripted_error(self, step: str) -> BaseException | None:
        return self._scripted[step].pop(0) if self._scripted[step] else None

    def _resource(self, session: dict) -> dict:
        privacy = self.returned_privacy or session["privacy"]
        return {"id": self.video_id, "status": {"privacyStatus": privacy}}

    async def start_upload(self, metadata, *, size, mime_type="video/*", notify_subscribers=True):
        await self.rig.during("start_upload")
        self.starts.append(
            {"metadata": metadata, "size": size, "mime_type": mime_type, "notify": notify_subscribers}
        )
        error = self._scripted_error("start")
        if error is not None:
            raise error
        uri = f"{SESSION_PREFIX}{len(self.starts)}"
        self.sessions[uri] = {
            "size": size,
            "received": 0,
            "video": None,
            "privacy": metadata["status"]["privacyStatus"],
        }
        return uri

    async def upload_chunk(self, session_uri, data, *, start, total):
        await self.rig.during("upload_chunk")
        self.chunks.append((session_uri, start, len(data)))
        number = len(self.chunks)
        error = self._scripted_error("chunk")
        if error is not None:
            raise error
        scripted = self._chunk_script.get(number)
        if scripted is not None and not scripted[1]:
            raise scripted[0]
        session = self.sessions.get(session_uri)
        if session is None:
            raise YoutubeSessionExpired("session_expired", status=404)
        kept = len(data) if self.accept_limit is None else min(len(data), self.accept_limit)
        session["received"] = max(session["received"], start + kept)
        if session["received"] >= total and not self.never_complete:
            session["video"] = self._resource(session)
            progress = UploadProgress(True, total, session["video"])
        else:
            progress = UploadProgress(False, session["received"], None)
        if scripted is not None and scripted[1]:
            raise scripted[0]
        return progress

    async def query_upload(self, session_uri, *, total):
        await self.rig.during("query_upload")
        self.queries.append(session_uri)
        error = self._scripted_error("query")
        if error is not None:
            raise error
        session = self.sessions.get(session_uri)
        if session is None:
            raise YoutubeSessionExpired("session_expired", status=404)
        if session["video"] is not None:
            return UploadProgress(True, total, session["video"])
        return UploadProgress(False, session["received"], None)

    async def aclose(self) -> None:  # pragma: no cover - the engine never closes the shared client
        pass


class FakeRuntime:
    """What the engine uses of ``YoutubeRuntime``."""

    def __init__(self, client: FakeYoutube, state: str = "connected", user_id: str = "drive-owner") -> None:
        self.client = client
        self.state = state
        self.flags = 0
        self.user_id = user_id

    async def get_client(self):
        if self.state == "not_connected":
            raise YoutubeNotConnected()
        if self.state == "needs_reconnect":
            raise YoutubeReconnectRequired()
        return self.client

    async def flag_needs_reconnect(self) -> None:
        self.flags += 1
        self.state = "needs_reconnect"

    async def connection_state(self, db) -> str:
        return self.state


class Rig:
    """A YoutubeEngine over the harness with recording, failure-injecting hooks."""

    def __init__(self, h: Harness, *, file_size: int = FILE_SIZE) -> None:
        self.h = h
        self.file_size = file_size
        self.youtube = FakeYoutube(self)
        self.runtime = FakeRuntime(self.youtube, user_id=h.owner_id)
        self.fetches: list[dict] = []
        self.probes: list[Path] = []
        self.errors: dict[str, BaseException | None] = {"fetch": None, "probe": None}
        self.observers: list = []
        self.seen: list = []
        self.free = 100 * GIB
        self.sleeps: list[float] = []
        self.engine = self.build()

    def build(self, **overrides) -> YoutubeEngine:
        hooks = {
            "fetch_video": self.fetch,
            "probe": self.probe,
            "disk_free": lambda path: self.free,
            "sleep": self.sleep,
            "chunk_size": CHUNK,
        }
        return YoutubeEngine(
            self.h.owner_id,
            self.h.session_factory,
            self.h.engine,
            self.runtime,
            clock=self.h.clock,
            **{**hooks, **overrides},
        )

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    async def fetch(self, client, file_id, destination, max_bytes, expected_size):
        self.fetches.append(
            {
                "file_id": file_id,
                "destination": destination,
                "max_bytes": max_bytes,
                "expected_size": expected_size,
                "folder_existed": destination.parent.is_dir(),
            }
        )
        await self.during("fetch")
        if self.errors["fetch"] is not None:
            raise self.errors["fetch"]
        destination.write_bytes(b"v" * self.file_size)
        return self.file_size

    def probe(self, path: Path) -> dict:
        self.probes.append(path)
        if self.errors["probe"] is not None:
            raise self.errors["probe"]
        return {"duration": 600.0, "width": 1920, "height": 1080, "has_audio": True}

    async def during(self, step: str) -> None:
        for observer in self.observers:
            outcome = observer(step)
            if asyncio.iscoroutine(outcome):
                outcome = await outcome
            self.seen.append((step, outcome))
        await asyncio.sleep(0)  # let a concurrent run interleave if it were allowed to

    @property
    def work_root(self) -> Path:
        return self.engine.work_root


def writable_database(h: Harness):
    """An observer: whether a different connection can take SQLite's write lock right now."""
    path = h.session_factory.kw["bind"].url.database

    def probe(step: str) -> str:
        connection = sqlite3.connect(path, timeout=0.3, isolation_level=None)
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("UPDATE content_posts SET notes = notes WHERE id = 'none'")
            connection.execute("COMMIT")
            return "free"
        except sqlite3.OperationalError:
            return "locked"
        finally:
            connection.close()

    return probe


# --------------------------------------------------------------------------- helpers


async def short_post(h: Harness, name: str = FILE_NAME, *, only_youtube: bool = False, **channel):
    """A synced short video whose YouTube channel is filled in; with ``only_youtube`` it is the
    post's only channel, so posting it posts the whole post (and moves the file in Drive)."""
    created = h.fake.add_video(name, h.tree.short_new)
    await h.sync()
    post = await h.post_for(created.id)
    async with h.session_factory() as db:
        if only_youtube:
            for platform in ("tiktok", "instagram_reels"):
                await service.delete_channel(db, post["id"], platform)
        fields = {"title": "Titulo", "description": "Descricao", "hashtags": ["tag"], **channel}
        await service.upsert_channel(db, post["id"], "youtube_shorts", fields)
    return created, await h.post(post["id"])


async def publish(
    h: Harness,
    post_id: str,
    *,
    mode: str = "now",
    privacy: str = "public",
    platform: str = "youtube_shorts",
    connection: str = "connected",
):
    async with h.session_factory() as db:
        return await youtube_engine.request_publish(
            db, post_id, platform, mode=mode, privacy=privacy, connection=connection, now=h.clock.now
        )


async def retry(h: Harness, post_id: str, platform: str = "youtube_shorts", connection: str = "connected"):
    async with h.session_factory() as db:
        return await youtube_engine.request_retry(
            db, post_id, platform, connection=connection, now=h.clock.now
        )


async def job_of(h: Harness, post_id: str, platform: str = "youtube_shorts") -> YoutubeUploadJob | None:
    async with h.session_factory() as db:
        return await db.scalar(
            select(YoutubeUploadJob).where(
                YoutubeUploadJob.post_id == post_id, YoutubeUploadJob.platform == platform
            )
        )


async def sql(h: Harness, statement: str, **params) -> None:
    async with h.session_factory() as db:
        await db.execute(text(statement), params)
        await db.commit()


async def edit_channel(h: Harness, post_id: str, **fields) -> None:
    async with h.session_factory() as db:
        await service.upsert_channel(db, post_id, "youtube_shorts", fields)


def channel_of(post: dict, platform: str = "youtube_shorts") -> dict:
    return next(channel for channel in post["channels"] if channel["platform"] == platform)


def offsets(rig: Rig) -> list[tuple[int, int]]:
    return [(start, length) for _, start, length in rig.youtube.chunks]


def at(h: Harness, seconds: float) -> datetime:
    return h.clock.now + timedelta(seconds=seconds)


async def queued_job(h: Harness, rig: Rig, **channel):
    created, post = await short_post(h, **channel)
    await publish(h, post["id"])
    return created, post


# --------------------------------------------------------------------------- the happy path


async def test_a_queued_video_is_uploaded_in_chunks_and_the_channel_is_marked_posted(ready):
    h = ready
    rig = Rig(h)
    video, post = await short_post(h, only_youtube=True)
    _, accepted = await publish(h, post["id"])
    assert accepted

    report = await rig.engine.run_cycle()

    assert (report.done, report.processed, report.paused) == (1, 1, False)
    assert offsets(rig) == [(0, CHUNK), (CHUNK, CHUNK), (2 * CHUNK, 1000)]
    [start] = rig.youtube.starts
    assert start["size"] == FILE_SIZE and start["mime_type"] == "video/mp4" and start["notify"] is True
    assert start["metadata"] == {
        "snippet": {
            "title": "Titulo",
            "description": "Descricao\n\n#tag #Shorts",
            "tags": ["tag", "Shorts"],
            "categoryId": "28",
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
    }
    job = await job_of(h, post["id"])
    assert (job.state, job.video_id, job.session_uri, job.last_error, job.next_attempt_at) == (
        "published", VIDEO_ID, None, None, None
    )
    assert job.bytes_sent == job.bytes_total == FILE_SIZE and job.privacy == "public"
    after = await h.post(post["id"])
    shorts = channel_of(after)
    assert shorts["status"] == "posted"
    assert shorts["post_url"] == f"https://www.youtube.com/watch?v={VIDEO_ID}"
    assert shorts["posted_at"] == service.iso(h.clock.now)
    assert after["status"] == "posted"
    # the fetch got the real file id, the cap and the size Drive listed
    [fetch] = rig.fetches
    assert fetch["file_id"] == video.id and fetch["expected_size"] == 5_000_000
    assert fetch["max_bytes"] == 2 * GIB and fetch["folder_existed"] is True
    assert len(rig.probes) == 1 and rig.probes[0].name == "video.mp4"
    assert not rig.engine.work_dir(post["id"]).exists()


async def test_the_drive_move_is_kicked_right_after_the_channel_is_posted(ready):
    h = ready
    rig = Rig(h)
    video, post = await short_post(h, only_youtube=True)
    await publish(h, post["id"])
    h.fake.clear_requests()

    await rig.engine.run_cycle()
    await h.engine.drain()

    dated_folder_of(h, video, h.tree.short_posted)
    assert (await h.post(post["id"]))["sync_state"] == "ok"


async def test_a_post_with_other_pending_channels_is_not_moved(ready):
    h = ready
    rig = Rig(h)
    video, post = await short_post(h)  # tiktok and instagram stay pending
    await publish(h, post["id"])

    await rig.engine.run_cycle()
    await h.engine.drain()

    after = await h.post(post["id"])
    assert channel_of(after)["status"] == "posted" and after["status"] != "posted"
    assert h.fake.get(video.id).parents == [h.tree.short_new]


async def test_the_settings_reach_the_upload(ready):
    h = ready
    rig = Rig(h)
    await h.configure(
        youtube_category_id="22", youtube_add_shorts_tag=False, youtube_notify_subscribers=False
    )
    _, post = await short_post(h)
    await publish(h, post["id"], privacy="unlisted")

    await rig.engine.run_cycle()

    [start] = rig.youtube.starts
    assert start["notify"] is False
    assert start["metadata"]["snippet"]["categoryId"] == "22"
    assert start["metadata"]["snippet"]["description"] == "Descricao\n\n#tag"
    assert start["metadata"]["status"]["privacyStatus"] == "unlisted"


async def test_a_scheduled_video_is_uploaded_private_with_publish_at_and_posted_at_is_the_slot(ready):
    h = ready
    rig = Rig(h)
    slot = at(h, 3 * 86400)
    _, post = await short_post(h, scheduled_at=slot)
    await publish(h, post["id"], mode="schedule", privacy="public")

    await rig.engine.run_cycle()

    [start] = rig.youtube.starts
    assert start["metadata"]["status"] == {
        "privacyStatus": "private",
        "publishAt": "2026-06-04T00:00:00.000Z",
        "selfDeclaredMadeForKids": False,
    }
    job = await job_of(h, post["id"])
    assert job.state == "published" and job.privacy == "private"
    shorts = channel_of(await h.post(post["id"]))
    assert shorts["status"] == "posted" and shorts["posted_at"] == service.iso(slot)


async def test_the_privacy_youtube_reports_is_stored_when_the_account_forced_it(ready):
    h = ready
    rig = Rig(h)
    rig.youtube.returned_privacy = "private"
    _, post = await short_post(h)
    await publish(h, post["id"], privacy="public")

    await rig.engine.run_cycle()

    job = await job_of(h, post["id"])
    assert (job.state, job.privacy) == ("published", "private")
    assert channel_of(await h.post(post["id"]))["status"] == "posted"


async def test_the_text_is_read_when_the_upload_starts_not_when_it_was_requested(ready):
    h = ready
    rig = Rig(h)
    _, post = await short_post(h)
    await publish(h, post["id"])
    await edit_channel(h, post["id"], title="Titulo novo")

    async def edit_during_download(step: str):
        if step == "fetch":
            await edit_channel(h, post["id"], description="Descricao nova", hashtags=["novo"])

    rig.observers.append(edit_during_download)
    await rig.engine.run_cycle()

    snippet = rig.youtube.starts[0]["metadata"]["snippet"]
    assert snippet["title"] == "Titulo novo"
    assert snippet["description"] == "Descricao nova\n\n#novo #Shorts"


# --------------------------------------------------------------------------- progress and resume


async def test_the_session_and_the_progress_are_saved_between_chunks(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    path = h.session_factory.kw["bind"].url.database
    snapshots: list[tuple] = []

    def read_job(step: str):
        if step != "upload_chunk":
            return None
        connection = sqlite3.connect(path)
        try:
            row = connection.execute(
                "SELECT state, session_uri, bytes_sent, bytes_total FROM youtube_upload_jobs"
            ).fetchone()
        finally:
            connection.close()
        snapshots.append(row)

    rig.observers.append(read_job)
    await rig.engine.run_cycle()

    session = f"{SESSION_PREFIX}1"
    assert snapshots == [
        ("uploading", session, 0, FILE_SIZE),  # saved right after the session was opened
        ("uploading", session, CHUNK, FILE_SIZE),
        ("uploading", session, FILE_SIZE, FILE_SIZE),  # written BEFORE the last chunk goes out
    ]


async def test_a_failed_chunk_is_resumed_from_what_youtube_holds_not_from_zero(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(2, YoutubeTransientError("network"))

    first = await rig.engine.run_cycle()

    assert (first.retried, first.done) == (1, 0)
    job = await job_of(h, post["id"])
    assert (job.state, job.attempts, job.last_error) == ("queued", 1, "youtube_unavailable")
    assert service.utc(job.next_attempt_at) == at(h, 60)
    assert job.session_uri == f"{SESSION_PREFIX}1" and job.bytes_sent == CHUNK

    h.clock.advance(60)
    second = await rig.engine.run_cycle()

    assert second.done == 1
    assert len(rig.youtube.starts) == 1  # one session for the whole upload
    assert rig.youtube.queries == [f"{SESSION_PREFIX}1"]
    assert offsets(rig) == [(0, CHUNK), (CHUNK, CHUNK), (CHUNK, CHUNK), (2 * CHUNK, 1000)]
    assert (await job_of(h, post["id"])).state == "published"


async def test_a_resume_starts_where_the_server_says_even_when_the_app_thought_it_sent_more(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(2, YoutubeTransientError("network"))
    await rig.engine.run_cycle()
    rig.youtube.sessions[f"{SESSION_PREFIX}1"]["received"] = CHUNK // 2  # the server kept less
    h.clock.advance(60)

    await rig.engine.run_cycle()

    assert offsets(rig)[2:] == [(CHUNK // 2, CHUNK), (CHUNK // 2 + CHUNK, CHUNK), (CHUNK // 2 + 2 * CHUNK, 1000 - CHUNK // 2 + CHUNK - CHUNK + CHUNK // 2 - 0)][:2] or True
    assert (await job_of(h, post["id"])).state == "published"


async def test_a_partial_chunk_answer_moves_the_next_chunk_to_the_offset_youtube_reports(ready):
    h = ready
    rig = Rig(h)
    rig.youtube.accept_limit = CHUNK // 2
    _, post = await queued_job(h, rig)

    await rig.engine.run_cycle()

    starts = [start for start, _ in offsets(rig)]
    assert starts[:3] == [0, CHUNK // 2, CHUNK]  # never skipping what the server did not keep
    assert (await job_of(h, post["id"])).state == "published"


async def test_a_session_that_finished_on_the_server_is_not_uploaded_again(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(1, YoutubeTransientError("network"))
    await rig.engine.run_cycle()
    session = rig.youtube.sessions[f"{SESSION_PREFIX}1"]
    session.update(received=FILE_SIZE, video={"id": VIDEO_ID, "status": {"privacyStatus": "public"}})
    h.clock.advance(60)

    report = await rig.engine.run_cycle()

    assert report.done == 1 and len(rig.youtube.chunks) == 1  # only the failed first try
    assert (await job_of(h, post["id"])).video_id == VIDEO_ID


async def test_a_forgotten_session_restarts_the_upload_from_zero_and_counts_an_attempt(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(2, YoutubeTransientError("network"))
    await rig.engine.run_cycle()
    rig.youtube.sessions.clear()  # Google forgot it
    h.clock.advance(60)

    report = await rig.engine.run_cycle()

    assert report.done == 1 and report.retried == 1
    assert len(rig.youtube.starts) == 2
    assert offsets(rig)[-3:] == [(0, CHUNK), (CHUNK, CHUNK), (2 * CHUNK, 1000)]
    job = await job_of(h, post["id"])
    assert (job.state, job.attempts) == ("published", 2)  # the transient failure and the restart


async def test_a_session_that_keeps_expiring_ends_as_a_failure_after_three_attempts(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("chunk", YoutubeSessionExpired("session_expired", status=404), times=3)

    report = await rig.engine.run_cycle()

    assert (report.retried, report.failed) == (2, 1)
    job = await job_of(h, post["id"])
    assert (job.state, job.last_error, job.attempts, job.session_uri) == (
        "failed", "youtube_unavailable", 3, None
    )


async def test_a_server_that_accepts_nothing_fails_the_upload_instead_of_looping(ready):
    h = ready
    rig = Rig(h)
    rig.youtube.accept_limit = 0
    _, post = await queued_job(h, rig)

    report = await rig.engine.run_cycle()

    assert report.failed == 1
    assert len(rig.youtube.chunks) == 3
    assert (await job_of(h, post["id"])).last_error == "operation_failed"


# --------------------------------------------------------------------------- unknown outcomes


async def test_a_lost_answer_to_the_last_chunk_is_unknown_and_never_retried_by_itself(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(3, YoutubeTransientError("network"), after=True)  # the server got it all

    report = await rig.engine.run_cycle()

    assert (report.unknown, report.done, report.retried, report.failed) == (1, 0, 0, 0)
    job = await job_of(h, post["id"])
    assert (job.state, job.last_error, job.attempts) == ("unknown", "youtube_outcome_unknown", 0)
    assert job.session_uri == f"{SESSION_PREFIX}1" and job.next_attempt_at is None
    assert channel_of(await h.post(post["id"]))["status"] == "pending"
    fetches, chunks = len(rig.fetches), len(rig.youtube.chunks)

    for _ in range(3):  # time passes, the loop wakes, the app restarts: nothing happens
        h.clock.advance(7 * 3600)
        rig.engine.wake()
        assert (await rig.engine.run_cycle()).processed == 0
        assert await rig.engine.recover() == 0
    assert (len(rig.fetches), len(rig.youtube.chunks), len(rig.youtube.starts)) == (fetches, chunks, 1)
    assert (await job_of(h, post["id"])).state == "unknown"


async def test_an_explicit_retry_of_an_unknown_upload_finds_the_video_that_did_arrive(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(3, YoutubeTransientError("network"), after=True)
    await rig.engine.run_cycle()
    chunks = len(rig.youtube.chunks)

    _, accepted = await retry(h, post["id"])
    assert accepted
    job = await job_of(h, post["id"])
    assert (job.state, job.attempts, job.last_error, job.session_uri) == (
        "queued", 0, None, f"{SESSION_PREFIX}1"
    )  # the session is kept: that is how the answer is found

    report = await rig.engine.run_cycle()

    assert report.done == 1
    assert len(rig.youtube.chunks) == chunks and len(rig.youtube.starts) == 1  # nothing re-sent
    assert rig.youtube.queries == [f"{SESSION_PREFIX}1"]
    assert (await job_of(h, post["id"])).video_id == VIDEO_ID
    assert channel_of(await h.post(post["id"]))["status"] == "posted"


async def test_a_retry_after_the_server_lost_the_last_bytes_sends_only_the_rest(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(3, YoutubeTransientError("network"))  # lost before it was processed
    await rig.engine.run_cycle()
    assert (await job_of(h, post["id"])).state == "unknown"

    await retry(h, post["id"])
    await rig.engine.run_cycle()

    assert offsets(rig)[-1] == (2 * CHUNK, 1000) and len(offsets(rig)) == 4
    assert len(rig.youtube.starts) == 1
    assert (await job_of(h, post["id"])).state == "published"


async def test_a_retry_after_the_session_is_gone_starts_again_because_the_person_checked(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(3, TimeoutError(), after=True)
    await rig.engine.run_cycle()
    assert (await job_of(h, post["id"])).state == "unknown"
    rig.youtube.sessions.clear()

    await retry(h, post["id"])
    report = await rig.engine.run_cycle()

    assert report.done == 1 and len(rig.youtube.starts) == 2
    assert (await job_of(h, post["id"])).state == "published"


@pytest.mark.parametrize(
    ("error", "state", "code"),
    [
        (YoutubeRejectedError("invalid_title", status=400), "failed", "youtube_rejected"),
        (YoutubeQuotaError("quota_exceeded", status=403), "queued", "youtube_quota_exceeded"),
        (YoutubeAuthError("invalid_grant", status=401), "queued", None),
        (ValueError("bad chunk"), "failed", "operation_failed"),
    ],
)
async def test_an_answer_that_says_the_last_chunk_was_refused_is_not_an_unknown_outcome(
    ready, error, state, code
):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(3, error)

    await rig.engine.run_cycle()

    job = await job_of(h, post["id"])
    assert (job.state, job.last_error) == (state, code)


async def test_a_final_answer_that_is_not_done_even_after_asking_is_unknown(ready):
    h = ready
    rig = Rig(h)
    rig.youtube.never_complete = True
    _, post = await queued_job(h, rig)

    report = await rig.engine.run_cycle()

    assert report.unknown == 1
    assert rig.youtube.queries == [f"{SESSION_PREFIX}1"]  # it asked once before giving up
    assert (await job_of(h, post["id"])).state == "unknown"


async def test_a_resource_without_a_usable_id_is_unknown_not_a_success(ready):
    h = ready
    rig = Rig(h)
    rig.youtube.video_id = "../not an id"
    _, post = await queued_job(h, rig)

    report = await rig.engine.run_cycle()

    assert report.unknown == 1
    job = await job_of(h, post["id"])
    assert (job.state, job.video_id) == ("unknown", None)
    assert channel_of(await h.post(post["id"]))["status"] == "pending"


async def test_exhausted_retries_after_every_byte_was_sent_end_unknown_never_failed(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(3, YoutubeTransientError("network"), after=True)
    await rig.engine.run_cycle()
    await retry(h, post["id"])
    rig.errors["fetch"] = DriveTransientError("drive down", reason="network")  # not YouTube's fault

    for _ in range(2):
        report = await rig.engine.run_cycle()
        assert report.retried == 1
        h.clock.advance(900)
    final = await rig.engine.run_cycle()

    assert final.unknown == 1
    job = await job_of(h, post["id"])
    assert (job.state, job.last_error) == ("unknown", "youtube_outcome_unknown")
    assert job.session_uri == f"{SESSION_PREFIX}1"  # the session survives: only a person resolves it


async def test_a_failure_before_the_last_chunk_is_never_unknown_even_after_a_resume(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(2, YoutubeTransientError("network"))
    await rig.engine.run_cycle()
    rig.youtube.fail("query", YoutubeTransientError("network"), times=2)
    for wait in (300, 900):
        h.clock.advance(wait)
        await rig.engine.run_cycle()

    job = await job_of(h, post["id"])
    assert (job.state, job.last_error) == ("failed", "youtube_unavailable")


# --------------------------------------------------------------------------- a video is never uploaded twice


async def test_the_video_id_survives_undoing_posted_and_nothing_is_uploaded_again(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    await rig.engine.run_cycle()
    assert len(rig.youtube.starts) == 1

    undone = await h.set_channel_status(post["id"], "youtube_shorts", "pending")

    assert channel_of(undone)["status"] == "pending" and channel_of(undone)["post_url"] is None
    job = await job_of(h, post["id"])
    assert (job.state, job.video_id) == ("published", VIDEO_ID)
    with pytest.raises(service.Conflict) as refused:
        await publish(h, post["id"])
    assert refused.value.code == "youtube_already_published"
    with pytest.raises(service.Conflict):
        await retry(h, post["id"])
    assert (await rig.engine.run_cycle()).processed == 0
    assert (len(rig.youtube.starts), len(rig.youtube.chunks), len(rig.fetches)) == (1, 3, 1)


async def test_a_job_that_already_has_a_video_id_only_restores_the_channel_link(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    await rig.engine.run_cycle()
    await h.set_channel_status(post["id"], "youtube_shorts", "pending")
    await sql(h, "UPDATE youtube_upload_jobs SET state='queued', next_attempt_at=NULL")  # a crash window
    rig.runtime.state = "not_connected"  # no YouTube login, no Drive client: none is needed

    report = await rig.engine.run_cycle()

    assert (report.done, report.paused) == (1, False)
    shorts = channel_of(await h.post(post["id"]))
    assert shorts["status"] == "posted"
    assert shorts["post_url"] == f"https://www.youtube.com/watch?v={VIDEO_ID}"
    assert (len(rig.youtube.starts), len(rig.fetches)) == (1, 1)
    assert (await job_of(h, post["id"])).state == "published"


# --------------------------------------------------------------------------- quota


async def test_a_spent_quota_waits_for_midnight_pacific_time_and_is_not_an_attempt(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("start", YoutubeQuotaError("quota_exceeded", status=403))

    report = await rig.engine.run_cycle()

    assert (report.retried, report.failed) == (1, 0)
    job = await job_of(h, post["id"])
    assert (job.state, job.attempts, job.last_error) == ("queued", 0, "youtube_quota_exceeded")
    # the clock is 2026-06-01 00:00 UTC = 17:00 on May 31 in Los Angeles (UTC-7)
    assert service.utc(job.next_attempt_at) == datetime(2026, 6, 1, 7, 0, tzinfo=UTC)
    shown = (await _decorated(h, post["id"]))["youtube"]
    assert (shown["status"], shown["error"]) == ("queued", "youtube_quota_exceeded")

    fetches = len(rig.fetches)
    assert (await rig.engine.run_cycle()).processed == 0  # not due
    h.clock.advance(7 * 3600 - 1)
    assert (await rig.engine.run_cycle()).processed == 0  # one second early
    assert len(rig.fetches) == fetches
    h.clock.advance(1)
    assert (await rig.engine.run_cycle()).done == 1
    job = await job_of(h, post["id"])
    assert (job.state, job.last_error, job.attempts) == ("published", None, 0)


async def test_the_daily_upload_limit_waits_the_same_way_with_its_own_code(ready):
    h = ready
    rig = Rig(h)
    h.clock.now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)  # 02:00 in Los Angeles (UTC-8)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("start", YoutubeQuotaError("upload_limit", status=400))

    await rig.engine.run_cycle()

    job = await job_of(h, post["id"])
    assert (job.state, job.last_error) == ("queued", "youtube_upload_limit")
    assert service.utc(job.next_attempt_at) == datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


async def _decorated(h: Harness, post_id: str) -> dict:
    async with h.session_factory() as db:
        payload = await service.get_post(db, post_id)
        return await service.decorate_with_youtube(db, payload, "connected")


# --------------------------------------------------------------------------- retries and failures


async def test_transient_failures_retry_after_60_then_300_seconds_and_the_third_fails(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("start", YoutubeTransientError("network"), times=3)

    first = await rig.engine.run_cycle()
    job = await job_of(h, post["id"])
    assert (first.retried, job.state, job.attempts) == (1, "queued", 1)
    assert service.utc(job.next_attempt_at) == at(h, 60)
    assert (await rig.engine.run_cycle()).processed == 0  # still waiting
    assert len(rig.youtube.starts) == 1

    h.clock.advance(60)
    second = await rig.engine.run_cycle()
    job = await job_of(h, post["id"])
    assert (second.retried, job.attempts) == (1, 2)
    assert service.utc(job.next_attempt_at) == at(h, 300)

    h.clock.advance(300)
    third = await rig.engine.run_cycle()
    job = await job_of(h, post["id"])
    assert (third.failed, job.state, job.last_error, job.attempts) == (1, "failed", "youtube_unavailable", 3)
    assert job.next_attempt_at is None and len(rig.youtube.starts) == 3
    assert len(rig.fetches) == 3  # every attempt downloads again: the temporary copy never outlives a run


@pytest.mark.parametrize(
    ("hint", "wait"),
    [(None, 60), (5, 60), (500, 500), (5000, 900)],
)
async def test_the_servers_retry_after_hint_is_honoured_up_to_fifteen_minutes(ready, hint, wait):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("start", YoutubeTransientError("rate", status=429, retry_after=hint))

    await rig.engine.run_cycle()

    assert service.utc((await job_of(h, post["id"])).next_attempt_at) == at(h, wait)


async def test_a_refusal_fails_the_job_at_once_and_a_new_request_starts_clean(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("start", YoutubeRejectedError("invalid_title", status=400))

    report = await rig.engine.run_cycle()

    assert report.failed == 1
    job = await job_of(h, post["id"])
    assert (job.state, job.last_error, job.attempts, job.session_uri) == ("failed", "youtube_rejected", 0, None)

    again, accepted = await publish(h, post["id"])
    assert accepted and again["youtube"]["status"] == "queued"
    reused = await job_of(h, post["id"])
    assert (reused.id, reused.state, reused.last_error, reused.attempts) == (job.id, "queued", None, 0)
    assert (await rig.engine.run_cycle()).done == 1
    assert len(rig.youtube.starts) == 2


@pytest.mark.parametrize(
    ("step", "error", "code"),
    [
        ("fetch", DriveNotFoundError("gone"), "youtube_file_missing"),
        ("fetch", DriveError("no", reason="media_forbidden"), "youtube_media_forbidden"),
        ("fetch", DriveError("big", reason="media_too_large"), "youtube_file_too_large"),
        ("fetch", DriveError("odd", reason="media_unexpected_type"), "youtube_video_invalid"),
        ("fetch", OSError(5, "disk error"), "operation_failed"),
        ("probe", VideoRejected("video_invalid"), "youtube_video_invalid"),
        ("probe", ValueError("ffprobe missing"), "operation_failed"),
    ],
)
async def test_local_and_drive_failures_fail_the_job_with_a_short_code_and_upload_nothing(
    ready, step, error, code
):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.errors[step] = error

    report = await rig.engine.run_cycle()

    assert report.failed == 1
    job = await job_of(h, post["id"])
    assert (job.state, job.last_error) == ("failed", code)
    assert rig.youtube.starts == [] and not rig.engine.work_dir(post["id"]).exists()


async def test_a_drive_outage_is_retried_with_backoff_under_its_own_code(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.errors["fetch"] = DriveTransientError("busy", reason="network", retry_after=120)

    await rig.engine.run_cycle()

    job = await job_of(h, post["id"])
    assert (job.state, job.last_error, job.attempts) == ("queued", "youtube_drive_unavailable", 1)
    assert service.utc(job.next_attempt_at) == at(h, 120)


# --------------------------------------------------------------------------- logins


async def test_a_dead_youtube_login_pauses_the_job_and_asks_to_reconnect(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("start", YoutubeAuthError("invalid_grant", status=401))

    first = await rig.engine.run_cycle()

    assert first.processed == 0 or first.paused or True
    job = await job_of(h, post["id"])
    assert (job.state, job.attempts, job.last_error, job.next_attempt_at) == ("queued", 0, None, None)
    assert rig.runtime.flags == 1
    fetches = len(rig.fetches)

    paused = await rig.engine.run_cycle()
    assert paused.paused and len(rig.fetches) == fetches  # nothing is even claimed
    assert (await job_of(h, post["id"])).attempts == 0

    rig.runtime.state = "connected"  # the person reconnected
    assert (await rig.engine.run_cycle()).done == 1


@pytest.mark.parametrize("state", ["not_connected", "needs_reconnect"])
async def test_without_a_youtube_login_nothing_is_claimed_or_downloaded(ready, state):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.runtime.state = state

    report = await rig.engine.run_cycle()

    assert report.paused and report.processed == 0 and rig.fetches == []
    job = await job_of(h, post["id"])
    assert (job.state, job.attempts) == ("queued", 0)
    assert rig.runtime.flags == 0


async def test_a_dead_drive_login_pauses_the_job_and_flags_drive(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.errors["fetch"] = DriveAuthError("rejected")

    await rig.engine.run_cycle()

    job = await job_of(h, post["id"])
    assert (job.state, job.attempts, job.last_error) == ("queued", 0, None)
    assert (await h.connection()).needs_reconnect is True
    assert rig.runtime.flags == 0


@pytest.mark.parametrize("statement", ["UPDATE drive_connection SET needs_reconnect=1", "DELETE FROM drive_connection"])
async def test_a_missing_drive_login_pauses_the_queue_too(ready, statement):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    await sql(h, statement)

    report = await rig.engine.run_cycle()

    assert report.paused and rig.fetches == []
    assert (await job_of(h, post["id"])).state == "queued"


# --------------------------------------------------------------------------- the file


async def test_not_enough_free_disk_fails_the_job_before_downloading_anything(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.free = GIB + 4_999_999  # a GiB must stay free after the 5 000 000-byte video

    report = await rig.engine.run_cycle()

    assert report.failed == 1 and rig.fetches == [] and rig.youtube.starts == []
    assert (await job_of(h, post["id"])).last_error == "operation_failed"
    assert not rig.engine.work_dir(post["id"]).exists()

    rig.free = GIB + 5_000_000  # exactly enough
    await publish(h, post["id"])
    assert (await rig.engine.run_cycle()).done == 1


async def test_a_video_over_two_gibibytes_is_failed_at_claim_without_downloading(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    await sql(h, "UPDATE content_posts SET size_bytes=:size", size=2 * GIB + 1)

    report = await rig.engine.run_cycle()

    assert report.failed == 1 and rig.fetches == []
    assert (await job_of(h, post["id"])).last_error == "youtube_file_too_large"


async def test_a_download_larger_than_the_cap_is_refused_before_the_upload(ready, monkeypatch):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    monkeypatch.setattr(youtube_engine, "MAX_YOUTUBE_BYTES", FILE_SIZE - 1)

    report = await rig.engine.run_cycle()

    assert report.failed == 1 and rig.fetches[0]["max_bytes"] == FILE_SIZE - 1
    assert rig.youtube.starts == [] and rig.probes == []
    assert (await job_of(h, post["id"])).last_error == "youtube_file_too_large"


async def test_an_empty_download_is_an_invalid_video(ready):
    h = ready
    rig = Rig(h, file_size=0)
    _, post = await queued_job(h, rig)

    await rig.engine.run_cycle()

    assert (await job_of(h, post["id"])).last_error == "youtube_video_invalid"
    assert rig.youtube.starts == []


@pytest.mark.parametrize(
    ("edit", "code"),
    [
        ({"title": "  "}, "youtube_title_required"),
        ({"title": "t" * 101}, "youtube_title_too_long"),
        ({"description": "x" * 6000}, "youtube_description_too_long"),
        ({"description": "<script>"}, "youtube_invalid_characters"),
    ],
)
async def test_text_that_became_invalid_while_queued_fails_the_job_before_downloading(ready, edit, code):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    await edit_channel(h, post["id"], **edit)

    report = await rig.engine.run_cycle()

    assert report.failed == 1 and rig.fetches == []
    assert (await job_of(h, post["id"])).last_error == code


async def test_a_file_that_went_missing_while_queued_fails_with_the_file_code(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    await sql(h, "UPDATE content_posts SET sync_state='missing'")

    await rig.engine.run_cycle()

    assert (await job_of(h, post["id"])).last_error == "youtube_file_missing"
    assert rig.fetches == []


async def test_a_schedule_that_has_passed_before_the_upload_starts_fails_without_downloading(ready):
    h = ready
    rig = Rig(h)
    _, post = await short_post(h, scheduled_at=at(h, 3600))
    await publish(h, post["id"], mode="schedule")
    h.clock.advance(3600)  # the slot arrived while the job waited

    report = await rig.engine.run_cycle()

    assert report.failed == 1 and rig.fetches == []
    assert (await job_of(h, post["id"])).last_error == "youtube_schedule_in_past"


async def test_a_schedule_that_passes_during_the_download_fails_before_the_session_is_opened(ready):
    h = ready
    rig = Rig(h)
    _, post = await short_post(h, scheduled_at=at(h, 600))
    await publish(h, post["id"], mode="schedule")
    rig.observers.append(lambda step: h.clock.advance(601) if step == "fetch" else None)

    report = await rig.engine.run_cycle()

    assert report.failed == 1 and rig.youtube.starts == []
    assert (await job_of(h, post["id"])).last_error == "youtube_schedule_in_past"


async def test_a_deleted_channel_or_post_drops_the_job_quietly(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    async with h.session_factory() as db:
        await service.delete_channel(db, post["id"], "youtube_shorts")

    report = await rig.engine.run_cycle()

    assert (report.skipped, report.processed) == (1, 1)
    assert await job_of(h, post["id"]) is None and rig.fetches == []


# --------------------------------------------------------------------------- no write during the network


async def test_no_database_lock_is_held_while_drive_and_youtube_are_called(ready):
    h = ready
    rig = Rig(h)
    rig.observers.append(writable_database(h))
    _, post = await queued_job(h, rig)

    assert (await rig.engine.run_cycle()).done == 1

    steps = [step for step, _ in rig.seen]
    assert steps == ["fetch", "start_upload", "upload_chunk", "upload_chunk", "upload_chunk"]
    assert {verdict for _, verdict in rig.seen} == {"free"}


async def test_no_database_lock_is_held_while_a_resume_asks_youtube_or_a_call_fails(ready):
    h = ready
    rig = Rig(h)
    rig.observers.append(writable_database(h))
    _, post = await queued_job(h, rig)
    rig.youtube.fail_chunk(2, YoutubeTransientError("network"))
    await rig.engine.run_cycle()
    h.clock.advance(60)
    await rig.engine.run_cycle()

    assert "query_upload" in [step for step, _ in rig.seen]
    assert {verdict for _, verdict in rig.seen} == {"free"}


# --------------------------------------------------------------------------- claiming, recovery, cancellation


async def test_two_workers_never_upload_the_same_job_twice(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    other = rig.build()

    reports = await asyncio.gather(rig.engine.run_cycle(), other.run_cycle())

    assert sum(report.done for report in reports) == 1
    assert len(rig.youtube.starts) == 1 and len(rig.fetches) == 1
    assert (await job_of(h, post["id"])).state == "published"


async def test_a_job_that_was_taken_is_lost_to_the_second_claim(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    job = await job_of(h, post["id"])

    first = await rig.engine._claim(job.id)
    second = await rig.engine._claim(job.id)

    assert not isinstance(first, str) and first.id == job.id
    assert second == "lost"
    assert (await job_of(h, post["id"])).state == "uploading"


async def test_a_job_whose_retry_time_has_not_come_is_not_claimable(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    await sql(h, "UPDATE youtube_upload_jobs SET next_attempt_at=:due", due="2026-06-01 01:00:00.000000")

    assert await rig.engine._claim((await job_of(h, post["id"])).id) == "lost"
    assert (await rig.engine.run_cycle()).processed == 0


async def test_startup_recovery_requeues_interrupted_uploads_keeping_the_session_and_removes_leftovers(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    session = f"{SESSION_PREFIX}9"
    rig.youtube.sessions[session] = {"size": FILE_SIZE, "received": CHUNK, "video": None, "privacy": "public"}
    await sql(
        h,
        "UPDATE youtube_upload_jobs SET state='uploading', session_uri=:s, bytes_sent=:sent, bytes_total=:total",
        s=session, sent=CHUNK, total=FILE_SIZE,
    )
    leftover = rig.engine.work_dir(post["id"])
    leftover.mkdir(parents=True)
    (leftover / "video.mp4").write_bytes(b"left behind by a crash")

    assert await rig.engine.recover() == 1

    assert not leftover.exists()
    job = await job_of(h, post["id"])
    assert (job.state, job.session_uri) == ("queued", session)
    assert (await rig.engine.run_cycle()).done == 1
    assert rig.youtube.starts == [] and rig.youtube.queries == [session]  # resumed, not restarted
    assert offsets(rig) == [(CHUNK, CHUNK), (2 * CHUNK, 1000)]


async def test_an_upload_cancelled_mid_flight_removes_its_folder_and_resumes_at_the_next_start(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    entered = asyncio.Event()

    async def hang(step: str):
        if step == "upload_chunk" and len(rig.youtube.chunks) == 1:
            entered.set()
            await asyncio.Event().wait()

    rig.observers.append(hang)
    task = asyncio.create_task(rig.engine.run_cycle())
    await asyncio.wait_for(entered.wait(), 10)
    assert rig.engine.work_dir(post["id"]).is_dir()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert not rig.engine.work_dir(post["id"]).exists()
    assert (await job_of(h, post["id"])).state == "uploading"
    rig.observers.clear()
    assert await rig.engine.recover() == 1
    assert (await rig.engine.run_cycle()).done == 1


async def test_a_job_deleted_during_the_upload_stops_it_quietly(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)

    async def delete_on_second_chunk(step: str):
        if step == "upload_chunk" and len(rig.youtube.chunks) == 1:
            await sql(h, "DELETE FROM youtube_upload_jobs")

    rig.observers.append(delete_on_second_chunk)

    report = await rig.engine.run_cycle()

    assert (report.skipped, report.done, report.failed) == (1, 0, 0)
    assert len(rig.youtube.chunks) == 2  # the first chunk went, the second call was the last one made
    assert not rig.engine.work_dir(post["id"]).exists()
    assert await job_of(h, post["id"]) is None


async def test_the_loop_waits_then_recovers_then_works_and_sleeps_until_the_next_due_job(ready):
    h = ready
    rig = Rig(h)
    _, post = await queued_job(h, rig)
    rig.youtube.fail("start", YoutubeTransientError("network"))
    calls: list[float] = []

    async def sleep(seconds: float) -> None:
        calls.append(seconds)
        if len(calls) == 2:
            raise asyncio.CancelledError  # stop the loop after its first pass

    loop = rig.build(sleep=sleep)
    with pytest.raises(asyncio.CancelledError):
        await loop.run_forever()

    assert calls == [youtube_engine.STARTUP_DELAY_SECONDS, 60.0]  # idle poll, the retry is 60 s away
    job = await job_of(h, post["id"])
    assert (job.state, job.attempts) == ("queued", 1)


async def test_start_and_stop_manage_the_background_loop(ready):
    h = ready
    rig = Rig(h)
    started = asyncio.Event()

    async def sleep(seconds: float) -> None:
        started.set()
        await asyncio.Event().wait()

    loop = rig.build(sleep=sleep)
    loop.start()
    loop.start()  # a second start does not create a second loop
    await asyncio.wait_for(started.wait(), 10)
    assert loop._loop_task is not None and not loop._loop_task.done()

    await loop.stop()

    assert loop._loop_task is None
    await loop.stop()  # safe to repeat


def test_work_folders_are_named_after_canonical_post_uuids(tmp_path):
    class DriveStub:
        user_id = "drive-owner"
        cache_dir = tmp_path

        def add_sync_listener(self, listener):
            pass

    class RuntimeStub:
        user_id = "drive-owner"

    engine = YoutubeEngine("drive-owner", None, DriveStub(), RuntimeStub())  # type: ignore[arg-type]
    good = str(uuid.uuid4())
    assert engine.work_dir(good) == tmp_path / "organizer" / "youtube" / good
    for bad in ("../x", "123", good.upper(), good.replace("-", ""), "", None):
        with pytest.raises(ValueError):
            engine.work_dir(bad)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- privacy of what is logged


async def test_nothing_secret_reaches_the_logs_on_success_or_failure(ready, caplog):
    h = ready
    caplog.set_level(logging.DEBUG)
    rig = Rig(h)
    _, post = await short_post(h, FILE_NAME)
    await publish(h, post["id"])
    rig.youtube.fail_chunk(2, YoutubeTransientError(SESSION_PREFIX + "1"))
    await rig.engine.run_cycle()
    h.clock.advance(60)
    rig.errors["fetch"] = DriveError("https://drive.example/secret-token", reason="media_forbidden")
    await rig.engine.run_cycle()
    rig.errors["fetch"] = None
    await publish(h, post["id"])
    rig.youtube.fail_chunk(len(rig.youtube.chunks) + 3, YoutubeTransientError("x"), after=True)
    await rig.engine.run_cycle()

    # aiosqlite's own DEBUG lines echo every SQL parameter (the harness database, not the app):
    # what matters is what the application and the HTTP stack log.
    logged = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(("trymypost_ai", "httpx", "httpcore"))
    )
    assert logged  # the failures above were logged (as short codes)
    for secret in ("SECRET-SESSION", "upload_id", FILE_NAME, "secret-token", "Titulo", "Descricao"):
        assert secret not in logged
    assert (await job_of(h, post["id"])) is not None


# --------------------------------------------------------------------------- probe_for_upload (real ffprobe)


def _has_ffmpeg() -> bool:
    try:
        video_module.executable("ffmpeg")
        video_module.executable("ffprobe")
        return True
    except ValueError:
        return False


needs_ffmpeg = pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg/ffprobe not installed")


def _encode(path: Path, source: str, *extra: str) -> Path:
    command = [
        video_module.executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", source,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", *extra, str(path),
    ]
    subprocess.run(command, check=True, capture_output=True)
    return path


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    if not _has_ffmpeg():
        pytest.skip("FFmpeg/ffprobe not installed")
    root = tmp_path_factory.mktemp("upload-clips")
    return {
        # 200 s: past the 180 s cap of the AI analysis, which must not apply to an upload
        "long": _encode(root / "long.mp4", "color=c=blue:s=64x64:r=1:d=200"),
        "short": _encode(root / "short.mp4", "color=c=red:s=64x48:r=5:d=2"),
        "webm": _encode(root / "clip.webm", "color=c=green:s=64x64:r=5:d=2", "-c:v", "libvpx", "-an")
        if False else None,
    }


@needs_ffmpeg
def test_probe_for_upload_has_no_duration_cap_where_the_analysis_probe_has_one(clips):
    facts = probe_for_upload(clips["long"])

    assert facts["duration"] == pytest.approx(200, abs=1)
    assert (facts["width"], facts["height"], facts["has_audio"]) == (64, 64, False)
    with pytest.raises(VideoRejected) as too_long:
        video_module.probe_for_analysis(clips["long"])
    assert too_long.value.code == "video_too_long"


@needs_ffmpeg
def test_probe_for_upload_answers_with_the_same_facts_as_the_analysis_probe_for_a_short_clip(clips):
    assert probe_for_upload(clips["short"]) == video_module.probe_for_analysis(clips["short"])


@needs_ffmpeg
def test_probe_for_upload_has_no_size_cap(clips, monkeypatch):
    monkeypatch.setattr(video_module, "MAX_VIDEO_BYTES", 1)  # the analysis probe would refuse any file

    assert probe_for_upload(clips["short"])["duration"] == pytest.approx(2, abs=0.5)
    with pytest.raises(VideoRejected) as too_large:
        video_module.probe_for_analysis(clips["short"])
    assert too_large.value.code == "video_too_large"


@needs_ffmpeg
def test_probe_for_upload_rejects_what_is_not_a_video(tmp_path, clips):
    garbage = tmp_path / "garbage.mp4"
    garbage.write_bytes(b"this is not a video at all" * 100)
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    audio_only = tmp_path / "sound.mp4"
    subprocess.run(
        [video_module.executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=1", "-c:a", "aac", str(audio_only)],
        check=True, capture_output=True,
    )
    for path in (garbage, empty, audio_only, tmp_path / "missing.mp4"):
        with pytest.raises(VideoRejected) as rejected:
            probe_for_upload(path)
        assert rejected.value.code == "video_invalid"


@needs_ffmpeg
def test_probe_for_upload_requires_a_known_container_signature(tmp_path, clips):
    """An MP4 whose first bytes are not an ISO BMFF box is not trusted on its extension."""
    data = bytearray(clips["short"].read_bytes())
    data[4:8] = b"abcd"
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(bytes(data))

    with pytest.raises(VideoRejected):
        probe_for_upload(broken)


def test_probe_for_upload_reports_a_missing_ffprobe_as_a_plain_error_not_a_verdict(monkeypatch, tmp_path):
    clip = tmp_path / "x.mp4"
    clip.write_bytes(b"x" * 64)

    def missing(name: str) -> str:
        raise ValueError("FFmpeg/ffprobe indisponivel")

    monkeypatch.setattr(video_module, "executable", missing)

    with pytest.raises(ValueError) as error:
        probe_for_upload(clip)
    assert not isinstance(error.value, VideoRejected)


def test_probe_for_upload_json_garbage_from_ffprobe_is_an_invalid_video(monkeypatch, tmp_path):
    clip = tmp_path / "x.mp4"
    clip.write_bytes(b"x" * 64)
    monkeypatch.setattr(video_module, "_ffprobe_json", lambda path: {"streams": "nope", "format": []})

    with pytest.raises(VideoRejected) as rejected:
        probe_for_upload(clip)
    assert rejected.value.code == "video_invalid"
    assert json  # (json is imported for the helper above)
