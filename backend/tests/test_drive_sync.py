"""Drive -> organizer synchronisation: import, incremental changes, reconciliation, loop.

FakeDrive behind httpx.MockTransport, the in-memory credential store, an injected clock and a
recording sleep: no network, no keyring, nothing really waits.
"""
from __future__ import annotations

import asyncio
import re
from datetime import timedelta

import pytest

from tests.fakes.drive_fake import _make_png
from tests.fakes.drive_harness import (  # noqa: F401
    ACCESS_TOKEN,
    CLIENT_SECRET,
    REFRESH_TOKEN,
    Harness,
    harness,
    ready,
    schema_template,
)
from trymypost_ai.application.organizer import drive_state, service
from trymypost_ai.application.organizer.drive_engine import (
    DriveSyncEngine,
    error_code,
    is_loop_enabled,
    next_delay,
)
from trymypost_ai.integrations.drive import DriveTransientError

SHORT_CHANNELS = ["tiktok", "instagram_reels", "youtube_shorts"]
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


async def status_of(h: Harness) -> dict:
    async with h.session_factory() as db:
        return await h.engine.status(db)


async def raw_parent(h: Harness, post: dict) -> str | None:
    return (await h.raw_post(post["id"])).drive_parent_id


async def fill_copy(h: Harness, post_id: str, platform: str = "tiktok", text: str = "meu texto") -> None:
    async with h.session_factory() as db:
        await service.upsert_channel(db, post_id, platform, {"description": text})


async def cursor(h: Harness) -> str | None:
    state = await h.sync_state()
    return state.changes_page_token if state else None


# --------------------------------------------------------------------------- initial import


async def test_initial_import_creates_posts_from_both_unposted_folders(ready):
    h = ready
    short = h.fake.add_video(
        "curto.mp4", h.tree.short_new, duration_ms=45_000, width=1080, height=1920, size=7_000_000
    )
    long = h.fake.add_video(
        "longo.mp4", h.tree.long_new, duration_ms=600_000, width=1920, height=1080, size=90_000_000
    )
    h.fake.add_file("notas.txt", h.tree.short_new, mime_type="text/plain")  # not a video
    h.fake.add_folder("subpasta", h.tree.short_new)  # not a video either

    outcome = await h.sync()

    assert outcome.ok and outcome.report.mode == "full" and outcome.report.created == 2
    posts = {post["drive_file_id"]: post for post in await h.posts()}
    assert set(posts) == {short.id, long.id}

    post = posts[short.id]
    assert (post["format"], post["status"], post["source"], post["sync_state"]) == (
        "short", "new", "drive", "ok"
    )
    assert (post["file_name"], post["mime_type"], post["size_bytes"]) == ("curto.mp4", "video/mp4", 7_000_000)
    assert (post["duration_ms"], post["width"], post["height"]) == (45_000, 1080, 1920)
    assert [channel["platform"] for channel in post["channels"]] == SHORT_CHANNELS
    assert all(channel["status"] == "pending" for channel in post["channels"])
    assert post["scheduled_at"] is None and post["posted_at"] is None and post["has_thumbnail"] is True
    assert await raw_parent(h, post) == h.tree.short_new

    other = posts[long.id]
    assert (other["format"], other["status"]) == ("long", "new")
    assert [channel["platform"] for channel in other["channels"]] == ["youtube"]
    assert await raw_parent(h, other) == h.tree.long_new

    state = await h.sync_state()
    assert state.changes_page_token and state.last_sync_at is not None and state.last_error is None
    assert (state.last_import_count, state.last_import_at is not None) == (2, True)
    # the sync is strictly read-only against Drive
    assert h.writes() == []


async def test_initial_import_uses_the_configured_default_channels(ready):
    h = ready
    await h.configure(default_channels={"short": ["tiktok"], "long": ["youtube"]})
    h.fake.add_video("a.mp4", h.tree.short_new)

    await h.sync()

    [post] = await h.posts()
    assert [channel["platform"] for channel in post["channels"]] == ["tiktok"]


async def test_initial_import_brings_already_posted_videos_as_posted(ready):
    h = ready
    old = h.fake.add_video("antigo.mp4", h.tree.short_posted)
    old_long = h.fake.add_video("antigo-longo.mp4", h.tree.long_posted)
    fresh = h.fake.add_video("novo.mp4", h.tree.short_new)

    await h.sync()

    posts = {post["drive_file_id"]: post for post in await h.posts()}
    assert set(posts) == {old.id, old_long.id, fresh.id}
    posted = posts[old.id]
    assert posted["status"] == "posted" and posted["posted_at"] is None
    assert [channel["status"] for channel in posted["channels"]] == ["posted"] * 3
    assert all(channel["posted_at"] is None for channel in posted["channels"])
    assert await raw_parent(h, posted) == h.tree.short_posted
    assert posts[old_long.id]["status"] == "posted" and posts[old_long.id]["format"] == "long"
    assert posts[fresh.id]["status"] == "new"


async def test_already_posted_videos_are_ignored_when_the_option_is_off(ready):
    h = ready
    await h.configure(import_already_posted=False)
    h.fake.add_video("antigo.mp4", h.tree.short_posted)
    keep = h.fake.add_video("novo.mp4", h.tree.short_new)

    await h.sync()

    assert [post["drive_file_id"] for post in await h.posts()] == [keep.id]

    # turning it on later resets the cursor so the next run imports them
    await h.configure(import_already_posted=True)
    assert await cursor(h) is None
    await h.sync()
    assert len(await h.posts()) == 2


async def test_posted_import_without_default_channels_still_derives_posted(ready):
    h = ready
    await h.configure(default_channels={"short": [], "long": []})
    h.fake.add_video("antigo.mp4", h.tree.short_posted)

    await h.sync()

    [post] = await h.posts()
    assert post["status"] == "posted" and post["channels"]


async def test_too_fresh_files_are_skipped_then_imported_on_the_next_run(ready):
    h = ready
    video = h.fake.add_video("subindo.mp4", h.tree.short_new)
    h.clock.now = h.fake.get(video.id).modified_time + timedelta(seconds=10)

    first = await h.sync()

    assert first.ok and first.report.created == 0 and first.report.deferred == 1
    assert await h.posts() == []
    # Not stored: a cursor taken now would never deliver this file (it changed before it).
    assert await cursor(h) is None
    assert (await status_of(h))["last_import"] is None

    h.clock.advance(31)
    second = await h.sync()

    assert second.report.created == 1 and second.report.deferred == 0
    assert (await h.post_for(video.id))["status"] == "new"
    assert await cursor(h) is not None
    assert (await status_of(h))["last_import"]["count"] == 1


async def test_a_file_exactly_at_the_freshness_edge_is_imported(ready):
    h = ready
    video = h.fake.add_video("ok.mp4", h.tree.short_new)
    h.clock.now = h.fake.get(video.id).modified_time + timedelta(seconds=30)

    assert (await h.sync()).report.created == 1


async def test_reimporting_is_idempotent_and_keeps_user_edits(ready):
    h = ready
    video = h.fake.add_video("a.mp4", h.tree.short_new)
    h.fake.add_video("b.mp4", h.tree.long_new)
    await h.sync()
    post = await h.post_for(video.id)
    await fill_copy(h, post["id"], "tiktok", "legenda editada")
    async with h.session_factory() as db:
        await service.update_post(db, post["id"], {"notes": "minhas notas"})
    before = {item["id"] for item in await h.posts()}

    async with h.session_factory() as db:
        await drive_state.reset_cursor(db)
        await db.commit()
    again = await h.sync()

    assert again.report.mode == "full" and again.report.full_reason == "no_cursor"
    assert again.report.created == 0
    after = await h.posts()
    assert {item["id"] for item in after} == before and len(after) == 2
    edited = await h.post(post["id"])
    assert edited["notes"] == "minhas notas"
    assert next(c for c in edited["channels"] if c["platform"] == "tiktok")["description"] == "legenda editada"
    assert edited["status"] == "draft"
    assert (await status_of(h))["last_import"]["count"] == 2  # the run that imported them


async def test_import_keeps_drive_listing_order_for_created_at(ready):
    h = ready
    names = ["um.mp4", "dois.mp4", "tres.mp4"]
    for name in names:
        h.fake.add_video(name, h.tree.short_new)

    await h.sync()

    rows = [(await h.raw_post(post["id"])).created_at for post in await h.posts()]
    by_created = sorted(zip(rows, [post["file_name"] for post in await h.posts()]))
    assert [name for _, name in by_created] == names


async def test_changing_the_folder_mapping_resets_the_cursor(ready):
    h = ready
    h.fake.add_video("a.mp4", h.tree.short_new)
    await h.sync()
    assert await cursor(h) is not None

    # same mapping again: the cursor stays
    await h.configure()
    assert await cursor(h) is not None

    other = h.fake.add_folder("Outra pasta")
    await h.configure(folders=h.folders_setting(short_unposted={"id": other.id, "name": "Outra"}))
    assert await cursor(h) is None


async def test_the_same_folder_in_two_roles_is_rejected(ready):
    h = ready
    async with h.session_factory() as db:
        data = await service.get_settings(db)
        data["folders"] = h.folders_setting(short_posted={"id": h.tree.short_new, "name": "dup"})
        with pytest.raises(service.Invalid) as caught:
            await service.save_settings(db, data)
    assert caught.value.code == "duplicate_folder"


async def test_unconfigured_folders_do_not_sync(harness):
    h = harness
    await h.connect()
    h.fake.add_video("a.mp4", h.tree.short_new)
    await h.configure(folders={"short_unposted": {"id": h.tree.short_new, "name": "x"}})

    outcome = await h.sync()

    assert outcome.status == "not_configured"
    assert await h.posts() == []
    assert (await status_of(h))["state"] == "not_configured"
    assert h.fake.requests == []


# --------------------------------------------------------------------------- incremental


async def imported(h: Harness, name: str = "a.mp4", folder: str | None = None):
    video = h.fake.add_video(name, folder or h.tree.short_new)
    await h.sync()
    return video, await h.post_for(video.id)


async def test_incremental_run_imports_new_videos_and_only_reads_changes(ready):
    h = ready
    await imported(h)
    h.fake.clear_requests()
    new = h.fake.add_video("novo.mp4", h.tree.long_new)

    outcome = await h.sync()

    assert outcome.report.mode == "incremental" and outcome.report.created == 1
    assert (await h.post_for(new.id))["format"] == "long"
    assert h.fake.requests_to("GET", "/changes") and not h.fake.requests_to("GET", "/files")
    assert h.writes() == []


async def test_a_quiet_incremental_run_changes_nothing(ready):
    h = ready
    await imported(h)
    before = await h.posts()

    outcome = await h.sync()

    assert outcome.report.mode == "incremental"
    assert (outcome.report.created, outcome.report.updated, outcome.report.marked_posted) == (0, 0, 0)
    assert await h.posts() == before
    assert (await status_of(h))["last_import"]["count"] == 1  # still the original import


async def test_rename_updates_only_the_file_name(ready):
    h = ready
    video, post = await imported(h)
    await fill_copy(h, post["id"], "tiktok", "texto que fica")
    before = await h.post(post["id"])
    h.fake.rename(video.id, "renomeado.mp4")

    await h.sync()

    after = await h.post(post["id"])
    assert after["file_name"] == "renomeado.mp4"
    assert after["channels"] == before["channels"]
    assert (after["status"], after["notes"], after["scheduled_at"]) == (
        before["status"], before["notes"], before["scheduled_at"]
    )
    assert after["sync_state"] == "ok"


async def test_trash_marks_missing_and_keeps_the_post_and_its_copy(ready):
    h = ready
    video, post = await imported(h)
    await fill_copy(h, post["id"])
    h.fake.trash(video.id)

    outcome = await h.sync()

    assert outcome.report.missing == 1
    missing = await h.post(post["id"])
    assert missing["sync_state"] == "missing"
    assert next(c for c in missing["channels"] if c["platform"] == "tiktok")["description"] == "meu texto"


async def test_restoring_a_trashed_file_brings_the_post_back(ready):
    h = ready
    video, post = await imported(h)
    h.fake.trash(video.id)
    await h.sync()
    assert (await h.post(post["id"]))["sync_state"] == "missing"

    h.fake.untrash(video.id)
    outcome = await h.sync()

    assert outcome.report.restored == 1
    assert (await h.post(post["id"]))["sync_state"] == "ok"
    assert len(await h.posts()) == 1  # no duplicate


async def test_permanently_deleted_file_marks_missing_and_allows_deleting_the_post(ready):
    h = ready
    video, post = await imported(h)
    h.fake.delete(video.id)

    await h.sync()

    assert (await h.post(post["id"]))["sync_state"] == "missing"
    async with h.session_factory() as db:
        await service.delete_post(db, post["id"])  # only allowed because it is missing
    assert await h.posts() == []


async def test_a_linked_post_that_is_not_missing_still_cannot_be_deleted(ready):
    h = ready
    _, post = await imported(h)
    async with h.session_factory() as db:
        with pytest.raises(service.Conflict) as caught:
            await service.delete_post(db, post["id"])
    assert caught.value.code == "drive_linked"


async def test_external_move_to_posted_marks_the_post_posted(ready):
    h = ready
    video, post = await imported(h)
    h.fake.move(video.id, h.tree.short_posted)

    outcome = await h.sync()

    assert outcome.report.marked_posted == 1
    posted = await h.post(post["id"])
    assert posted["status"] == "posted" and posted["posted_at"] is not None
    assert all(c["status"] == "posted" and c["posted_at"] for c in posted["channels"])
    assert posted["sync_state"] == "ok"
    assert await raw_parent(h, posted) == h.tree.short_posted
    # the app did not move anything itself, and queued nothing
    assert h.writes() == [] and await h.jobs() == []


async def test_external_move_back_to_unposted_returns_to_draft(ready):
    h = ready
    video, post = await imported(h)
    h.fake.move(video.id, h.tree.short_posted)
    await h.sync()

    h.fake.move(video.id, h.tree.short_new)
    outcome = await h.sync()

    assert outcome.report.marked_unposted == 1
    back = await h.post(post["id"])
    assert back["status"] == "draft" and back["posted_at"] is None
    assert all(c["status"] == "pending" and c["posted_at"] is None for c in back["channels"])
    assert await raw_parent(h, back) == h.tree.short_new


async def test_external_move_back_returns_to_scheduled_when_a_schedule_survives(ready):
    h = ready
    video, post = await imported(h)
    await h.set_status(post["id"], "scheduled", scheduled_at=h.clock.now + timedelta(days=2))
    h.fake.move(video.id, h.tree.short_posted)
    await h.sync()
    assert (await h.post(post["id"]))["status"] == "posted"

    h.fake.move(video.id, h.tree.short_new)
    await h.sync()

    back = await h.post(post["id"])
    assert back["status"] == "scheduled" and back["scheduled_at"] is not None


async def test_external_move_does_not_overwrite_user_copy(ready):
    h = ready
    video, post = await imported(h)
    await fill_copy(h, post["id"], "tiktok", "texto")
    h.fake.move(video.id, h.tree.short_posted)

    await h.sync()

    posted = await h.post(post["id"])
    assert next(c for c in posted["channels"] if c["platform"] == "tiktok")["description"] == "texto"


async def test_moving_a_file_out_of_the_mapped_folders_marks_it_detached(ready):
    h = ready
    video, post = await imported(h)
    h.fake.move(video.id, "root")

    outcome = await h.sync()

    assert outcome.report.detached == 1
    detached = await h.post(post["id"])
    assert detached["sync_state"] == "detached" and detached["status"] == "new"
    assert h.writes() == []  # nothing is moved on the user's behalf
    assert await raw_parent(h, detached) == h.tree.short_new  # last known place is kept

    h.fake.move(video.id, h.tree.short_new)
    await h.sync()
    assert (await h.post(post["id"]))["sync_state"] == "ok"


async def test_moving_a_file_to_the_other_formats_folder_detaches_and_keeps_the_format(ready):
    h = ready
    video, post = await imported(h)
    h.fake.move(video.id, h.tree.long_new)

    await h.sync()

    moved = await h.post(post["id"])
    assert moved["format"] == "short" and moved["sync_state"] == "detached"
    assert len(await h.posts()) == 1  # not re-imported as a long video


async def test_unknown_video_added_to_a_posted_folder_is_imported_as_posted(ready):
    h = ready
    await imported(h)
    extra = h.fake.add_video("ja-postado.mp4", h.tree.long_posted)

    await h.sync()

    post = await h.post_for(extra.id)
    assert post["status"] == "posted" and post["format"] == "long"


async def test_non_video_and_foreign_files_in_the_feed_are_ignored(ready):
    h = ready
    await imported(h)
    h.fake.add_file("planilha.xlsx", h.tree.short_new, mime_type="application/vnd.ms-excel")
    other = h.fake.add_folder("Pasta qualquer")
    h.fake.add_video("outro-lugar.mp4", other.id)

    outcome = await h.sync()

    assert outcome.report.created == 0 and len(await h.posts()) == 1


async def test_a_video_in_two_runs_of_changes_is_never_duplicated(ready):
    h = ready
    video, _ = await imported(h)
    for index in range(3):
        h.fake.rename(video.id, f"v{index}.mp4")
    await h.sync()

    assert len(await h.posts()) == 1
    assert (await h.post_for(video.id))["file_name"] == "v2.mp4"


async def test_multi_page_changes_are_all_applied_and_the_cursor_advances(ready):
    h = ready
    await imported(h)
    h.fake.page_size_limit = 2
    for index in range(5):
        h.fake.add_video(f"lote-{index}.mp4", h.tree.short_new)

    outcome = await h.sync()

    assert outcome.report.created == 5 and len(await h.posts()) == 6
    again = await h.sync()
    assert again.report.created == 0 and again.report.updated == 0


async def test_the_cursor_is_persisted_only_after_its_page_was_applied(ready):
    h = ready
    await imported(h)
    h.fake.page_size_limit = 2
    for index in range(4):
        h.fake.add_video(f"lote-{index}.mp4", h.tree.short_new)
    before = await cursor(h)

    client = await h.engine._client_for(await h.connection())
    original = client.list_changes
    calls = 0

    async def flaky(token):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise DriveTransientError("boom", status_code=503)
        return await original(token)

    client.list_changes = flaky
    failed = await h.sync()

    assert failed.status == "error"
    assert len(await h.posts()) == 1 + 2  # the first page (2 files) was applied and kept
    middle = await cursor(h)
    assert middle is not None and middle != before  # advanced exactly to the second page

    client.list_changes = original
    done = await h.sync()
    assert done.ok and done.report.created == 2 and len(await h.posts()) == 5


async def test_a_change_for_a_file_still_uploading_is_read_again_next_run(ready):
    h = ready
    await imported(h)
    before = await cursor(h)
    video = h.fake.add_video("subindo.mp4", h.tree.short_new)
    h.clock.now = h.fake.get(video.id).modified_time + timedelta(seconds=5)

    first = await h.sync()

    assert first.report.deferred == 1 and first.report.created == 0
    assert await cursor(h) == before  # held, so the change is delivered again

    h.clock.advance(60)
    second = await h.sync()
    assert second.report.created == 1 and await cursor(h) != before


# --------------------------------------------------------------------------- expired cursor


@pytest.mark.parametrize("how", ["410", "400"])
async def test_an_expired_or_invalid_cursor_triggers_a_full_import(ready, how):
    h = ready
    video, post = await imported(h)
    # While the cursor was unusable: one file arrived, one was trashed, one deleted for good.
    gone = h.fake.add_video("apagado.mp4", h.tree.short_new)
    await h.sync()
    h.fake.add_video("chegou.mp4", h.tree.long_new)
    h.fake.trash(video.id)
    h.fake.delete(gone.id)
    if how == "410":
        h.fake.expire_page_tokens()
    else:
        h.fake.fail_next(400, reason="invalid", path_contains="/changes", times=1)

    outcome = await h.sync()

    assert outcome.ok and outcome.report.mode == "full" and outcome.report.full_reason == "token_expired"
    assert outcome.report.created == 1
    assert (await h.post(post["id"]))["sync_state"] == "missing"  # found by verifying, not by changes
    assert (await h.post_for(gone.id))["sync_state"] == "missing"
    assert len(await h.posts()) == 3
    # and the new cursor works for the next incremental run
    nxt = await h.sync()
    assert nxt.report.mode == "incremental" and nxt.report.created == 0


async def test_full_import_applies_an_external_move_missed_while_blind(ready):
    h = ready
    video, post = await imported(h)
    h.fake.move(video.id, h.tree.short_posted)
    h.fake.expire_page_tokens()

    outcome = await h.sync()

    assert outcome.report.mode == "full" and outcome.report.marked_posted == 1
    assert (await h.post(post["id"]))["status"] == "posted"


async def test_full_import_detaches_a_file_that_left_the_folders(ready):
    h = ready
    video, post = await imported(h)
    h.fake.move(video.id, "root")
    h.fake.expire_page_tokens()

    await h.sync()

    assert (await h.post(post["id"]))["sync_state"] == "detached"


# --------------------------------------------------------------------------- serialization


async def test_concurrent_sync_requests_are_serialized(ready):
    h = ready
    for index in range(6):
        h.fake.add_video(f"v{index}.mp4", h.tree.short_new, thumbnail=False)

    first, second = await asyncio.gather(h.engine.run_sync(), h.engine.run_sync())

    assert first.ok and second.ok
    assert len(await h.posts()) == 6  # no duplicates, even though both were requested at once
    assert h.max_in_flight == 1  # never two Drive requests at the same time
    assert {first.report.mode, second.report.mode} == {"full", "incremental"}
    assert first.report.created + second.report.created == 6


async def test_trigger_sync_coalesces_and_reports_syncing(ready):
    h = ready
    h.fake.add_video("a.mp4", h.tree.short_new)

    assert h.engine.trigger_sync() is True
    assert h.engine.is_syncing is True
    assert (await status_of(h))["state"] == "syncing"
    assert h.engine.trigger_sync() is False  # already waiting to run

    await h.engine.drain()

    assert h.engine.is_syncing is False
    assert (await status_of(h))["state"] == "idle"
    assert len(await h.posts()) == 1


# --------------------------------------------------------------------------- thumbnails


async def test_thumbnails_are_cached_as_post_uuid_jpegs_under_the_cache_dir(ready):
    h = ready
    video = h.fake.add_video("a.mp4", h.tree.short_new)

    await h.sync()

    post = await h.post_for(video.id)
    path = h.engine.cache_dir / "organizer" / "thumbs" / f"{post['id']}.jpg"
    assert path.is_file() and path.read_bytes()[:3] == b"\xff\xd8\xff"  # re-encoded JPEG
    assert post["has_thumbnail"] is True
    assert [item.name for item in path.parent.iterdir()] == [path.name]  # no temp leftovers
    assert UUID.match(path.stem)


async def test_a_thumbnail_that_cannot_be_fetched_does_not_fail_the_sync(ready):
    h = ready
    video = h.fake.add_video("sem-miniatura.mp4", h.tree.short_new)
    del h.fake.thumbnails[video.id]  # the link exists but the picture 404s

    outcome = await h.sync()

    assert outcome.ok and outcome.report.created == 1
    post = await h.post_for(video.id)
    assert post["has_thumbnail"] is False and post["sync_state"] == "ok"


async def test_a_non_image_thumbnail_is_refused(ready):
    h = ready
    video = h.fake.add_video("a.mp4", h.tree.short_new)
    h.fake.set_thumbnail(video.id, b"<svg><script>1</script></svg>", "image/svg+xml")

    outcome = await h.sync()

    assert outcome.ok
    assert (await h.post_for(video.id))["has_thumbnail"] is False
    assert not (h.engine.cache_dir / "organizer").exists() or not list((h.engine.cache_dir / "organizer").rglob("*.jpg"))


async def test_a_replaced_video_refreshes_its_thumbnail(ready):
    h = ready
    video, post = await imported(h)
    path = h.engine.cache_dir / "organizer" / "thumbs" / f"{post['id']}.jpg"
    first = path.read_bytes()
    h.fake.get(video.id).size += 1  # new content
    h.fake.set_thumbnail(video.id, _make_png(8, 8))
    h.fake.rename(video.id, "a.mp4")  # records a change

    await h.sync()

    assert path.read_bytes() != first


# --------------------------------------------------------------------------- failures


async def test_auth_failure_flags_reconnect_and_keeps_every_local_row(ready):
    h = ready
    video, post = await imported(h)
    await fill_copy(h, post["id"])
    before = await h.posts()
    h.fake.fail_auth(None)
    h.fake.add_video("novo.mp4", h.tree.short_new)

    outcome = await h.sync()

    assert outcome.status == "needs_reconnect"
    connection = await h.connection()
    assert connection is not None and connection.needs_reconnect is True
    assert await h.posts() == before  # nothing deleted or altered
    status = await status_of(h)
    assert status["state"] == "needs_reconnect" and status["last_error"] == "drive_auth_failed"

    # The loop stays paused: no more calls to Drive until the user reconnects.
    h.fake.clear_failures()
    h.fake.clear_requests()
    paused = await h.sync()
    assert paused.status == "needs_reconnect" and h.fake.requests == []
    assert await h.engine.run_moves() is None and h.fake.requests == []


async def test_invalid_grant_from_google_flags_reconnect(harness):
    h = harness
    await h.connect()
    await h.configure()
    h.fake.add_video("a.mp4", h.tree.short_new)
    h.stub.refresh_status = 400
    h.stub.refresh_body = {"error": "invalid_grant", "error_description": "Token has been expired"}
    # No client_factory: the real token provider talks to the (stubbed) Google token endpoint.
    engine = DriveSyncEngine(
        h.owner_id,
        h.session_factory,
        store=h.store,
        oauth_transport=h.stub.transport(),
        cache_dir=h.cache_dir,
        clock=h.clock,
    )
    try:
        outcome = await engine.run_sync()
    finally:
        await engine.stop()

    assert outcome.status == "needs_reconnect"
    assert (await h.connection()).needs_reconnect is True
    assert await h.posts() == []  # nothing was imported, and nothing was lost
    assert len(h.stub.requests_to("/token")) == 1
    assert h.fake.requests == []


async def test_a_transient_failure_records_an_error_and_recovers(ready):
    h = ready
    await imported(h)
    h.fake.fail_server(None)

    failed = await h.sync()

    assert failed.status == "error" and failed.error == "drive_unavailable"
    status = await status_of(h)
    assert status["state"] == "error" and status["last_error"] == "drive_unavailable"
    assert len(await h.posts()) == 1

    h.fake.clear_failures()
    ok = await h.sync()
    assert ok.ok
    recovered = await status_of(h)
    assert recovered["state"] == "idle" and recovered["last_error"] is None


async def test_rate_limit_is_reported_with_its_own_code(ready):
    h = ready
    await imported(h)
    h.fake.fail_rate_limit(None, status=429)

    failed = await h.sync()

    assert failed.error == "drive_rate_limited"


def test_error_codes_never_carry_provider_text():
    assert error_code(DriveTransientError("secret https://x?token=abc", status_code=503)) == "drive_unavailable"
    assert error_code(RuntimeError("anything")) == "sync_failed"


async def test_logs_never_contain_tokens_secrets_or_thumbnail_urls(ready, caplog):
    h = ready
    h.fake.add_video("a.mp4", h.tree.short_new)
    h.fake.add_video("b.mp4", h.tree.short_new)
    del h.fake.thumbnails[h.fake.children(h.tree.short_new)[1].id]
    with caplog.at_level("DEBUG"):
        await h.sync()
        h.fake.fail_server(None)
        await h.sync()
    for secret in (ACCESS_TOKEN, REFRESH_TOKEN, CLIENT_SECRET, "googleusercontent", "/thumb/"):
        assert secret not in caplog.text


# --------------------------------------------------------------------------- folders another account shared

OTHER_ACCOUNT = "other@example.com"


async def connect_to_a_shared_tree(h: Harness, **options):
    """Connected, with the four folders mapped inside a tree that ANOTHER account owns and shared
    with the connected one. It is only reachable through "Shared with me", never from My Drive."""
    await h.connect()
    h.tree = h.fake.build_shared_organizer_tree(**options)
    await h.configure()
    return h.tree


async def test_a_tree_shared_by_another_account_is_imported_and_reconciled(harness):
    h = harness
    tree = await connect_to_a_shared_tree(h)
    top = h.fake.get(tree.short_root).parents[0]
    assert top not in {folder.id for folder in h.fake.children("root")}
    short = h.fake.add_video("curto.mp4", tree.short_new, owner=OTHER_ACCOUNT)
    long = h.fake.add_video(
        "longo.mp4", tree.long_new, owner=OTHER_ACCOUNT, duration_ms=600_000, width=1920, height=1080
    )
    old = h.fake.add_video("antigo.mp4", tree.short_posted, owner=OTHER_ACCOUNT)

    first = await h.sync()

    assert first.ok and first.report.mode == "full" and first.report.created == 3
    posts = {post["drive_file_id"]: post for post in await h.posts()}
    assert set(posts) == {short.id, long.id, old.id}
    assert (posts[short.id]["format"], posts[short.id]["status"], posts[short.id]["sync_state"]) == ("short", "new", "ok")
    assert (posts[long.id]["format"], posts[long.id]["status"]) == ("long", "new")
    assert (posts[old.id]["format"], posts[old.id]["status"]) == ("short", "posted")
    assert posts[short.id]["has_thumbnail"] is True  # a file owned by someone else still gets its picture
    assert await raw_parent(h, posts[short.id]) == tree.short_new
    # the folders are listed by id with the same flags as in My Drive; nothing is written
    listings = [r for r in h.fake.requests_to("GET", "/files") if "sharedWithMe" not in r.params["q"]]
    folders_of = lambda folder: f"'{folder}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false"  # noqa: E731
    assert {r.params["q"] for r in listings} == {
        f"'{folder}' in parents and mimeType contains 'video/' and trashed = false"
        for folder in (tree.short_new, tree.short_posted, tree.long_new, tree.long_posted)
    } | {folders_of(tree.short_posted), folders_of(tree.long_posted)}  # dated sub-folders of "posted"
    assert all(
        r.params["supportsAllDrives"] == "true" and r.params["includeItemsFromAllDrives"] == "true"
        for r in listings
    )
    assert h.writes() == []

    # the owner works in the tree: a move, a rename, a new upload and a deletion reach us through the feed
    h.fake.move(short.id, tree.short_posted)
    h.fake.rename(long.id, "longo-final.mp4")
    new = h.fake.add_video("novo.mp4", tree.short_new, owner=OTHER_ACCOUNT)
    h.fake.trash(old.id)
    second = await h.sync()

    assert second.report.mode == "incremental"
    assert (second.report.created, second.report.marked_posted) == (1, 1)
    assert (await h.post(posts[short.id]["id"]))["status"] == "posted"
    assert (await h.post(posts[long.id]["id"]))["file_name"] == "longo-final.mp4"
    assert (await h.post(posts[old.id]["id"]))["sync_state"] == "missing"
    assert (await h.post_for(new.id))["status"] == "new"
    assert await raw_parent(h, await h.post(posts[short.id]["id"])) == tree.short_posted
    assert h.writes() == []


async def test_a_full_reimport_of_a_shared_tree_is_idempotent_and_catches_up_with_missed_moves(harness):
    h = harness
    tree = await connect_to_a_shared_tree(h)
    video = h.fake.add_video("clip.mp4", tree.short_new, owner=OTHER_ACCOUNT)
    await h.sync()
    h.fake.move(video.id, tree.short_posted)
    h.fake.expire_page_tokens()

    outcome = await h.sync()

    assert outcome.report.mode == "full" and outcome.report.created == 0 and outcome.report.marked_posted == 1
    assert len(await h.posts()) == 1 and (await h.post_for(video.id))["status"] == "posted"


async def test_losing_access_to_a_shared_video_marks_its_post_missing_and_keeps_the_post(harness):
    h = harness
    tree = await connect_to_a_shared_tree(h)
    video = h.fake.add_video("clip.mp4", tree.short_new, owner=OTHER_ACCOUNT)
    await h.sync()
    post = await h.post_for(video.id)
    await fill_copy(h, post["id"])
    h.fake.revoke_access(video.id)  # the owner stopped sharing

    outcome = await h.sync()

    assert outcome.ok and outcome.report.mode == "incremental"
    kept = await h.post(post["id"])
    assert kept["sync_state"] == "missing" and kept["drive_file_id"] == video.id
    assert next(c for c in kept["channels"] if c["platform"] == "tiktok")["description"] == "meu texto"
    assert h.writes() == []


# --------------------------------------------------------------------------- loop


def test_backoff_doubles_up_to_ten_minutes_and_never_goes_below_the_interval():
    assert [next_delay(60, failures) for failures in range(0, 6)] == [60, 120, 240, 480, 600, 600]
    assert next_delay(30, 1) == 60
    assert next_delay(3600, 3) == 3600  # the cap never shortens a long interval


async def test_the_loop_backs_off_on_errors_and_resets_after_success(ready):
    h = ready
    await h.configure(poll_interval_seconds=60)
    h.fake.fail_server(None)
    delays: list[float] = []

    async def record(delay: float) -> None:
        delays.append(delay)
        if len(delays) == 4:
            h.fake.clear_failures()
        if len(delays) == 6:
            raise asyncio.CancelledError

    engine = DriveSyncEngine(
        h.owner_id,
        h.session_factory,
        store=h.store,
        client_factory=h.engine._client_factory,
        cache_dir=h.cache_dir,
        clock=h.clock,
        sleep=record,
    )
    with pytest.raises(asyncio.CancelledError):
        await engine.run_forever()

    assert delays == [120, 240, 480, 600, 60, 60]


async def test_the_loop_is_a_no_op_until_connected_and_configured(harness):
    h = harness
    delays: list[float] = []

    async def record(delay: float) -> None:
        delays.append(delay)
        if len(delays) == 3:
            raise asyncio.CancelledError

    engine = DriveSyncEngine(
        h.owner_id,
        h.session_factory, store=h.store, cache_dir=h.cache_dir, clock=h.clock, sleep=record
    )
    with pytest.raises(asyncio.CancelledError):
        await engine.run_forever()  # not connected: no client is even built

    assert delays == [60, 60, 60] and h.fake.requests == []

    await h.connect()  # connected but the folders are not mapped yet
    delays.clear()
    with pytest.raises(asyncio.CancelledError):
        await DriveSyncEngine(
            h.owner_id,
            h.session_factory, store=h.store, cache_dir=h.cache_dir, clock=h.clock, sleep=record,
            client_factory=h.engine._client_factory,
        ).run_forever()
    assert h.fake.requests == []


async def test_the_loop_reads_the_poll_interval_each_pass(ready):
    h = ready
    delays: list[float] = []

    async def record(delay: float) -> None:
        delays.append(delay)
        if len(delays) == 1:
            await h.configure(poll_interval_seconds=300)
        if len(delays) == 2:
            raise asyncio.CancelledError

    engine = DriveSyncEngine(
        h.owner_id,
        h.session_factory, store=h.store, client_factory=h.engine._client_factory,
        cache_dir=h.cache_dir, clock=h.clock, sleep=record,
    )
    with pytest.raises(asyncio.CancelledError):
        await engine.run_forever()

    assert delays == [60, 300]


async def test_the_loop_wakes_early_for_a_retry_that_is_due_sooner(ready):
    h = ready
    video, post = await imported(h)
    await h.set_status(post["id"], "posted")
    h.fake.fail_server(None)
    await h.moves()  # fails transiently: next attempt in 30 s
    h.fake.clear_failures()
    delays: list[float] = []

    async def record(delay: float) -> None:
        delays.append(delay)
        raise asyncio.CancelledError

    engine = DriveSyncEngine(
        h.owner_id,
        h.session_factory, store=h.store, client_factory=h.engine._client_factory,
        cache_dir=h.cache_dir, clock=h.clock, sleep=record,
    )
    with pytest.raises(asyncio.CancelledError):
        await engine.run_forever()

    # the cycle ran the sync (the retry was not due yet), then waited for the retry, not 60 s
    assert delays == [30.0]


async def test_start_and_stop_cancel_the_loop_cleanly(harness):
    h = harness
    engine = DriveSyncEngine(
        h.owner_id,
        h.session_factory, store=h.store, cache_dir=h.cache_dir, clock=h.clock
    )
    engine.start()
    task = engine._loop_task
    assert task is not None
    await asyncio.sleep(0.05)  # let it make its first (no-op) pass and park on the wake event
    assert not task.done()

    await engine.stop()

    assert task.cancelled() and engine._loop_task is None
    await engine.stop()  # idempotent


def test_the_loops_are_on_unless_switched_off():
    assert is_loop_enabled({}) is True
    assert is_loop_enabled({"TRYMYPOST_DRIVE_SYNC": "0"}) is False
    assert is_loop_enabled({"TRYMYPOST_DRIVE_SYNC": "1"}) is True


async def test_shutdown_closes_the_oauth_manager_and_stops_every_engine(harness, monkeypatch):
    from trymypost_ai.application.organizer import drive_engine

    h = harness
    closed: list[str] = []

    class Manager:
        async def close(self):
            closed.append("manager")

    runtime = drive_engine.DriveRuntime(
        h.session_factory, loops=True, store=h.store, cache_dir=h.cache_dir, clock=h.clock
    )
    engine = runtime.engine_for(h.owner_id)
    engine.start()
    runtime._oauth_manager = Manager()
    monkeypatch.setattr(drive_engine, "_runtime", runtime)

    await drive_engine.shutdown_drive_runtime()

    assert closed == ["manager"] and engine._loop_task is None
    assert drive_engine._runtime is None
    await drive_engine.shutdown_drive_runtime()  # nothing created: still fine
