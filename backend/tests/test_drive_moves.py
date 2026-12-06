"""Move on posted: queueing, the idempotent worker, backoff, reverse moves, safety rules.

FakeDrive behind httpx.MockTransport; the clock is injected and sleeping only records.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from tests.fakes.drive_harness import (  # noqa: F401
    Harness,
    dated_folder_of,
    dated_folder_of_parent,
    harness,
    ready,
    schema_template,
)
from trymypost_ai.application.organizer import drive_folders, drive_moves, service
from trymypost_ai.application.organizer.drive_moves import MAX_ATTEMPTS, backoff_seconds
from trymypost_ai.infrastructure.db.models.organizer import ContentPost, DriveConnection
from trymypost_ai.infrastructure.db.tenancy import singleton_id
from trymypost_ai.integrations.drive import _FILE_FIELDS, DriveTransientError


async def imported(h: Harness, name: str = "a.mp4", folder: str | None = None, **video):
    created = h.fake.add_video(name, folder or h.tree.short_new, **video)
    await h.sync()
    return created, await h.post_for(created.id)


async def queued(h: Harness, **video):
    """A synced short video that has just been marked posted (job queued, nothing run)."""
    created, post = await imported(h, **video)
    marked = await h.set_status(post["id"], "posted")
    h.fake.clear_requests()
    return created, marked


async def status_of(h: Harness) -> dict:
    async with h.session_factory() as db:
        return await h.engine.status(db)


async def only_job(h: Harness, post_id: str):
    [job] = await h.jobs(post_id)
    return job


def at(h: Harness, seconds: float):
    return h.clock.now + timedelta(seconds=seconds)


# --------------------------------------------------------------------------- queueing


async def test_marking_posted_queues_a_move_between_the_formats_own_folders(ready):
    h = ready
    video, marked = await queued(h)

    assert marked["status"] == "posted" and marked["sync_state"] == "moving"
    job = await only_job(h, marked["id"])
    assert (job.state, job.attempts, job.from_folder_id, job.to_folder_id) == (
        "pending", 0, h.tree.short_new, h.tree.short_posted
    )
    assert h.fake.requests == [] and h.fake.get(video.id).parents == [h.tree.short_new]
    assert (await status_of(h))["pending_moves"] == 1


async def test_long_videos_move_between_the_long_folders(ready):
    h = ready
    video, post = await imported(h, "longo.mp4", h.tree.long_new)
    await h.set_status(post["id"], "posted")

    report = await h.moves()

    assert report.done == 1
    dated_folder_of(h, video, h.tree.long_posted)  # filed under the LONG posted folder, never the short one


async def test_the_move_happy_path_asks_drive_first_then_swaps_the_parents(ready):
    h = ready
    video, marked = await queued(h)

    report = await h.moves()

    assert (report.done, report.retried, report.failed) == (1, 0, 0)
    dated = dated_folder_of(h, video, h.tree.short_posted)
    [patch] = h.patches()
    assert patch.path.endswith(f"/files/{video.id}")
    assert patch.params["addParents"] == dated  # into the dated folder, not into "Postados" itself
    assert patch.params["removeParents"] == h.tree.short_new
    assert patch.body in (b"{}", b"")  # nothing but the parents change: no rename, no content
    methods = [request.method for request in h.fake.requests if "/thumb/" not in request.path]
    assert methods == ["GET", "GET", "POST", "PATCH"]  # looked at the file, looked for the folder, made it, moved

    after = await h.post(marked["id"])
    assert after["sync_state"] == "ok" and after["status"] == "posted"
    raw = await h.raw_post(marked["id"])
    assert (raw.drive_parent_id, raw.drive_root_id) == (dated, h.tree.short_posted)
    assert h.fake.get(dated).name == drive_folders.posted_folder_name(service.utc(raw.posted_at), "America/Sao_Paulo")
    job = await only_job(h, marked["id"])
    assert (job.state, job.last_error) == ("done", None)
    status = await status_of(h)
    assert (status["pending_moves"], status["failed_moves"]) == (0, 0)


async def test_the_app_never_deletes_uploads_or_renames_in_drive(ready):
    h = ready
    video, marked = await queued(h)
    await h.moves()
    await h.set_status(marked["id"], "draft")
    await h.moves()
    await h.sync()

    assert {request.method for request in h.fake.requests} == {"GET", "PATCH", "POST"}
    dated = dated_folder_of_parent(h, h.tree.short_posted)
    # there and back again, and nothing else: no delete, no rename, no content
    assert [(p.params["addParents"], p.params["removeParents"]) for p in h.patches()] == [
        (dated, h.tree.short_new),
        (h.tree.short_new, dated),
    ]
    for patch in h.patches():
        assert set(patch.params) <= {"addParents", "removeParents", "supportsAllDrives", "fields"}
    # the only thing ever created is one empty folder under "Postados"
    [created] = [r for r in h.fake.requests if r.method == "POST"]
    assert json.loads(created.body) == {
        "name": h.fake.get(dated).name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [h.tree.short_posted],
    }
    assert h.fake.get(dated).trashed is False  # the dated folder stays; nothing is deleted


async def test_the_echo_of_our_own_move_is_a_no_op(ready):
    h = ready
    video, marked = await queued(h)
    before = await h.post(marked["id"])
    await h.moves()

    outcome = await h.sync()  # the changes feed now carries the move we just made

    assert outcome.report.mode == "incremental"
    assert (outcome.report.marked_posted, outcome.report.marked_unposted) == (0, 0)
    after = await h.post(marked["id"])
    assert after["status"] == "posted" and after["sync_state"] == "ok"
    assert after["channels"] == before["channels"]  # posted_at untouched, not restamped
    assert len(await h.jobs(marked["id"])) == 1


async def test_a_sync_that_runs_before_the_worker_does_not_fight_the_job(ready):
    h = ready
    video, marked = await queued(h)

    await h.sync()  # nothing changed in Drive yet

    still = await h.post(marked["id"])
    assert still["status"] == "posted" and still["sync_state"] == "moving"
    assert (await only_job(h, marked["id"])).state == "pending"


async def test_manual_posts_never_queue_a_move(ready):
    h = ready
    async with h.session_factory() as db:
        manual = await service.create_post(db, {"format": "short", "file_name": "manual.mp4"})
    posted = await h.set_status(manual["id"], "posted")

    assert posted["sync_state"] == "ok" and await h.jobs() == []


async def test_a_move_is_queued_only_when_the_last_channel_is_posted(ready):
    h = ready
    _, post = await imported(h)

    first = await h.set_channel_status(post["id"], "tiktok", "posted")
    second = await h.set_channel_status(post["id"], "instagram_reels", "posted")
    assert first["status"] != "posted" and second["status"] != "posted"
    assert await h.jobs(post["id"]) == []
    last = await h.set_channel_status(post["id"], "youtube_shorts", "posted")

    assert last["status"] == "posted" and last["sync_state"] == "moving"
    assert len(await h.jobs(post["id"])) == 1


async def test_deleting_the_last_pending_channel_can_complete_the_post(ready):
    h = ready
    _, post = await imported(h)
    await h.set_channel_status(post["id"], "tiktok", "posted")
    await h.set_channel_status(post["id"], "instagram_reels", "posted")
    async with h.session_factory() as db:
        done = await service.delete_channel(db, post["id"], "youtube_shorts")

    assert done["status"] == "posted" and done["sync_state"] == "moving"


# --------------------------------------------------------------------------- idempotency


async def test_a_file_already_in_the_destination_just_completes_the_job(ready):
    h = ready
    video, marked = await queued(h)
    h.fake.move(video.id, h.tree.short_posted)  # the user did it by hand first
    h.fake.clear_requests()

    report = await h.moves()

    assert report.done == 1 and h.patches() == []
    assert (await h.post(marked["id"]))["sync_state"] == "ok"
    assert (await h.raw_post(marked["id"])).drive_parent_id == h.tree.short_posted
    assert (await only_job(h, marked["id"])).state == "done"


async def test_running_the_worker_twice_moves_once(ready):
    h = ready
    _, marked = await queued(h)

    await h.moves()
    second = await h.moves()

    assert second.processed == 0 and len(h.patches()) == 1


async def test_a_lost_response_is_recovered_by_checking_before_moving(ready):
    h = ready
    video, marked = await queued(h)
    client = await h.engine._client_for(await h.connection())
    original = client.move_file

    async def move_then_lose_the_answer(*args, **kwargs):
        await original(*args, **kwargs)
        raise DriveTransientError("connection reset", reason="network")

    client.move_file = move_then_lose_the_answer
    first = await h.moves()
    assert first.retried == 1  # we cannot tell whether it worked, so it is retried
    client.move_file = original
    h.clock.advance(31)
    h.fake.clear_requests()

    second = await h.moves()

    assert second.done == 1 and h.patches() == []  # already there (in the dated folder): no second move
    dated_folder_of(h, video, h.tree.short_posted)
    assert len([f for f in h.fake.children(h.tree.short_posted) if f.is_folder]) == 1  # and no second folder


# --------------------------------------------------------------------------- retry and failure


def test_backoff_grows_from_thirty_seconds_to_fifteen_minutes():
    assert [backoff_seconds(n) for n in range(1, 8)] == [30, 60, 120, 240, 480, 900, 900]
    assert MAX_ATTEMPTS == 8


async def test_a_transient_failure_retries_with_exponential_backoff(ready):
    h = ready
    video, marked = await queued(h)
    h.fake.fail_server(None)

    first = await h.moves()
    job = await only_job(h, marked["id"])
    assert (first.retried, job.state, job.attempts) == (1, "pending", 1)
    assert service.utc(job.next_attempt_at) == at(h, 30)
    assert (await h.post(marked["id"]))["sync_state"] == "moving"
    assert (await status_of(h))["pending_moves"] == 1

    h.fake.clear_requests()
    early = await h.moves()  # not due yet: Drive is not even asked
    assert early.processed == 0 and h.fake.requests == []

    h.clock.advance(30)
    await h.moves()
    job = await only_job(h, marked["id"])
    assert job.attempts == 2 and service.utc(job.next_attempt_at) == at(h, 60)

    h.clock.advance(60)
    await h.moves()
    job = await only_job(h, marked["id"])
    assert job.attempts == 3 and service.utc(job.next_attempt_at) == at(h, 120)

    h.fake.clear_failures()
    h.clock.advance(120)
    done = await h.moves()
    assert done.done == 1
    assert (await h.post(marked["id"]))["sync_state"] == "ok"
    dated_folder_of(h, video, h.tree.short_posted)


async def test_the_post_stays_posted_locally_while_the_move_is_retrying(ready):
    h = ready
    _, marked = await queued(h)
    h.fake.fail_network(None)

    await h.moves()

    post = await h.post(marked["id"])
    assert post["status"] == "posted" and post["sync_state"] == "moving"


async def test_retry_after_from_google_is_respected(ready):
    h = ready
    _, marked = await queued(h)
    h.fake.fail_rate_limit(None, status=429, retry_after=600)

    await h.moves()

    job = await only_job(h, marked["id"])
    assert service.utc(job.next_attempt_at) == at(h, 600)


async def test_after_eight_failed_attempts_the_job_gives_up(ready):
    h = ready
    _, marked = await queued(h)
    h.fake.fail_server(None)

    for attempt in range(MAX_ATTEMPTS):
        report = await h.moves()
        job = await only_job(h, marked["id"])
        if attempt < MAX_ATTEMPTS - 1:
            assert (report.retried, job.state) == (1, "pending")
            h.clock.advance(1000)

    assert (report.failed, job.state, job.attempts) == (1, "failed", MAX_ATTEMPTS)
    assert job.last_error == "drive_unavailable"
    post = await h.post(marked["id"])
    assert post["sync_state"] == "move_failed" and post["status"] == "posted"
    status = await status_of(h)
    assert (status["pending_moves"], status["failed_moves"]) == (0, 1)


async def test_a_permission_error_fails_the_job_at_once(ready):
    h = ready
    video, marked = await queued(h, can_edit=False)

    report = await h.moves()

    assert report.failed == 1
    job = await only_job(h, marked["id"])
    assert (job.state, job.attempts, job.last_error) == ("failed", 0, "drive_error_403")
    assert (await h.post(marked["id"]))["sync_state"] == "move_failed"
    assert h.fake.get(video.id).parents == [h.tree.short_new]
    assert (await status_of(h))["failed_moves"] == 1


async def test_a_file_that_disappeared_fails_the_job_and_keeps_the_error(ready):
    h = ready
    video, marked = await queued(h)
    h.fake.delete(video.id)

    report = await h.moves()

    assert report.failed == 1
    job = await only_job(h, marked["id"])
    assert (job.state, job.last_error) == ("failed", "file_not_found")
    assert (await h.post(marked["id"]))["sync_state"] == "move_failed"
    assert h.patches() == []


async def test_a_trashed_file_is_not_moved(ready):
    h = ready
    video, marked = await queued(h)
    h.fake.trash(video.id)

    await h.moves()

    assert (await only_job(h, marked["id"])).last_error == "file_trashed"
    assert (await h.post(marked["id"]))["sync_state"] == "missing"
    assert h.patches() == []


async def test_retry_resets_a_failed_job_and_runs_it_again(ready):
    h = ready
    video, marked = await queued(h, can_edit=False)
    await h.moves()
    assert (await h.post(marked["id"]))["sync_state"] == "move_failed"

    h.fake.get(video.id).can_edit = True  # the permission was fixed in Drive
    async with h.session_factory() as db:
        await drive_moves.retry_failed_move(db, marked["id"])
    after_retry = await h.post(marked["id"])
    job = await only_job(h, marked["id"])
    assert after_retry["sync_state"] == "moving"
    assert (job.state, job.attempts, job.next_attempt_at) == ("pending", 0, None)

    report = await h.moves()
    assert report.done == 1
    assert (await h.post(marked["id"]))["sync_state"] == "ok"
    dated_folder_of(h, video, h.tree.short_posted)


async def test_retry_without_a_failed_job_is_a_conflict(ready):
    h = ready
    _, post = await imported(h)
    async with h.session_factory() as db:
        with pytest.raises(service.Conflict) as none_at_all:
            await drive_moves.retry_failed_move(db, post["id"])
        with pytest.raises(service.NotFound):
            await drive_moves.retry_failed_move(db, "missing-post")
    assert none_at_all.value.code == "no_failed_move"

    await h.set_status(post["id"], "posted")  # a pending job is not a failed one
    async with h.session_factory() as db:
        with pytest.raises(service.Conflict):
            await drive_moves.retry_failed_move(db, post["id"])


# --------------------------------------------------------------------------- reverse moves


async def test_taking_a_post_out_of_posted_moves_the_file_back(ready):
    h = ready
    video, marked = await queued(h)
    await h.moves()
    dated = dated_folder_of(h, video, h.tree.short_posted)

    back = await h.set_status(marked["id"], "draft")
    assert back["sync_state"] == "moving"
    jobs = await h.jobs(marked["id"])
    assert [(j.state, j.from_folder_id, j.to_folder_id) for j in jobs] == [
        ("done", h.tree.short_new, h.tree.short_posted),
        ("pending", h.tree.short_posted, h.tree.short_new),
    ]
    await h.moves()

    assert h.fake.get(video.id).parents == [h.tree.short_new]  # out of the dated folder, back where it waits
    assert h.fake.get(dated).trashed is False and h.fake.children(dated) == []  # the empty folder is left alone
    final = await h.post(marked["id"])
    assert (final["status"], final["sync_state"]) == ("draft", "ok")
    raw = await h.raw_post(marked["id"])
    assert (raw.drive_parent_id, raw.drive_root_id) == (h.tree.short_new, h.tree.short_new)
    # and the echo of that move does not flip anything either
    outcome = await h.sync()
    assert (outcome.report.marked_posted, outcome.report.marked_unposted) == (0, 0)


async def test_setting_a_channel_back_to_pending_moves_the_file_back(ready):
    h = ready
    video, marked = await queued(h)
    await h.moves()

    reopened = await h.set_channel_status(marked["id"], "tiktok", "pending")

    assert reopened["status"] != "posted" and reopened["sync_state"] == "moving"
    await h.moves()
    assert h.fake.get(video.id).parents == [h.tree.short_new]


async def test_leaving_posted_before_the_move_ran_cancels_it(ready):
    h = ready
    video, marked = await queued(h)

    back = await h.set_status(marked["id"], "draft")

    assert back["sync_state"] == "ok"
    job = await only_job(h, marked["id"])
    assert (job.state, job.last_error) == ("cancelled", "superseded")
    assert (await h.moves()).processed == 0
    assert h.fake.requests == [] and h.fake.get(video.id).parents == [h.tree.short_new]


async def test_a_status_flip_while_the_move_is_in_flight_queues_the_way_back(ready):
    h = ready
    video, marked = await queued(h)
    client = await h.engine._client_for(await h.connection())
    original = client.move_file

    async def unpost_mid_flight(*args, **kwargs):
        result = await original(*args, **kwargs)
        await h.set_status(marked["id"], "draft")
        return result

    client.move_file = unpost_mid_flight
    first = await h.moves()
    assert first.done == 1

    client.move_file = original
    after = await h.post(marked["id"])
    assert (after["status"], after["sync_state"]) == ("draft", "moving")
    await h.moves()

    assert h.fake.get(video.id).parents == [h.tree.short_new]
    assert (await h.post(marked["id"]))["sync_state"] == "ok"


# --------------------------------------------------------------------------- folders another account shared

OTHER_ACCOUNT = "other@example.com"


async def connect_to_a_shared_tree(h: Harness, **options):
    """Connected, with the four folders mapped inside a tree ANOTHER account owns and shared."""
    await h.connect()
    h.tree = h.fake.build_shared_organizer_tree(**options)
    await h.configure()
    return h.tree


async def test_a_move_between_two_folders_of_a_shared_tree_sends_the_same_request_as_in_my_drive(harness):
    h = harness
    tree = await connect_to_a_shared_tree(h)
    video, marked = await queued(h, owner=OTHER_ACCOUNT)
    assert h.fake.get(video.id).parents == [tree.short_new] and tree.short_new not in {
        f.id for f in h.fake.children("root")
    }

    report = await h.moves()

    assert (report.done, report.retried, report.failed) == (1, 0, 0)
    dated = dated_folder_of(h, video, tree.short_posted)
    [lookup] = [r for r in h.fake.requests if r.method == "GET" and r.path.endswith(f"/files/{video.id}")]
    assert lookup.params == {"fields": _FILE_FIELDS, "supportsAllDrives": "true"}
    [patch] = h.patches()
    assert patch.path.endswith(f"/files/{video.id}")
    assert patch.params == {  # exactly what a move inside My Drive sends: ids are the only difference
        "addParents": dated,
        "removeParents": tree.short_new,
        "supportsAllDrives": "true",
        "fields": _FILE_FIELDS,
    }
    assert patch.body == b"{}"
    assert [r.method for r in h.fake.requests if "/thumb/" not in r.path] == ["GET", "GET", "POST", "PATCH"]
    after = await h.post(marked["id"])
    assert after["sync_state"] == "ok" and after["status"] == "posted"
    assert (await h.raw_post(marked["id"])).drive_parent_id == dated
    assert (await only_job(h, marked["id"])).state == "done"


async def test_a_403_on_a_move_in_a_shared_tree_ends_as_move_failed(harness):
    h = harness
    tree = await connect_to_a_shared_tree(h, can_edit=False)  # the share is read-only
    video, marked = await queued(h, owner=OTHER_ACCOUNT, can_edit=False)

    report = await h.moves()

    assert (report.done, report.retried, report.failed) == (0, 0, 1)
    job = await only_job(h, marked["id"])
    assert (job.state, job.attempts, job.last_error) == ("failed", 0, "drive_error_403")  # not retried
    post = await h.post(marked["id"])
    assert post["sync_state"] == "move_failed" and post["status"] == "posted"
    assert h.fake.get(video.id).parents == [tree.short_new]  # still where the owner keeps it
    # the read-only share refuses the dated folder before the file is ever touched: one write, no move
    assert [r.method for r in h.writes()] == ["POST"] and h.patches() == []
    assert not [f for f in h.fake.children(tree.short_posted) if f.is_folder]
    status = await status_of(h)
    assert (status["pending_moves"], status["failed_moves"]) == (0, 1)


async def test_a_shared_folder_that_refuses_new_children_fails_the_move_until_drive_allows_it(harness):
    h = harness
    tree = await connect_to_a_shared_tree(h, can_add_children=False)  # files are editable, folders are not
    video, marked = await queued(h, owner=OTHER_ACCOUNT)

    await h.moves()

    assert (await only_job(h, marked["id"])).last_error == "drive_error_403"
    assert (await h.post(marked["id"]))["sync_state"] == "move_failed"
    assert h.fake.get(video.id).parents == [tree.short_new]

    h.fake.get(tree.short_posted).can_add_children = True  # the owner changed the permission
    async with h.session_factory() as db:
        await drive_moves.retry_failed_move(db, marked["id"])
    report = await h.moves()

    assert report.done == 1
    dated_folder_of(h, video, tree.short_posted)
    assert (await h.post(marked["id"]))["sync_state"] == "ok"


# --------------------------------------------------------------------------- safety rules


async def test_nothing_is_queued_or_moved_when_auto_move_is_off(ready):
    h = ready
    await h.configure(auto_move_on_posted=False)
    video, post = await imported(h)

    posted = await h.set_status(post["id"], "posted")

    assert posted["status"] == "posted" and posted["sync_state"] == "ok"
    assert await h.jobs() == [] and (await h.moves()).processed == 0
    assert h.writes() == [] and h.fake.get(video.id).parents == [h.tree.short_new]

    # and leaving posted does not move anything either
    await h.set_status(post["id"], "draft")
    assert await h.jobs() == [] and h.writes() == []


async def test_turning_auto_move_off_cancels_jobs_that_have_not_run(ready):
    h = ready
    video, marked = await queued(h)
    await h.configure(auto_move_on_posted=False)

    report = await h.moves()

    assert report.cancelled == 1
    job = await only_job(h, marked["id"])
    assert (job.state, job.last_error) == ("cancelled", "auto_move_disabled")
    assert (await h.post(marked["id"]))["sync_state"] == "ok"
    assert h.patches() == [] and h.fake.get(video.id).parents == [h.tree.short_new]


async def test_a_file_moved_somewhere_else_is_marked_detached_and_left_alone(ready):
    h = ready
    video, marked = await queued(h)
    elsewhere = h.fake.add_folder("Outro lugar")
    h.fake.move(video.id, elsewhere.id)
    h.fake.clear_requests()

    report = await h.moves()

    assert report.failed == 1 and h.patches() == []
    assert (await only_job(h, marked["id"])).last_error == "unexpected_parents"
    assert (await h.post(marked["id"]))["sync_state"] == "detached"
    assert h.fake.get(video.id).parents == [elsewhere.id]


async def test_a_file_with_extra_parents_is_not_exactly_the_source_so_it_is_not_moved(ready):
    h = ready
    video, marked = await queued(h)
    extra = h.fake.add_folder("Atalho")
    h.fake.get(video.id).parents.append(extra.id)
    h.fake.clear_requests()

    await h.moves()

    assert h.patches() == []
    assert (await h.post(marked["id"]))["sync_state"] == "detached"


async def test_a_detached_post_never_queues_a_move(ready):
    h = ready
    video, post = await imported(h)
    h.fake.move(video.id, "root")
    await h.sync()
    assert (await h.post(post["id"]))["sync_state"] == "detached"
    h.fake.clear_requests()

    posted = await h.set_status(post["id"], "posted")

    assert posted["sync_state"] == "detached" and await h.jobs() == []
    assert (await h.moves()).processed == 0 and h.fake.requests == []


async def test_a_post_whose_file_is_outside_its_pair_never_queues_a_move(ready):
    h = ready
    video, post = await imported(h)
    async with h.session_factory() as db:
        row = await db.get(ContentPost, post["id"])
        row.drive_parent_id = h.tree.long_new  # the other format's folder
        await db.commit()

    posted = await h.set_status(post["id"], "posted")

    assert posted["sync_state"] == "ok" and await h.jobs() == []


async def test_folders_remapped_after_queueing_fail_the_job_without_moving(ready):
    h = ready
    video, marked = await queued(h)
    other = h.fake.add_folder("Nova pasta de postados")
    await h.configure(folders=h.folders_setting(short_posted={"id": other.id, "name": "Nova"}))
    h.fake.clear_requests()

    report = await h.moves()

    assert report.failed == 1 and h.fake.requests == []
    assert (await only_job(h, marked["id"])).last_error == "folders_changed"
    assert (await h.post(marked["id"]))["sync_state"] == "move_failed"


async def test_an_auth_failure_pauses_moves_and_keeps_the_job_pending(ready):
    h = ready
    video, marked = await queued(h)
    h.fake.fail_auth(None)

    report = await h.moves()

    assert report is None
    assert (await h.connection()).needs_reconnect is True
    job = await only_job(h, marked["id"])
    assert (job.state, job.attempts) == ("pending", 0)
    assert (await h.post(marked["id"]))["sync_state"] == "moving"
    assert (await status_of(h))["state"] == "needs_reconnect"

    # after the user reconnects, the job runs and the move completes
    h.fake.clear_failures()
    async with h.session_factory() as db:
        connection = await db.get(DriveConnection, singleton_id())
        connection.needs_reconnect = False
        await db.commit()
    done = await h.moves()
    assert done.done == 1
    dated_folder_of(h, video, h.tree.short_posted)


async def test_the_worker_handles_jobs_in_creation_order_and_a_batch_per_pass(ready):
    h = ready
    videos = []
    for index in range(3):
        video, post = await imported(h, f"v{index}.mp4")
        await h.set_status(post["id"], "posted")
        videos.append(video)

    report = await h.moves()

    assert report.done == 3
    for video in videos:
        dated_folder_of(h, video, h.tree.short_posted)
    patched = [patch.path.rsplit("/", 1)[-1] for patch in h.patches()]
    assert patched == [video.id for video in videos]


async def test_deleting_a_missing_post_removes_its_jobs(ready):
    h = ready
    video, marked = await queued(h)
    h.fake.delete(video.id)
    await h.sync()  # the feed says it is gone: missing
    assert (await h.post(marked["id"]))["sync_state"] == "missing"

    async with h.session_factory() as db:
        await service.delete_post(db, marked["id"])

    assert await h.jobs() == []


async def test_a_job_pointing_the_wrong_way_is_cancelled_by_the_worker_not_executed(ready):
    """Defence in depth: even if a stale job is left behind, the worker re-checks direction."""
    h = ready
    video, post = await imported(h)  # a plain `new` post, still in the unposted folder
    async with h.session_factory() as db:
        from trymypost_ai.infrastructure.db.models.organizer import DriveMoveJob

        db.add(
            DriveMoveJob(
                id="stale-job",
                post_id=post["id"],
                from_folder_id=h.tree.short_new,
                to_folder_id=h.tree.short_posted,
                state="pending",
                attempts=0,
            )
        )
        row = await db.get(ContentPost, post["id"])
        row.sync_state = "moving"
        await db.commit()
    h.fake.clear_requests()

    report = await h.moves()

    assert report.cancelled == 1 and h.patches() == []
    [job] = await h.jobs(post["id"])
    assert (job.state, job.last_error) == ("cancelled", "superseded")
    assert (await h.post(post["id"]))["sync_state"] == "ok"
    assert h.fake.get(video.id).parents == [h.tree.short_new]


async def test_a_post_marked_posted_with_auto_move_off_is_not_reverted_by_the_sync(ready):
    """The file still sits in "Não postados" on purpose; Drive did not change, so neither do we."""
    h = ready
    await h.configure(auto_move_on_posted=False)
    video, post = await imported(h)
    posted = await h.set_status(post["id"], "posted")
    h.fake.rename(video.id, "renomeado.mp4")  # any change event for the file

    incremental = await h.sync()
    assert (incremental.report.marked_unposted, incremental.report.marked_posted) == (0, 0)
    assert (await h.post(post["id"]))["status"] == "posted"

    async with h.session_factory() as db:  # and a full re-import does not revert it either
        from trymypost_ai.application.organizer import drive_state

        await drive_state.reset_cursor(db)
        await db.commit()
    full = await h.sync()
    assert full.report.mode == "full" and full.report.marked_unposted == 0
    final = await h.post(post["id"])
    assert final["status"] == "posted" and final["channels"] == posted["channels"]
    assert final["file_name"] == "renomeado.mp4"
    assert h.fake.get(video.id).parents == [h.tree.short_new] and h.patches() == []


async def test_a_draft_whose_file_stays_in_postados_with_auto_move_off_is_not_flipped_to_posted(ready):
    h = ready
    video, post = await imported(h)
    await h.set_status(post["id"], "posted")
    await h.moves()  # moved while auto-move was on
    await h.configure(auto_move_on_posted=False)
    await h.set_status(post["id"], "draft")  # no move back: the option is off
    dated_folder_of(h, video, h.tree.short_posted)
    h.fake.rename(video.id, "outra.mp4")

    outcome = await h.sync()

    assert outcome.report.marked_posted == 0
    assert (await h.post(post["id"]))["status"] == "draft"


async def test_scheduling_a_drive_post_never_queues_a_move(ready):
    """schedule/apply can only make a post `scheduled`, never `posted`, so it has no hook."""
    h = ready
    video, post = await imported(h)
    async with h.session_factory() as db:
        await service.create_slot(
            db,
            {"weekdays": [1, 2, 3, 4, 5, 6, 7], "time": "18:00", "format": "any",
             "platforms": [], "active": True, "timezone": "America/Sao_Paulo"},
        )
        plan = await service.preview_schedule(db, post_ids=[post["id"]], start=h.clock.now)
        applied = await service.apply_schedule(
            db,
            [
                service.AssignmentInput(
                    item["post_id"],
                    datetime.fromisoformat(item["scheduled_at"].replace("Z", "+00:00")),
                    item["slot_id"],
                )
                for item in plan["assignments"]
            ],
        )

    assert applied["items"][0]["status"] == "scheduled" and applied["items"][0]["sync_state"] == "ok"
    assert await h.jobs() == []
    h.fake.clear_requests()
    assert (await h.moves()).processed == 0 and h.fake.requests == []


# --------------------------------------------------------------------------- the dated folder


async def post_at(h: Harness, post_id: str, moment: datetime) -> None:
    """Pin the posting moment, which is what names the dated folder."""
    async with h.session_factory() as db:
        post = await db.get(ContentPost, post_id)
        post.posted_at = moment
        await db.commit()


async def test_the_dated_folder_is_named_after_the_posting_moment_in_the_accounts_time_zone(ready):
    h = ready
    video, post = await imported(h)
    await h.set_status(post["id"], "posted")
    await post_at(h, post["id"], datetime(2026, 12, 5, 21, 30, tzinfo=timezone.utc))

    await h.moves()

    [parent] = h.fake.get(video.id).parents
    assert h.fake.get(parent).name == "05-12-2026 18-30"  # 21:30 UTC is 18:30 in Sao Paulo (the default zone)
    assert h.fake.get(parent).parents == [h.tree.short_posted]


async def test_the_dated_folder_uses_the_time_zone_of_the_accounts_posting_slots(ready):
    h = ready
    async with h.session_factory() as db:
        await service.create_slot(db, {
            "weekdays": [1, 2, 3, 4, 5, 6, 7], "time": "09:00", "format": "any",
            "platforms": [], "active": True, "timezone": "America/New_York",
        })
    video, post = await imported(h)
    await h.set_status(post["id"], "posted")
    await post_at(h, post["id"], datetime(2026, 12, 5, 21, 30, tzinfo=timezone.utc))

    await h.moves()

    [parent] = h.fake.get(video.id).parents
    assert h.fake.get(parent).name == "05-12-2026 16-30"  # 21:30 UTC is 16:30 in New York


async def test_videos_posted_in_the_same_minute_share_one_dated_folder(ready):
    h = ready
    moment = datetime(2026, 12, 5, 21, 30, tzinfo=timezone.utc)
    videos = []
    for index in range(2):
        video, post = await imported(h, f"v{index}.mp4")
        await h.set_status(post["id"], "posted")
        await post_at(h, post["id"], moment)
        videos.append(video)

    report = await h.moves()

    assert report.done == 2
    folders = [f for f in h.fake.children(h.tree.short_posted) if f.is_folder]
    assert [f.name for f in folders] == ["05-12-2026 18-30"]
    assert all(h.fake.get(video.id).parents == [folders[0].id] for video in videos)


async def test_another_minute_gets_another_dated_folder(ready):
    h = ready
    names = []
    for index, minute in enumerate((30, 31)):
        video, post = await imported(h, f"v{index}.mp4")
        await h.set_status(post["id"], "posted")
        await post_at(h, post["id"], datetime(2026, 12, 5, 21, minute, tzinfo=timezone.utc))
    await h.moves()
    names = sorted(f.name for f in h.fake.children(h.tree.short_posted) if f.is_folder)
    assert names == ["05-12-2026 18-30", "05-12-2026 18-31"]


async def test_a_dated_folder_that_was_already_made_is_reused_not_duplicated(ready):
    h = ready
    existing = h.fake.add_folder("05-12-2026 18-30", h.tree.short_posted)  # e.g. made by hand earlier
    video, post = await imported(h)
    await h.set_status(post["id"], "posted")
    await post_at(h, post["id"], datetime(2026, 12, 5, 21, 30, tzinfo=timezone.utc))

    await h.moves()

    assert h.fake.get(video.id).parents == [existing.id]
    assert [r for r in h.fake.requests if r.method == "POST"] == []


async def test_the_move_is_not_applied_to_a_file_that_sits_in_a_foreign_sub_folder(ready):
    """A video inside some other sub-folder of "Nao postados" is not ours to move: it is detached."""
    h = ready
    video, post = await imported(h)
    elsewhere = h.fake.add_folder("Rascunhos", h.tree.short_new)
    h.fake.move(video.id, elsewhere.id, from_parent=h.tree.short_new)
    await h.set_status(post["id"], "posted")
    h.fake.clear_requests()

    report = await h.moves()

    assert report.failed == 1 and h.patches() == [] and not [r for r in h.fake.requests if r.method == "POST"]
    assert h.fake.get(video.id).parents == [elsewhere.id]
    assert (await h.post(post["id"]))["sync_state"] == "detached"


async def test_the_sync_after_a_move_into_a_dated_folder_changes_nothing(ready):
    h = ready
    video, marked = await queued(h)
    await h.moves()

    full = await h.sync()
    h.fake.expire_page_tokens()
    again = await h.sync()  # the cursor is gone: a full import lists the dated folders too

    for outcome in (full, again):
        assert (outcome.report.marked_posted, outcome.report.marked_unposted) == (0, 0)
    final = await h.post(marked["id"])
    assert (final["status"], final["sync_state"]) == ("posted", "ok")
    assert len(await h.posts()) == 1  # not imported a second time from inside the dated folder
    assert len(await h.jobs(marked["id"])) == 1  # and no move was queued by the sync


async def test_a_posted_video_in_a_dated_folder_is_imported_as_posted(ready):
    h = ready
    dated = h.fake.add_folder("01-12-2026 10-00", h.tree.short_posted)
    video = h.fake.add_video("ja-postado.mp4", dated.id)

    outcome = await h.sync()

    assert outcome.ok and outcome.report.created == 1
    post = await h.post_for(video.id)
    assert (post["format"], post["status"], post["sync_state"]) == ("short", "posted", "ok")
    raw = await h.raw_post(post["id"])
    assert (raw.drive_parent_id, raw.drive_root_id) == (dated.id, h.tree.short_posted)


async def test_a_video_moved_by_hand_into_a_dated_folder_is_marked_posted(ready):
    h = ready
    video, post = await imported(h)
    dated = h.fake.add_folder("01-12-2026 10-00", h.tree.short_posted)
    h.fake.move(video.id, dated.id, from_parent=h.tree.short_new)

    outcome = await h.sync()

    assert outcome.report.marked_posted == 1
    assert (await h.post(post["id"]))["status"] == "posted"
    assert h.patches() == [] and not [r for r in h.fake.requests if r.method == "POST"]  # nothing written


async def test_a_video_in_a_sub_folder_of_the_unposted_folder_is_not_imported(ready):
    h = ready
    inner = h.fake.add_folder("Rascunhos", h.tree.short_new)
    h.fake.add_video("escondido.mp4", inner.id)

    outcome = await h.sync()

    assert outcome.report.created == 0 and await h.posts() == []
