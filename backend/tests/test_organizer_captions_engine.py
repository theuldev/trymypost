"""The caption worker: candidates, claiming, retries, failures, recovery, cleanup, pauses.

FakeDrive and the in-memory harness from the Drive tests; the three steps that would touch
the network or ffmpeg (fetch, probe, Gemini) are replaced by recording hooks, so nothing here
needs Google, a key or a real video.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text, update

from tests.fakes.drive_harness import Harness, harness, ready, schema_template  # noqa: F401
from trymypost_ai.application.organizer import caption_errors, captions, service
from trymypost_ai.application.organizer.captions import CaptionEngine
from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.infrastructure.config import APP_CACHE_DIR
from trymypost_ai.infrastructure.db.models.app_settings import AppSettings
from trymypost_ai.infrastructure.db.models.organizer import ContentPost, ContentPostChannel
from trymypost_ai.infrastructure.provider_errors import ProviderFailure
from trymypost_ai.infrastructure.video import VideoRejected
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveError,
    DriveNotFoundError,
    DriveTransientError,
)

MB = 1024 * 1024


class SpeechUnavailable(Exception):
    """Stand-in for ``integrations.speech.SpeechUnavailable`` (agent W's module may not be
    there yet): the worker matches the class by name and never reads the text."""

    code = "ai_speech_unavailable"


@dataclass(frozen=True)
class Text:
    description: str
    hashtags: list[str]


@dataclass(frozen=True)
class Result:
    title: str | None
    channels: dict[str, Text]


DEFAULT_PROVIDER = {
    "provider": "GOOGLE",
    "model_name": "gemini-test",
    "api_key": "synthetic-gemini-key",
    "temperature": 0.7,
    "api_key_credential_ref": None,
}

GOOD = Result(
    "Titulo da IA",
    {
        "tiktok": Text("legenda tiktok", ["#tiktok"]),
        "instagram_reels": Text("legenda reels", ["#reels"]),
        "youtube_shorts": Text("descricao shorts", ["#shorts"]),
    },
)


class Rig:
    """A CaptionEngine over the harness with recording, failure-injecting hooks."""

    def __init__(self, h: Harness, **provider: object) -> None:
        self.h = h
        self.provider: dict | None = {**DEFAULT_PROVIDER, **provider}
        self.fetches: list[dict] = []
        self.probes: list[Path] = []
        self.generations: list[dict] = []
        self.errors: dict[str, BaseException | None] = {"fetch": None, "probe": None, "generate": None}
        self.result: Result = GOOD
        self.observers: list = []
        self.seen_during_network: list = []
        self.engine = self.build()

    def build(self, **overrides) -> CaptionEngine:
        hooks = {
            "fetch_video": self.fetch,
            "probe": self.probe,
            "generate": self.generate,
            "load_settings": self.load_settings,
        }
        return CaptionEngine(
            self.h.owner_id,
            self.h.session_factory,
            self.h.engine,
            clock=self.h.clock,
            manifest_dir=self.manifest_dir,
            **{**hooks, **overrides},
        )

    # ------------------------------------------------------------------ hooks

    async def load_settings(self, db):
        return AppSettings(**self.provider) if self.provider is not None else None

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
        await self.during_network("fetch")
        if self.errors["fetch"] is not None:
            raise self.errors["fetch"]
        destination.write_bytes(b"synthetic video bytes")
        return destination.stat().st_size

    def probe(self, path: Path) -> dict:
        self.probes.append(path)
        if self.errors["probe"] is not None:
            raise self.errors["probe"]
        return {"duration": 30.0, "width": 1080, "height": 1920, "has_audio": True}

    async def generate(self, path: Path, **options):
        self.generations.append({"path": path, "file_existed": path.is_file(), **options})
        await self.during_network("generate")
        if self.errors["generate"] is not None:
            raise self.errors["generate"]
        return self.result, {"stage": "organizer_captions"}

    async def during_network(self, step: str) -> None:
        for observer in self.observers:
            self.seen_during_network.append((step, observer()))

    def fail(self, step: str, error: BaseException | None) -> None:
        self.errors[step] = error

    @property
    def work_root(self) -> Path:
        return self.engine.work_root

    @property
    def manifest_dir(self) -> Path:
        """Stand-in for ``business_root()/"_cleanup"``: outside the per-post folders."""
        return self.h.cache_dir.parent / "business" / "_cleanup"


def writable_database(h: Harness) -> str:
    """Whether a different connection can take SQLite's write lock right now."""
    path = h.session_factory.kw["bind"].url.database

    def probe() -> str:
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


async def drive_post(h: Harness, name: str = "a.mp4", folder: str | None = None, **video) -> dict:
    created = h.fake.add_video(name, folder or h.tree.short_new, **video)
    await h.sync()
    return await h.post_for(created.id)


async def request(h: Harness, rig: Rig, post_id: str):
    async with h.session_factory() as db:
        return await captions.request_generation(db, post_id, load_settings=rig.load_settings)


async def sql(h: Harness, statement: str, **params) -> None:
    async with h.session_factory() as db:
        await db.execute(text(statement), params)
        await db.commit()


async def stored(h: Harness, post_id: str) -> ContentPost:
    return await h.raw_post(post_id)


def channel_of(post: dict, platform: str) -> dict:
    return next(channel for channel in post["channels"] if channel["platform"] == platform)


async def switch_auto(h: Harness, on: bool = True) -> None:
    await h.configure(ai_auto_generate=on)


def work_dirs(rig: Rig) -> list[str]:
    root = rig.work_root
    return sorted(entry.name for entry in root.iterdir()) if root.is_dir() else []


# --------------------------------------------------------------------------- the happy path


async def test_a_queued_post_is_fetched_probed_captioned_and_written(ready):
    h = ready
    rig = Rig(h, temperature=0.4)
    post = await drive_post(h, "a.mp4", size=7_000_000)
    queued, accepted = await request(h, rig, post["id"])
    assert accepted and queued["ai"]["status"] == "queued"

    report = await rig.engine.run_cycle()

    assert (report.done, report.failed, report.retried) == (1, 0, 0)
    [fetch] = rig.fetches
    assert fetch["file_id"] == post["drive_file_id"]
    assert fetch["max_bytes"] == 262_144_000 and fetch["expected_size"] == 7_000_000
    assert fetch["folder_existed"] and fetch["destination"].name == "video.mp4"
    assert fetch["destination"].parent == rig.engine.work_dir(post["id"])
    assert rig.probes == [fetch["destination"]]
    [generation] = rig.generations
    assert generation["path"] == fetch["destination"] and generation["file_existed"] is True
    assert generation["api_key"] == "synthetic-gemini-key" and generation["model"] == "gemini-test"
    assert generation["temperature"] == 0.4 and generation["credential_ref"] is None
    assert generation["prompt"] == get_prompt("organizer_captions")["system"]
    assert generation["manifest"] == rig.manifest_dir / f"remote-captions-{post['id']}.json"
    assert rig.work_root not in generation["manifest"].parents  # not removed with the download
    # what the dispatcher needs travels on every call: provider, language, the probe's answer
    # and the folder the speech model is kept in (outside the per-post folders)
    assert generation["provider"] == "GOOGLE" and generation["language"] is None
    assert generation["probe"] == {"duration": 30.0, "width": 1080, "height": 1920, "has_audio": True}
    assert generation["model_dir"] == APP_CACHE_DIR / "whisper"  # one model for the whole server...
    assert h.engine.cache_dir not in generation["model_dir"].parents  # ...not one per account
    assert rig.work_root not in generation["model_dir"].parents

    after = await h.post(post["id"])
    assert after["ai"]["status"] == "done" and after["ai"]["error"] is None
    assert channel_of(after, "youtube_shorts")["title"] == "Titulo da IA"
    assert channel_of(after, "tiktok")["description"] == "legenda tiktok"
    assert after["status"] == "draft"
    assert (await stored(h, post["id"])).ai_attempts == 0
    assert work_dirs(rig) == []  # the download folder is gone


@pytest.mark.parametrize(("configured", "sent"), [(-1.0, 0.0), (0.0, 0.0), (0.55, 0.55), (1.7, 1.0)])
async def test_the_temperature_is_clamped_to_zero_one(ready, configured, sent):
    h = ready
    rig = Rig(h, temperature=configured)
    post = await drive_post(h)
    await request(h, rig, post["id"])

    await rig.engine.run_cycle()

    assert rig.generations[0]["temperature"] == sent


async def test_the_real_caption_types_are_accepted_by_the_worker(ready):
    from trymypost_ai.integrations.video_captions import CaptionText, NormalizedCaptions

    h = ready
    rig = Rig(h)
    rig.result = NormalizedCaptions(
        "Titulo real",
        {"tiktok": CaptionText("legenda", ["#a"]), "youtube_shorts": CaptionText("desc", ["#b"])},
    )
    post = await drive_post(h)
    await request(h, rig, post["id"])

    assert (await rig.engine.run_cycle()).done == 1

    after = await h.post(post["id"])
    assert channel_of(after, "youtube_shorts")["title"] == "Titulo real"
    assert channel_of(after, "instagram_reels")["description"] == ""  # not in the answer


async def test_the_default_fetch_downloads_through_the_drive_client(ready):
    """No fetch hook: the worker uses ``DriveClient.stream_video_to_file`` and the shared login."""
    h = ready
    video = h.fake.add_video("a.mp4", h.tree.short_new, size=2048)
    h.fake.set_content(video.id, b"\x00" * 2048)
    await h.sync()
    post = await h.post_for(video.id)
    rig = Rig(h)
    seen: list[tuple[bool, int]] = []

    def probe(path: Path) -> dict:
        seen.append((path.is_file(), path.stat().st_size))
        return {}

    engine = rig.build(fetch_video=None, probe=probe)
    await request(h, rig, post["id"])

    report = await engine.run_cycle()

    assert report.done == 1 and seen == [(True, 2048)]
    assert [r.params.get("alt") for r in h.fake.media_requests()] == ["media"]
    assert (await h.post(post["id"]))["ai"]["status"] == "done"
    assert work_dirs(rig) == []


async def test_a_download_the_owner_blocked_fails_for_good(ready):
    h = ready
    video = h.fake.add_video("a.mp4", h.tree.short_new, size=2048)
    h.fake.set_content(video.id, b"\x00" * 2048)
    h.fake.block_download(video.id)
    await h.sync()
    post = await h.post_for(video.id)
    rig = Rig(h)
    engine = rig.build(fetch_video=None)
    await request(h, rig, post["id"])

    assert (await engine.run_cycle()).failed == 1

    after = await h.post(post["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("failed", "ai_media_forbidden")
    assert rig.generations == []


async def test_a_drive_outage_during_the_download_is_retried(ready):
    h = ready
    video = h.fake.add_video("a.mp4", h.tree.short_new, size=2048)
    h.fake.set_content(video.id, b"\x00" * 2048)
    await h.sync()
    post = await h.post_for(video.id)
    h.fake.fail_media(503, times=None)
    rig = Rig(h)
    engine = rig.build(fetch_video=None)
    await request(h, rig, post["id"])

    assert (await engine.run_cycle()).retried == 1

    after = await h.post(post["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("queued", "ai_drive_unavailable")
    assert (await stored(h, post["id"])).ai_attempts == 1


# --------------------------------------------------------------------------- candidates


async def test_without_the_switch_new_videos_are_left_alone_but_the_button_works(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)

    report = await rig.engine.run_cycle()

    assert report.processed == 0 and rig.fetches == []
    assert (await h.post(post["id"]))["ai"]["status"] is None

    await request(h, rig, post["id"])
    assert (await rig.engine.run_cycle()).done == 1


async def test_with_the_switch_on_only_eligible_unprocessed_short_videos_are_picked(ready):
    h = ready
    rig = Rig(h)
    wanted = await drive_post(h, "ok.mp4")
    long_video = h.fake.add_video("longo.mp4", h.tree.long_new)
    posted_import = h.fake.add_video("ja-postado.mp4", h.tree.short_posted)
    too_long = h.fake.add_video("longo-demais.mp4", h.tree.short_new, duration_ms=180_001)
    too_big = h.fake.add_video("grande.mp4", h.tree.short_new, size=262_144_001)
    filled = h.fake.add_video("preenchido.mp4", h.tree.short_new)
    scheduled = h.fake.add_video("agendado.mp4", h.tree.short_new)
    detached = h.fake.add_video("solto.mp4", h.tree.short_new)
    failed_before = h.fake.add_video("falhou.mp4", h.tree.short_new)
    done_before = h.fake.add_video("pronto.mp4", h.tree.short_new)
    boundary = h.fake.add_video("limite.mp4", h.tree.short_new, duration_ms=180_000, size=262_144_000)
    await h.sync()
    by_name = {post["file_name"]: post for post in await h.posts()}

    async with h.session_factory() as db:
        for platform, fields in (
            ("tiktok", {"description": "d", "hashtags": ["#a"]}),
            ("instagram_reels", {"description": "d", "hashtags": ["#a"]}),
            ("youtube_shorts", {"title": "t", "description": "d", "hashtags": ["#a"]}),
        ):
            await service.upsert_channel(db, by_name["preenchido.mp4"]["id"], platform, fields)
    await h.set_status(by_name["agendado.mp4"]["id"], "scheduled", scheduled_at=h.clock.now)
    await sql(h, "UPDATE content_posts SET sync_state='detached' WHERE id=:id", id=by_name["solto.mp4"]["id"])
    await sql(h, "UPDATE content_posts SET ai_status='failed' WHERE id=:id", id=by_name["falhou.mp4"]["id"])
    await sql(h, "UPDATE content_posts SET ai_status='done' WHERE id=:id", id=by_name["pronto.mp4"]["id"])
    assert by_name["ja-postado.mp4"]["status"] == "posted"
    await switch_auto(h)

    report = await rig.engine.run_cycle()

    fetched = [fetch["file_id"] for fetch in rig.fetches]
    assert sorted(fetched) == sorted([wanted["drive_file_id"], boundary.id])
    assert report.done == 2
    untouched = [
        long_video, posted_import, too_long, too_big, filled, scheduled, detached,
    ]
    for video in untouched:
        post = await h.post_for(video.id)
        assert post["ai"]["status"] is None, post["file_name"]
    assert (await h.post_for(failed_before.id))["ai"]["status"] == "failed"
    assert (await h.post_for(done_before.id))["ai"]["status"] == "done"
    assert (await h.post_for(done_before.id))["ai"]["generated_at"] is None  # untouched


async def test_candidates_are_taken_oldest_first_one_at_a_time(ready):
    h = ready
    rig = Rig(h)
    created = [h.fake.add_video(f"v{index}.mp4", h.tree.short_new) for index in range(4)]
    await h.sync()
    await switch_auto(h)
    in_flight = {"now": 0, "max": 0}
    original = rig.fetch

    async def counting(*args):
        in_flight["now"] += 1
        in_flight["max"] = max(in_flight["max"], in_flight["now"])
        try:
            await asyncio.sleep(0)
            return await original(*args)
        finally:
            in_flight["now"] -= 1

    engine = rig.build(fetch_video=counting)

    report = await asyncio.wait_for(engine.run_cycle(), 30)

    assert report.done == 4 and in_flight["max"] == 1
    assert [fetch["file_id"] for fetch in rig.fetches] == [video.id for video in created]


async def test_a_duration_that_arrives_late_makes_the_video_a_candidate(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await sql(h, "UPDATE content_posts SET duration_ms=NULL WHERE id=:id", id=post["id"])
    await switch_auto(h)

    assert (await rig.engine.run_cycle()).processed == 0  # not known yet: not sent anywhere

    await sql(h, "UPDATE content_posts SET duration_ms=45000 WHERE id=:id", id=post["id"])
    assert (await rig.engine.run_cycle()).done == 1


async def test_a_size_that_is_not_known_keeps_the_video_out_of_the_automatic_mode(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await sql(h, "UPDATE content_posts SET size_bytes=NULL WHERE id=:id", id=post["id"])
    await switch_auto(h)

    assert (await rig.engine.run_cycle()).processed == 0
    # ...but the button still works: the real file is checked once it is fetched
    await request(h, rig, post["id"])
    assert (await rig.engine.run_cycle()).done == 1
    assert rig.fetches[0]["expected_size"] is None


async def test_turning_the_switch_on_later_picks_up_what_is_waiting(ready):
    h = ready
    rig = Rig(h)
    await drive_post(h, "a.mp4")
    await drive_post(h, "b.mp4")
    assert (await rig.engine.run_cycle()).processed == 0

    await switch_auto(h, True)

    assert (await rig.engine.run_cycle()).done == 2


@pytest.mark.parametrize("provider", sorted(caption_errors.SUPPORTED_PROVIDERS))
async def test_the_automatic_mode_works_with_every_supported_provider(ready, provider):
    h = ready
    rig = Rig(h, provider=provider)
    post = await drive_post(h)
    await switch_auto(h)

    assert (await rig.engine.run_cycle()).done == 1

    [generation] = rig.generations
    assert generation["provider"] == provider
    assert (await h.post(post["id"]))["ai"]["status"] == "done"


async def test_the_automatic_mode_does_nothing_while_the_provider_is_not_supported(ready):
    h = ready
    rig = Rig(h, provider="AZURE")
    post = await drive_post(h)
    await switch_auto(h)

    assert (await rig.engine.run_cycle()).processed == 0

    assert (await h.post(post["id"]))["ai"]["status"] is None  # no failure noise
    rig.provider = None  # no settings at all
    assert (await rig.engine.run_cycle()).processed == 0
    rig.provider = {**DEFAULT_PROVIDER, "api_key": "  "}  # no key
    assert (await rig.engine.run_cycle()).processed == 0
    assert rig.fetches == []


async def test_a_queued_post_fails_when_the_provider_went_away(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    rig.provider = None

    assert (await rig.engine.run_cycle()).failed == 1

    after = await h.post(post["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("failed", "ai_not_configured")
    assert rig.fetches == []


async def test_a_queued_post_that_stopped_being_eligible_is_dropped_or_failed(ready):
    h = ready
    rig = Rig(h)
    posted = await drive_post(h, "postado.mp4")
    grew = await drive_post(h, "cresceu.mp4")
    gone = await drive_post(h, "sumiu.mp4")
    for post in (posted, grew, gone):
        await request(h, rig, post["id"])
    await h.set_status(posted["id"], "posted")
    await sql(h, "UPDATE content_posts SET duration_ms=200000 WHERE id=:id", id=grew["id"])
    await sql(h, "UPDATE content_posts SET sync_state='missing' WHERE id=:id", id=gone["id"])

    report = await rig.engine.run_cycle()

    assert rig.fetches == [] and (report.skipped, report.failed) == (1, 2)
    assert (await h.post(posted["id"]))["ai"]["status"] is None
    after = await h.post(grew["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("failed", "ai_video_too_long")
    after = await h.post(gone["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("failed", "ai_file_missing")


# --------------------------------------------------------------------------- claiming


async def test_a_post_can_only_be_claimed_once(ready):
    h = ready
    rig = Rig(h)
    other = rig.build()
    post = await drive_post(h)
    await request(h, rig, post["id"])

    first = await rig.engine._claim(post["id"])
    second = await other._claim(post["id"])

    assert isinstance(first, captions._Job) and second == "lost"
    assert (await stored(h, post["id"])).ai_status == "generating"


async def test_two_workers_never_process_the_same_video(ready):
    h = ready
    rig = Rig(h)
    other = rig.build()
    post = await drive_post(h)
    await request(h, rig, post["id"])

    reports = await asyncio.gather(rig.engine.run_cycle(), other.run_cycle())

    assert len(rig.fetches) == 1 and len(rig.generations) == 1
    assert sum(report.done for report in reports) == 1


async def test_a_retry_that_is_not_due_cannot_be_claimed(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    due = h.clock.now + timedelta(hours=1)
    await sql(h, "UPDATE content_posts SET ai_next_attempt_at=:due WHERE id=:id", id=post["id"], due=due)

    assert await rig.engine._claim(post["id"]) == "lost"
    assert (await rig.engine.run_cycle()).processed == 0

    h.clock.advance(3601)
    assert (await rig.engine.run_cycle()).done == 1


async def test_requesting_twice_queues_once_and_a_running_post_is_not_requeued(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)

    first, accepted_first = await request(h, rig, post["id"])
    second, accepted_second = await request(h, rig, post["id"])

    assert (accepted_first, accepted_second) == (True, False)
    assert first["ai"]["status"] == second["ai"]["status"] == "queued"
    claimed = await rig.engine._claim(post["id"])
    assert isinstance(claimed, captions._Job)
    third, accepted_third = await request(h, rig, post["id"])
    assert accepted_third is False and third["ai"]["status"] == "generating"


async def test_requesting_resets_a_failed_post_and_its_retry_counters(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await sql(
        h,
        "UPDATE content_posts SET ai_status='failed', ai_error='provider_rejected', "
        "ai_attempts=3, ai_next_attempt_at=:due WHERE id=:id",
        id=post["id"],
        due=h.clock.now,
    )

    queued, accepted = await request(h, rig, post["id"])

    assert accepted and queued["ai"]["status"] == "queued" and queued["ai"]["error"] is None
    row = await stored(h, post["id"])
    assert (row.ai_attempts, row.ai_next_attempt_at, row.ai_error) == (0, None, None)


async def test_requests_are_validated_before_anything_is_queued(ready):
    h = ready
    rig = Rig(h)
    shorts = await drive_post(h)
    long_video = h.fake.add_video("longo.mp4", h.tree.long_new)
    await h.sync()
    long_post = await h.post_for(long_video.id)
    async with h.session_factory() as db:
        manual = await service.create_post(db, {"format": "short", "file_name": "m.mp4"})

    for post_id, error in (
        ("nope", service.NotFound),
        (long_post["id"], service.Invalid),
        (manual["id"], service.Invalid),
    ):
        with pytest.raises(error):
            await request(h, rig, post_id)
    rig.provider = None
    with pytest.raises(service.Conflict) as unconfigured:
        await request(h, rig, shorts["id"])
    assert unconfigured.value.code == "ai_not_configured"
    assert (await h.post(shorts["id"]))["ai"]["status"] is None


# --------------------------------------------------------------------------- failures


def _failure_cases():
    long_ = "video_too_long"
    return [
        ("fetch", DriveError("x", status_code=403, reason="media_too_large"), "ai_video_too_large"),
        ("fetch", DriveError("x", status_code=403, reason="media_forbidden"), "ai_media_forbidden"),
        ("fetch", DriveError("x", reason="media_unexpected_type"), "ai_video_invalid"),
        ("fetch", DriveError("x", status_code=400), "operation_failed"),
        ("fetch", DriveNotFoundError("x", status_code=404), "ai_file_missing"),
        ("fetch", DriveError("x", reason="media_url_not_allowed"), "ai_drive_unavailable"),
        ("fetch", DriveError("x", reason="media_redirects"), "ai_drive_unavailable"),
        ("fetch", OSError("disk full"), "operation_failed"),
        ("probe", VideoRejected(long_), "ai_video_too_long"),
        ("probe", VideoRejected("video_too_large"), "ai_video_too_large"),
        ("probe", VideoRejected("video_invalid"), "ai_video_invalid"),
        ("probe", ValueError("ffprobe is not installed"), "operation_failed"),
        ("generate", ProviderFailure("provider_rejected"), "provider_rejected"),
        ("generate", ProviderFailure("provider_missing_credentials"), "ai_not_configured"),
        ("generate", ProviderFailure("operation_failed"), "operation_failed"),
        ("generate", RuntimeError("anything else"), "operation_failed"),
    ]


@pytest.mark.parametrize(("step", "error", "code"), _failure_cases())
async def test_definitive_failures_fail_the_post_at_once_and_are_not_retried(ready, step, error, code):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    rig.fail(step, error)

    report = await rig.engine.run_cycle()

    assert (report.failed, report.retried, report.done) == (1, 0, 0)
    after = await h.post(post["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("failed", code)
    row = await stored(h, post["id"])
    assert (row.ai_attempts, row.ai_next_attempt_at) == (0, None)
    assert channel_of(after, "tiktok")["description"] == ""
    assert work_dirs(rig) == []
    # nothing is tried again by itself, however long we wait
    h.clock.advance(24 * 3600)
    fetched = len(rig.fetches)
    assert (await rig.engine.run_cycle()).processed == 0 and len(rig.fetches) == fetched
    # ... until the person asks again
    rig.fail(step, None)
    await request(h, rig, post["id"])
    assert (await rig.engine.run_cycle()).done == 1


@pytest.mark.parametrize(
    ("step", "error", "code"),
    [
        ("fetch", DriveTransientError("x", status_code=503), "ai_drive_unavailable"),
        ("fetch", DriveTransientError("x", status_code=429, reason="rateLimitExceeded"), "ai_drive_unavailable"),
        ("generate", ProviderFailure("provider_rate_limited"), "provider_rate_limited"),
        ("generate", ProviderFailure("provider_unavailable"), "provider_unavailable"),
        ("generate", asyncio.TimeoutError(), "provider_unavailable"),
        ("generate", SpeechUnavailable(), "ai_speech_unavailable"),
    ],
)
async def test_transient_failures_retry_with_backoff_and_then_fail(ready, step, error, code):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    rig.fail(step, error)

    first = await rig.engine.run_cycle()
    assert (first.retried, first.failed) == (1, 0)
    row = await stored(h, post["id"])
    assert (row.ai_status, row.ai_error, row.ai_attempts) == ("queued", code, 1)
    assert service.utc(row.ai_next_attempt_at) == h.clock.now + timedelta(seconds=60)

    # not due yet: nothing runs, nothing is fetched
    calls = len(rig.fetches)
    h.clock.advance(59)
    assert (await rig.engine.run_cycle()).processed == 0 and len(rig.fetches) == calls
    h.clock.advance(1)
    assert (await rig.engine.run_cycle()).retried == 1
    row = await stored(h, post["id"])
    assert (row.ai_status, row.ai_attempts) == ("queued", 2)
    assert service.utc(row.ai_next_attempt_at) == h.clock.now + timedelta(seconds=300)

    h.clock.advance(299)
    assert (await rig.engine.run_cycle()).processed == 0
    h.clock.advance(1)
    last = await rig.engine.run_cycle()
    assert (last.failed, last.retried) == (1, 0)
    after = await h.post(post["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("failed", code)
    row = await stored(h, post["id"])
    assert (row.ai_attempts, row.ai_next_attempt_at) == (caption_errors.MAX_ATTEMPTS, None)
    h.clock.advance(24 * 3600)
    assert (await rig.engine.run_cycle()).processed == 0  # gave up for good


async def test_a_retry_after_hint_lengthens_the_wait_but_is_capped(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])

    rig.fail("fetch", DriveTransientError("x", status_code=429, retry_after=600.0))
    await rig.engine.run_cycle()
    assert service.utc((await stored(h, post["id"])).ai_next_attempt_at) == h.clock.now + timedelta(seconds=600)

    h.clock.advance(600)
    rig.fail("fetch", DriveTransientError("x", status_code=429, retry_after=86_400.0))
    await rig.engine.run_cycle()
    assert service.utc((await stored(h, post["id"])).ai_next_attempt_at) == h.clock.now + timedelta(seconds=900)


async def test_a_transient_failure_followed_by_success_finishes_cleanly(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    rig.fail("generate", ProviderFailure("provider_rate_limited"))
    await rig.engine.run_cycle()
    rig.fail("generate", None)
    h.clock.advance(60)

    assert (await rig.engine.run_cycle()).done == 1

    after = await h.post(post["id"])
    assert (after["ai"]["status"], after["ai"]["error"]) == ("done", None)
    row = await stored(h, post["id"])
    assert (row.ai_attempts, row.ai_next_attempt_at) == (0, None)


async def test_provider_text_never_reaches_the_database_or_the_logs(ready, caplog):
    h = ready
    rig = Rig(h)
    post = await drive_post(h, "segredo-cliente.mp4")
    await request(h, rig, post["id"])
    secret = "SECRET-PROVIDER-TEXT-9f31 synthetic-gemini-key"
    rig.fail("generate", RuntimeError(secret))
    caplog.set_level(logging.DEBUG)

    await rig.engine.run_cycle()

    row = await stored(h, post["id"])
    assert row.ai_error == "operation_failed"
    assert secret.split()[0] not in caplog.text and "synthetic-gemini-key" not in caplog.text
    assert "segredo-cliente" not in caplog.text
    async with h.session_factory() as db:
        values = (await db.execute(text("SELECT ai_status, ai_error FROM content_posts"))).all()
    assert all(secret.split()[0] not in str(value) for row in values for value in row)


async def test_a_non_uuid_post_id_cannot_pick_a_folder_and_fails_cleanly(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await sql(h, "UPDATE content_posts SET id='drive-1' WHERE id=:id", id=post["id"])
    await sql(h, "UPDATE content_post_channels SET post_id='drive-1' WHERE post_id=:id", id=post["id"])
    async with h.session_factory() as db:
        await captions.request_generation(db, "drive-1", load_settings=rig.load_settings)

    report = await rig.engine.run_cycle()

    assert report.failed == 1 and rig.fetches == []
    assert (await stored(h, "drive-1")).ai_error == "operation_failed"
    with pytest.raises(ValueError):
        rig.engine.work_dir("../escape")
    with pytest.raises(ValueError):
        rig.engine.work_dir("DRIVE-1")


# --------------------------------------------------------------------------- the temp folder


@pytest.mark.parametrize(
    ("step", "error"),
    [
        (None, None),
        ("fetch", DriveTransientError("x", status_code=503)),
        ("fetch", DriveError("x", reason="media_forbidden")),
        ("probe", VideoRejected("video_invalid")),
        ("generate", ProviderFailure("provider_rejected")),
        ("generate", RuntimeError("boom")),
    ],
)
async def test_the_download_folder_is_removed_whatever_happens(ready, step, error):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    folders: list[Path] = []
    rig.observers.append(lambda: [folders.append(p) for p in rig.work_root.iterdir()])
    if step:
        rig.fail(step, error)

    await rig.engine.run_cycle()

    assert folders and folders[0].name == post["id"]  # it existed while the work ran
    assert work_dirs(rig) == []
    assert not rig.engine.work_dir(post["id"]).exists()


async def test_cancelling_a_running_video_removes_its_folder_and_leaves_it_recoverable(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    entered = asyncio.Event()

    async def hang(path, **options):
        entered.set()
        await asyncio.Event().wait()

    engine = rig.build(generate=hang)
    task = asyncio.create_task(engine.run_cycle())
    await asyncio.wait_for(entered.wait(), 10)
    assert rig.engine.work_dir(post["id"]).is_dir()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert not rig.engine.work_dir(post["id"]).exists()
    assert (await stored(h, post["id"])).ai_status == "generating"
    assert await engine.recover() == 1
    assert (await stored(h, post["id"])).ai_status == "queued"
    assert (await rig.engine.run_cycle()).done == 1


# --------------------------------------------------------------------------- no write while waiting


async def test_no_database_lock_is_held_while_drive_and_gemini_are_called(ready):
    h = ready
    rig = Rig(h)
    rig.observers.append(writable_database(h))
    post = await drive_post(h)
    await request(h, rig, post["id"])

    assert (await rig.engine.run_cycle()).done == 1

    assert [step for step, _ in rig.seen_during_network] == ["fetch", "generate"]
    assert [verdict for _, verdict in rig.seen_during_network] == ["free", "free"]


async def test_no_database_lock_is_held_while_a_failing_call_is_in_flight(ready):
    h = ready
    rig = Rig(h)
    rig.observers.append(writable_database(h))
    post = await drive_post(h)
    await request(h, rig, post["id"])
    rig.fail("generate", ProviderFailure("provider_unavailable"))

    await rig.engine.run_cycle()

    assert [verdict for _, verdict in rig.seen_during_network] == ["free", "free"]


# --------------------------------------------------------------------------- Drive login


async def test_a_reconnect_flag_pauses_the_queue_without_failing_anything(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    await sql(h, "UPDATE drive_connection SET needs_reconnect=1")

    report = await rig.engine.run_cycle()

    assert report.paused and report.processed == 0 and rig.fetches == []
    assert (await h.post(post["id"]))["ai"]["status"] == "queued"
    assert (await stored(h, post["id"])).ai_attempts == 0

    await sql(h, "UPDATE drive_connection SET needs_reconnect=0")
    assert (await rig.engine.run_cycle()).done == 1


async def test_no_drive_connection_pauses_the_queue_too(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    await sql(h, "DELETE FROM drive_connection")

    report = await rig.engine.run_cycle()

    assert report.paused and rig.fetches == []
    assert (await h.post(post["id"]))["ai"]["status"] == "queued"


async def test_a_dead_login_during_the_download_requeues_and_asks_to_reconnect(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    rig.fail("fetch", DriveAuthError("x", status_code=401))

    report = await rig.engine.run_cycle()

    assert report.paused
    row = await stored(h, post["id"])
    assert (row.ai_status, row.ai_error, row.ai_attempts) == ("queued", None, 0)
    assert (await h.connection()).needs_reconnect is True
    assert (await rig.engine.run_cycle()).paused  # now paused up front

    await sql(h, "UPDATE drive_connection SET needs_reconnect=0")
    rig.fail("fetch", None)
    assert (await rig.engine.run_cycle()).done == 1


# --------------------------------------------------------------------------- startup and loop


async def test_recovery_requeues_interrupted_work_and_clears_leftovers(ready):
    h = ready
    rig = Rig(h)
    stuck = await drive_post(h, "preso.mp4")
    waiting = await drive_post(h, "espera.mp4")
    await sql(h, "UPDATE content_posts SET ai_status='generating' WHERE id=:id", id=stuck["id"])
    await sql(
        h,
        "UPDATE content_posts SET ai_status='failed', ai_error='provider_rejected' WHERE id=:id",
        id=waiting["id"],
    )
    leftover = rig.work_root / stuck["id"]
    leftover.mkdir(parents=True)
    (leftover / "video.mp4").write_bytes(b"half a video")
    rig.manifest_dir.mkdir(parents=True)
    record = rig.manifest_dir / f"remote-captions-{stuck['id']}.json"
    record.write_text(json.dumps({"name": "files/x", "credential_ref": "ref-x"}))

    assert await rig.engine.recover() == 1

    assert (await stored(h, stuck["id"])).ai_status == "queued"
    assert (await stored(h, waiting["id"])).ai_status == "failed"  # only generating is touched
    assert not leftover.exists()
    assert record.exists()  # a pending remote deletion is not ours to sweep
    assert (await rig.engine.run_cycle()).done == 1


async def test_the_upload_record_outlives_the_download_folder(ready):
    """A failed remote delete is retried from the record, so it must not be removed with the
    temporary folder (it lives in the business ``_cleanup`` folder)."""
    h = ready
    rig = Rig(h, api_key_credential_ref="a" * 36)
    post = await drive_post(h)
    await request(h, rig, post["id"])

    async def leave_a_record(path, **options):
        options["manifest"].parent.mkdir(parents=True, exist_ok=True)
        options["manifest"].write_text(json.dumps({"name": "files/x", "credential_ref": options["credential_ref"]}))
        raise ProviderFailure("provider_unavailable")

    engine = rig.build(generate=leave_a_record)

    assert (await engine.run_cycle()).retried == 1

    record = rig.manifest_dir / f"remote-captions-{post['id']}.json"
    assert json.loads(record.read_text()) == {"name": "files/x", "credential_ref": "a" * 36}
    assert not engine.work_dir(post["id"]).exists()


async def test_a_finished_sync_wakes_the_worker_without_blocking_the_sync(ready):
    h = ready
    rig = Rig(h)
    rig.engine._wake.clear()
    gate = asyncio.Event()

    async def slow_listener() -> None:
        await gate.wait()  # never released: the sync must not wait for it

    h.engine.add_sync_listener(slow_listener)
    h.fake.add_video("a.mp4", h.tree.short_new)

    outcome = await asyncio.wait_for(h.sync(), 10)

    assert outcome.ok
    await asyncio.sleep(0)
    assert rig.engine._wake.is_set()
    gate.set()
    await h.engine.drain()


async def test_a_failing_sync_listener_does_not_break_the_sync(ready):
    h = ready

    def broken() -> None:
        raise RuntimeError("boom")

    h.engine.add_sync_listener(broken)
    h.fake.add_video("a.mp4", h.tree.short_new)

    assert (await h.sync()).ok
    await h.engine.drain()


async def test_the_loop_waits_recovers_then_works_and_idles():
    """``run_forever``: startup delay, recovery, a cycle, then the poll interval."""
    # built without the harness on purpose: only the loop's own sequencing is under test
    sleeps: list[float] = []
    steps: list[str] = []

    class Stub(CaptionEngine):
        async def recover(self) -> int:
            steps.append("recover")
            return 0

        async def run_cycle(self):
            steps.append("cycle")
            return captions.CaptionReport()

        async def _seconds_until_due(self):
            return None

    class Drive:
        user_id = "drive-owner"
        cache_dir = Path(".")

        def add_sync_listener(self, listener): ...

        def remove_sync_listener(self, listener): ...

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise asyncio.CancelledError

    engine = Stub("drive-owner", None, Drive(), sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await engine.run_forever()

    assert steps == ["recover", "cycle", "cycle"]
    assert sleeps == [captions.STARTUP_DELAY_SECONDS, captions.IDLE_POLL_SECONDS, captions.IDLE_POLL_SECONDS]


async def test_the_loop_sleeps_until_a_retry_is_due_when_that_is_sooner_than_the_poll(ready):
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])
    rig.fail("generate", ProviderFailure("provider_unavailable"))
    await rig.engine.run_cycle()

    assert await rig.engine._seconds_until_due() == 60.0
    h.clock.advance(45)
    assert await rig.engine._seconds_until_due() == 15.0

    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError

    engine = rig.build(sleep=sleep)
    with pytest.raises(asyncio.CancelledError):
        await engine.run_forever()  # startup delay, a cycle with nothing due, then the wait

    assert sleeps == [captions.STARTUP_DELAY_SECONDS, 15.0]
    h.clock.advance(100)
    assert await rig.engine._seconds_until_due() == 0.0


async def test_start_and_stop_manage_one_task_and_the_sync_listener(ready):
    h = ready
    rig = Rig(h)
    sleeps: list[float] = []
    release = asyncio.Event()

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        await release.wait()

    engine = rig.build(sleep=sleep)
    engine.start()
    first = engine._loop_task
    engine.start()  # idempotent
    assert engine._loop_task is first
    await asyncio.sleep(0.05)
    assert sleeps == [captions.STARTUP_DELAY_SECONDS]

    await engine.stop()

    assert engine._loop_task is None and first.cancelled()
    assert engine.wake not in h.engine._sync_listeners


async def test_the_sync_creating_posts_does_not_start_any_work_on_its_own(ready):
    """Importing new videos never calls Drive's media route or Gemini unless asked."""
    h = ready
    rig = Rig(h)
    h.fake.add_video("a.mp4", h.tree.short_new)

    await h.sync()
    await h.engine.drain()

    assert rig.fetches == [] and h.fake.media_requests() == []
    assert (await h.posts())[0]["ai"]["status"] is None


async def test_fields_are_written_in_the_posts_channels_only(ready):
    """A channel row removed while the model worked is not recreated by the result."""
    h = ready
    rig = Rig(h)
    post = await drive_post(h)
    await request(h, rig, post["id"])

    async def delete_during_generation(path, **options):
        async with h.session_factory() as db:
            await service.delete_channel(db, post["id"], "instagram_reels")
        return GOOD, {}

    engine = rig.build(generate=delete_during_generation)

    assert (await engine.run_cycle()).done == 1

    after = await h.post(post["id"])
    assert [channel["platform"] for channel in after["channels"]] == ["tiktok", "youtube_shorts"]
    async with h.session_factory() as db:
        rows = (await db.scalars(select(ContentPostChannel).where(ContentPostChannel.post_id == post["id"]))).all()
    assert len(rows) == 2


# --------------------------------------------------------------------------- provider routing
#
# (Rebuilt: the block of tests that used these helpers was lost with the desktop working tree; they check
# what ``_default_generate`` and ``load_provider`` promise.)

PROBE = {"duration": 30.0, "width": 1080, "height": 1920, "has_audio": True}
GOOGLE_OPTIONS = {
    "api_key": "synthetic-key",
    "model": "synthetic-model",
    "prompt": "synthetic prompt",
    "temperature": 0.4,
    "manifest": Path("work") / "remote-captions.json",
    "credential_ref": "synthetic-reference",
}
OTHER_PROVIDERS = sorted(caption_errors.SUPPORTED_PROVIDERS - {caption_errors.GOOGLE})


class Captioners:
    """Stands in for the two real captioners and records what the dispatcher sent each of them."""

    def __init__(self, monkeypatch) -> None:
        from trymypost_ai.integrations import frame_captions, video_captions

        self.video: list[tuple[Path, dict]] = []
        self.frames: list[tuple[Path, dict]] = []

        async def whole_video(path, **options):
            self.video.append((path, options))
            return "whole-video-result"

        async def from_frames(path, **options):
            self.frames.append((path, options))
            return "frames-result"

        monkeypatch.setattr(video_captions, "generate_captions", whole_video)
        monkeypatch.setattr(frame_captions, "generate_captions_from_frames", from_frames)


async def test_google_gets_the_whole_video_and_nothing_else(monkeypatch):
    captioners = Captioners(monkeypatch)
    video = Path("work") / "video.mp4"

    result = await captions._default_generate(
        video, provider="GOOGLE", language="pt", probe=PROBE, model_dir=Path("cache") / "whisper", **GOOGLE_OPTIONS
    )

    assert result == "whole-video-result"
    assert captioners.video == [(video, GOOGLE_OPTIONS)]  # no speech language, probe or model folder leak in
    assert captioners.frames == []


@pytest.mark.parametrize("provider", OTHER_PROVIDERS)
async def test_every_other_provider_gets_frames_and_the_local_transcript_never_the_video(monkeypatch, provider):
    captioners = Captioners(monkeypatch)
    video = Path("work") / "video.mp4"
    model_dir = Path("cache") / "whisper"

    result = await captions._default_generate(
        video, provider=provider, language="pt", probe=PROBE, model_dir=model_dir, **GOOGLE_OPTIONS
    )

    assert result == "frames-result"
    assert captioners.video == []
    [(path, sent)] = captioners.frames
    assert path == video
    assert sent == {
        "provider": provider,
        "api_key": GOOGLE_OPTIONS["api_key"],
        "model": GOOGLE_OPTIONS["model"],
        "prompt": GOOGLE_OPTIONS["prompt"],
        "temperature": GOOGLE_OPTIONS["temperature"],
        "language": "pt",
        "workdir": video.parent,
        "duration_s": 30.0,
        "has_audio": True,
        "model_dir": model_dir,
    }  # and neither the Gemini upload manifest nor its credential reference


async def test_the_provider_has_no_default_so_a_forgetful_call_fails_instead_of_choosing(monkeypatch):
    captioners = Captioners(monkeypatch)

    with pytest.raises(TypeError):
        await captions._default_generate(Path("work") / "video.mp4", **GOOGLE_OPTIONS)

    assert captioners.video == [] and captioners.frames == []


@pytest.mark.parametrize("provider", ["MISTRAL", "", "google", "OLLAMA"])
async def test_an_unsupported_provider_is_refused_before_any_video_is_sent(monkeypatch, provider):
    captioners = Captioners(monkeypatch)

    with pytest.raises(ProviderFailure) as refused:
        await captions._default_generate(Path("work") / "video.mp4", provider=provider, **GOOGLE_OPTIONS)

    assert refused.value.code == "provider_missing_credentials"
    assert captioners.video == [] and captioners.frames == []


@pytest.mark.parametrize(
    ("probe", "expected"),
    [
        (PROBE, (30.0, True)),
        ({"duration": 12, "has_audio": False}, (12.0, False)),
        ({"duration": "30", "has_audio": "yes"}, (None, None)),  # wrong types are "not said", not trusted
        ({"duration": True, "has_audio": 1}, (None, None)),
        ({"duration": float("nan")}, (None, None)),
        ({"duration": float("inf")}, (None, None)),
        ({"duration": 0}, (None, None)),
        ({"duration": -3}, (None, None)),
        ({}, (None, None)),
        (None, (None, None)),
        ("30", (None, None)),
    ],
)
def test_the_probe_answer_is_read_defensively(probe, expected):
    assert captions._probe_facts(probe) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("pt-BR", "pt"), ("pt", "pt"), ("PT_br", "pt"), ("en-US", "en"), ("en_GB", "en"), ("fr-FR", None),
     ("", None), (None, None), ("  ", None), (123, None)],
)
def test_the_speech_language_comes_from_the_app_language(value, expected):
    assert captions.speech_language(value) == expected


def _settings(**overrides):
    from types import SimpleNamespace

    values = {"provider": "openai", "api_key": "k", "model_name": "m", "temperature": 0.7,
              "api_key_credential_ref": "ref", "language": "pt-BR", **overrides}
    return SimpleNamespace(**values)


async def _load(settings):
    async def hook(db):
        if isinstance(settings, BaseException):
            raise settings
        return settings

    return await captions.load_provider(None, hook)


async def test_the_provider_comes_from_the_settings_with_the_name_upper_cased():
    config = await _load(_settings())

    assert (config.provider, config.model, config.api_key, config.credential_ref) == ("OPENAI", "m", "k", "ref")
    assert config.language == "pt" and config.temperature == 0.7
    assert "k" not in repr(config).replace("api_key", "")  # the key never shows in a repr


@pytest.mark.parametrize(
    "overrides",
    [{"provider": "mistral"}, {"provider": ""}, {"api_key": ""}, {"api_key": "   "}, {"api_key": None},
     {"model_name": ""}, {"model_name": None}],
)
async def test_ai_is_not_usable_without_a_supported_provider_a_key_and_a_model(overrides):
    assert await _load(_settings(**overrides)) is None


async def test_ai_is_not_usable_without_settings_or_when_the_credential_store_fails():
    from trymypost_ai.infrastructure.credentials import CredentialStoreError

    assert await _load(None) is None
    assert await _load(CredentialStoreError("locked")) is None


@pytest.mark.parametrize(("raw", "expected"), [(5, 1.0), (-1, 0.0), ("0.3", 0.3), ("high", 0.7), (None, 0.7)])
async def test_the_temperature_is_bounded_and_defaults_when_unreadable(raw, expected):
    assert (await _load(_settings(temperature=raw))).temperature == expected


async def test_configured_provider_never_fails_the_request_it_decorates():
    async def broken(db):
        raise RuntimeError("database is locked")

    assert await captions.configured_provider(None, broken) is None

    async def fine(db):
        return _settings(provider="nvidia")

    assert await captions.configured_provider(None, fine) == "NVIDIA"


def test_the_dispatcher_only_passes_what_the_real_frames_function_accepts(monkeypatch):
    """Guards against drifting from ``integrations.frame_captions`` (read with ``ast``: no heavy
    import). Every keyword the dispatcher sends must be a parameter, and every required
    parameter must be sent."""
    import ast
    import asyncio
    import importlib.util

    spec = importlib.util.find_spec("trymypost_ai.integrations.frame_captions")
    if spec is None or spec.origin is None:
        pytest.skip("integrations.frame_captions is not there yet")
    tree = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "generate_captions_from_frames"
    )
    arguments = function.args
    names = {arg.arg for arg in [*arguments.args, *arguments.kwonlyargs]}
    required = {arg.arg for arg in arguments.args[: len(arguments.args) - len(arguments.defaults)]}
    required |= {
        arg.arg for arg, default in zip(arguments.kwonlyargs, arguments.kw_defaults) if default is None
    }
    captioners = Captioners(monkeypatch)

    asyncio.run(
        captions._default_generate(
            Path("work") / "video.mp4", provider="NVIDIA", language="pt", probe=PROBE,
            model_dir=Path("cache") / "whisper", **GOOGLE_OPTIONS,
        )
    )

    [(path, sent)] = captioners.frames
    assert set(sent) <= names - {"video"}, set(sent) - names
    assert required - {"video"} <= set(sent), required - set(sent)
