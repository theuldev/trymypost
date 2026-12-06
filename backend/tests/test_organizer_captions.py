"""Service rules for AI captions: only blank fields are written, existing channels only,
``ai_fields`` bookkeeping, status derivation, eligibility, and the settings switch.

No network and no worker here: ``fill_blank_channel_fields`` is called directly, over a Drive
sync of a FakeDrive so the posts are real Drive-linked rows.
"""
from __future__ import annotations

import pytest
from sqlalchemy import update

from tests.fakes.drive_harness import Harness, harness, ready, schema_template  # noqa: F401
from trymypost_ai.application.organizer import caption_errors, service
from trymypost_ai.infrastructure.db.models.organizer import ContentPost

AI_TEXT = {
    "tiktok": ("legenda tiktok", ["#tiktok"]),
    "instagram_reels": ("legenda reels", ["#reels", "#dois"]),
    "youtube_shorts": ("descricao shorts", ["#shorts"]),
}


async def drive_post(h: Harness, name: str = "a.mp4", folder: str | None = None, **video) -> dict:
    created = h.fake.add_video(name, folder or h.tree.short_new, **video)
    await h.sync()
    return await h.post_for(created.id)


def channel_of(post: dict, platform: str) -> dict:
    return next(channel for channel in post["channels"] if channel["platform"] == platform)


async def fill(h: Harness, post_id: str, title: str | None = "Titulo da IA", channels=None):
    async with h.session_factory() as db:
        return await service.fill_ai_channel_fields(
            db, post_id, title, AI_TEXT if channels is None else channels
        )


async def set_ai_status(h: Harness, post_id: str, status: str | None) -> None:
    async with h.session_factory() as db:
        await db.execute(
            update(ContentPost).where(ContentPost.id == post_id).values(ai_status=status)
        )
        await db.commit()


# --------------------------------------------------------------------------- blank-only writes


async def test_a_fresh_drive_post_has_no_ai_state_and_is_eligible(ready):
    post = await drive_post(ready)

    assert post["ai"] == {
        "status": None,
        "error": None,
        "generated_at": None,
        "eligible": True,
        "ineligible_reason": None,
        "provider": None,  # the service never reads the settings: the routes fill it in
    }
    assert all(channel["ai_fields"] == [] for channel in post["channels"])


async def test_every_blank_field_is_filled_and_marked_as_ai(ready):
    h = ready
    post = await drive_post(h)
    await set_ai_status(h, post["id"], "generating")

    written = await fill(h, post["id"])

    assert written == {
        "youtube_shorts": ["title", "description", "hashtags"],
        "tiktok": ["description", "hashtags"],
        "instagram_reels": ["description", "hashtags"],
    }
    after = await h.post(post["id"])
    shorts = channel_of(after, "youtube_shorts")
    assert (shorts["title"], shorts["description"], shorts["hashtags"]) == (
        "Titulo da IA", "descricao shorts", ["#shorts"]
    )
    assert shorts["ai_fields"] == ["title", "description", "hashtags"]
    reels = channel_of(after, "instagram_reels")
    assert (reels["description"], reels["hashtags"], reels["ai_fields"]) == (
        "legenda reels", ["#reels", "#dois"], ["description", "hashtags"]
    )
    # tiktok and instagram have no title: it is never invented for them
    assert channel_of(after, "tiktok")["title"] is None
    assert after["ai"]["status"] == "done" and after["ai"]["error"] is None
    assert after["ai"]["generated_at"] is not None
    assert after["readiness"] == {"ready": True, "missing": []}


async def test_filled_text_moves_a_new_post_to_draft_and_keeps_other_statuses(ready):
    h = ready
    new_post = await drive_post(h, "novo.mp4")
    assert new_post["status"] == "new"

    await fill(h, new_post["id"])
    assert (await h.post(new_post["id"]))["status"] == "draft"

    scheduled = await drive_post(h, "agendado.mp4")
    await h.set_status(scheduled["id"], "scheduled", scheduled_at=h.clock.now)
    await fill(h, scheduled["id"])
    assert (await h.post(scheduled["id"]))["status"] == "scheduled"


@pytest.mark.parametrize("field", ["title", "description", "hashtags"])
async def test_a_field_with_text_is_never_overwritten(ready, field):
    """Mutation guard: the "blank only" rule is the whole safety of this feature."""
    h = ready
    post = await drive_post(h)
    typed = {"title": "Meu titulo", "description": "Minha descricao", "hashtags": ["#meu"]}
    async with h.session_factory() as db:
        await service.upsert_channel(db, post["id"], "youtube_shorts", {field: typed[field]})

    await fill(h, post["id"])

    shorts = channel_of(await h.post(post["id"]), "youtube_shorts")
    assert shorts[field] == typed[field]
    assert field not in shorts["ai_fields"]
    # the other two fields were blank, so they were filled
    assert set(shorts["ai_fields"]) == {"title", "description", "hashtags"} - {field}


async def test_whitespace_only_text_counts_as_blank(ready):
    h = ready
    post = await drive_post(h)
    async with h.session_factory() as db:
        await service.upsert_channel(db, post["id"], "tiktok", {"description": "   \n "})
        await service.upsert_channel(db, post["id"], "youtube_shorts", {"title": "  "})

    await fill(h, post["id"])

    after = await h.post(post["id"])
    assert channel_of(after, "tiktok")["description"] == "legenda tiktok"
    assert channel_of(after, "youtube_shorts")["title"] == "Titulo da IA"


async def test_text_typed_while_the_model_was_working_wins(ready):
    """The post is re-read when the result is written, not when the work started."""
    h = ready
    post = await drive_post(h)
    await set_ai_status(h, post["id"], "generating")
    async with h.session_factory() as db:
        await service.upsert_channel(db, post["id"], "tiktok", {"description": "digitado agora"})

    await fill(h, post["id"])

    tiktok = channel_of(await h.post(post["id"]), "tiktok")
    assert tiktok["description"] == "digitado agora"
    assert tiktok["ai_fields"] == ["hashtags"]


async def test_only_channels_the_post_already_has_are_written(ready):
    h = ready
    post = await drive_post(h)
    async with h.session_factory() as db:
        await service.delete_channel(db, post["id"], "tiktok")
        await service.delete_channel(db, post["id"], "instagram_reels")

    written = await fill(h, post["id"])

    after = await h.post(post["id"])
    assert [channel["platform"] for channel in after["channels"]] == ["youtube_shorts"]
    assert set(written) == {"youtube_shorts"}


async def test_the_title_goes_only_to_the_shorts_channel_and_is_bounded(ready):
    h = ready
    post = await drive_post(h)
    long_title = "palavra " * 40

    await fill(h, post["id"], title=long_title, channels={})

    after = await h.post(post["id"])
    title = channel_of(after, "youtube_shorts")["title"]
    assert title and len(title) <= 100 and "  " not in title
    assert channel_of(after, "tiktok")["title"] is None
    assert channel_of(after, "tiktok")["description"] == ""


async def test_empty_ai_output_writes_nothing_but_finishes_the_generation(ready):
    h = ready
    post = await drive_post(h)
    await set_ai_status(h, post["id"], "generating")

    written = await fill(
        h,
        post["id"],
        title=None,
        channels={"tiktok": ("   ", []), "instagram_reels": ("", [" "]), "youtube_shorts": ("", [])},
    )

    assert written == {}
    after = await h.post(post["id"])
    assert after["status"] == "new"  # nothing was written, so nothing is "touched"
    assert after["ai"]["status"] == "done"
    assert all(channel["ai_fields"] == [] for channel in after["channels"])


async def test_hashtags_are_cleaned_and_bounded_defensively(ready):
    h = ready
    post = await drive_post(h)
    tags = [" #a ", "", "#" + "x" * 120, *[f"#t{index}" for index in range(60)]]

    await fill(h, post["id"], title=None, channels={"tiktok": ("", tags)})

    saved = channel_of(await h.post(post["id"]), "tiktok")["hashtags"]
    assert saved[0] == "#a" and len(saved) == 30
    assert all(0 < len(tag) <= 100 for tag in saved)


async def test_repeating_a_generation_rewrites_what_the_ai_wrote_and_keeps_what_the_person_typed(ready):
    h = ready
    post = await drive_post(h)
    await fill(h, post["id"])
    async with h.session_factory() as db:
        await service.upsert_channel(db, post["id"], "tiktok", {"description": "escrita pela pessoa"})

    second = await fill(
        h, post["id"], title="Outro titulo",
        channels={"tiktok": ("outra", ["#b"]), "instagram_reels": ("outra reels", ["#r"])},
    )

    after = await h.post(post["id"])
    tiktok, reels = channel_of(after, "tiktok"), channel_of(after, "instagram_reels")
    assert tiktok["description"] == "escrita pela pessoa"  # typed by the person: never replaced
    assert "description" not in second.get("tiktok", [])
    assert tiktok["hashtags"] == ["#b"]  # written by the AI and not edited since: regenerated
    assert (reels["description"], reels["hashtags"]) == ("outra reels", ["#r"])
    assert channel_of(after, "youtube_shorts")["title"] == "Outro titulo"


# --------------------------------------------------------------------------- skipped posts


async def test_a_posted_post_is_skipped_silently(ready):
    h = ready
    post = await drive_post(h)
    await set_ai_status(h, post["id"], "generating")
    await h.set_status(post["id"], "posted")

    written = await fill(h, post["id"])

    assert written is None
    after = await h.post(post["id"])
    assert all(
        channel["description"] == "" and channel["hashtags"] == [] and channel["ai_fields"] == []
        for channel in after["channels"]
    )
    assert after["ai"]["status"] is None  # the generation is dropped, not shown as done


@pytest.mark.parametrize("state", ["detached", "missing"])
async def test_a_post_whose_file_is_gone_is_skipped(ready, state):
    h = ready
    post = await drive_post(h)
    async with h.session_factory() as db:
        await db.execute(
            update(ContentPost).where(ContentPost.id == post["id"]).values(sync_state=state)
        )
        await db.commit()

    assert await fill(h, post["id"]) is None
    assert channel_of(await h.post(post["id"]), "tiktok")["description"] == ""


async def test_a_deleted_post_is_skipped(ready):
    h = ready
    post = await drive_post(h)
    assert await fill(h, "00000000-0000-4000-8000-000000000000") is None
    assert await fill(h, post["id"]) is not None


async def test_a_manual_post_is_skipped(ready):
    h = ready
    async with h.session_factory() as db:
        manual = await service.create_post(db, {"format": "short", "file_name": "m.mp4"})

    assert await fill(h, manual["id"]) is None


# --------------------------------------------------------------------------- upsert_channel


async def test_editing_an_ai_field_removes_only_that_mark(ready):
    h = ready
    post = await drive_post(h)
    await fill(h, post["id"])

    async with h.session_factory() as db:
        await service.upsert_channel(db, post["id"], "youtube_shorts", {"description": "reescrita"})

    shorts = channel_of(await h.post(post["id"]), "youtube_shorts")
    assert shorts["description"] == "reescrita"
    assert shorts["ai_fields"] == ["title", "hashtags"]
    # other channels keep theirs
    assert channel_of(await h.post(post["id"]), "tiktok")["ai_fields"] == ["description", "hashtags"]


async def test_saving_a_field_with_its_current_value_keeps_the_ai_mark(ready):
    """The editor sends the whole channel on save: only what really changed is an edit."""
    h = ready
    post = await drive_post(h)
    await fill(h, post["id"])
    current = channel_of(await h.post(post["id"]), "youtube_shorts")

    async with h.session_factory() as db:
        await service.upsert_channel(
            db,
            post["id"],
            "youtube_shorts",
            {
                "title": current["title"],
                "description": current["description"],
                "hashtags": ["#mudou"],
            },
        )

    shorts = channel_of(await h.post(post["id"]), "youtube_shorts")
    assert shorts["hashtags"] == ["#mudou"]
    assert shorts["ai_fields"] == ["title", "description"]


async def test_clearing_an_ai_field_is_an_edit(ready):
    h = ready
    post = await drive_post(h)
    await fill(h, post["id"])

    async with h.session_factory() as db:
        await service.upsert_channel(db, post["id"], "tiktok", {"hashtags": []})

    assert channel_of(await h.post(post["id"]), "tiktok")["ai_fields"] == ["description"]


async def test_a_schedule_change_does_not_touch_the_ai_marks(ready):
    h = ready
    post = await drive_post(h)
    await fill(h, post["id"])

    async with h.session_factory() as db:
        await service.upsert_channel(
            db, post["id"], "tiktok", {"scheduled_at": h.clock.now}
        )

    assert channel_of(await h.post(post["id"]), "tiktok")["ai_fields"] == ["description", "hashtags"]


async def test_a_channel_created_by_the_person_starts_without_marks(ready):
    h = ready
    post = await drive_post(h)
    async with h.session_factory() as db:
        await service.delete_channel(db, post["id"], "tiktok")
        recreated = await service.upsert_channel(db, post["id"], "tiktok", {"description": "meu"})

    assert channel_of(recreated, "tiktok")["ai_fields"] == []


# --------------------------------------------------------------------------- eligibility


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({}, None),
        ({"format": "long"}, "ai_not_a_short"),
        ({"drive_file_id": None}, "ai_no_file"),
        ({"sync_state": "missing"}, "ai_no_file"),
        ({"sync_state": "detached"}, "ai_no_file"),
        ({"sync_state": "move_failed"}, None),
        ({"sync_state": "moving"}, None),
        ({"status": "posted"}, "ai_already_posted"),
        ({"status": "scheduled"}, None),
        ({"duration_ms": 180_000}, None),
        ({"duration_ms": 180_001}, "ai_video_too_long"),
        ({"duration_ms": None}, None),
        ({"size_bytes": 262_144_000}, None),
        ({"size_bytes": 262_144_001}, "ai_video_too_large"),
        ({"size_bytes": None}, None),
        # a long video is not a short whatever else is true of it
        ({"format": "long", "duration_ms": 999_999, "status": "posted"}, "ai_not_a_short"),
    ],
)
def test_ineligible_reason_table(kwargs, reason):
    base = {
        "format": "short",
        "drive_file_id": "file-1",
        "sync_state": "ok",
        "status": "new",
        "duration_ms": 60_000,
        "size_bytes": 10_000_000,
    }
    assert caption_errors.ineligible_reason(**{**base, **kwargs}) == reason


async def test_the_post_view_reports_why_a_post_is_not_eligible(ready):
    h = ready
    too_long = await drive_post(h, "longo-demais.mp4", duration_ms=181_000)
    too_large = await drive_post(h, "grande.mp4", size=262_144_001)
    long_video = h.fake.add_video("longo.mp4", h.tree.long_new)
    await h.sync()
    long_post = await h.post_for(long_video.id)
    async with h.session_factory() as db:
        manual = await service.create_post(db, {"format": "short", "file_name": "manual.mp4"})

    assert too_long["ai"]["ineligible_reason"] == "ai_video_too_long"
    assert too_long["ai"]["eligible"] is False
    assert too_large["ai"]["ineligible_reason"] == "ai_video_too_large"
    assert long_post["ai"]["ineligible_reason"] == "ai_not_a_short"
    assert manual["ai"]["ineligible_reason"] == "ai_no_file"


# --------------------------------------------------------------------------- settings switch


async def test_the_automatic_switch_defaults_to_off_and_round_trips(ready):
    h = ready
    async with h.session_factory() as db:
        assert (await service.get_settings(db))["ai_auto_generate"] is False
        saved = await service.save_settings(db, {**await service.get_settings(db), "ai_auto_generate": True})
        assert saved["ai_auto_generate"] is True
        assert (await service.get_settings(db))["ai_auto_generate"] is True
        # a caller that does not know the switch leaves it alone
        legacy = {key: value for key, value in saved.items() if key != "ai_auto_generate"}
        assert (await service.save_settings(db, legacy))["ai_auto_generate"] is True
        off = await service.save_settings(db, {**saved, "ai_auto_generate": False})
        assert off["ai_auto_generate"] is False
