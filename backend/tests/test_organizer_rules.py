"""Table-driven tests for the organizer's pure status and readiness rules."""
from datetime import datetime, timezone

import pytest

from trymypost_ai.application.organizer import rules
from trymypost_ai.application.organizer.rules import ChannelState

T1 = datetime(2026, 12, 1, 21, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 12, 2, 21, 0, tzinfo=timezone.utc)
POSTED_AT = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)


def channel(platform="tiktok", **overrides) -> ChannelState:
    return ChannelState(platform=platform, **overrides)


def posted(platform="tiktok", **overrides) -> ChannelState:
    overrides.setdefault("posted_at", POSTED_AT)
    return ChannelState(platform=platform, status="posted", **overrides)


# (id, previous, post_scheduled_at, notes, channels, touched, expected)
STATUS_CASES = [
    # --- new: nothing was ever edited
    ("empty post stays new", "new", None, "", [], False, "new"),
    ("blank channels stay new", "new", None, "", [channel(), channel("instagram_reels")], False, "new"),
    ("whitespace notes are not an edit", "new", None, "  \n", [channel()], False, "new"),
    ("whitespace description is not an edit", "new", None, "", [channel(description="   ")], False, "new"),
    ("whitespace hashtag is not an edit", "new", None, "", [channel(hashtags=(" ",))], False, "new"),
    # --- new -> draft on first edit
    ("notes make a draft", "new", None, "ideia", [], False, "draft"),
    ("description makes a draft", "new", None, "", [channel(description="legenda")], False, "draft"),
    ("title makes a draft", "new", None, "", [channel("youtube", title="Titulo")], False, "draft"),
    ("hashtags make a draft", "new", None, "", [channel(hashtags=("#oi",))], False, "draft"),
    ("explicit action makes a draft", "new", None, "", [channel()], True, "draft"),
    # --- draft stays draft even when the text is cleared again
    ("draft with cleared text stays draft", "draft", None, "", [channel()], False, "draft"),
    # --- scheduled
    ("post-level schedule schedules pending channels", "new", T1, "", [channel()], False, "scheduled"),
    ("channel-level schedule alone schedules", "new", None, "", [channel(scheduled_at=T1), channel("instagram_reels")], False, "scheduled"),
    ("no channels but a post schedule", "new", T1, "", [], False, "scheduled"),
    ("scheduled without channels and no schedule drops to draft", "scheduled", None, "", [], False, "draft"),
    ("schedule wins over content", "draft", T1, "nota", [channel(description="x")], False, "scheduled"),
    ("one pending channel with effective schedule", "draft", T1, "", [posted(), channel("instagram_reels")], False, "scheduled"),
    ("pending channel has its own schedule", "draft", None, "", [posted(), channel("instagram_reels", scheduled_at=T2)], False, "scheduled"),
    # --- back to draft when the schedule is removed
    ("schedule cleared goes back to draft", "scheduled", None, "", [channel()], False, "draft"),
    ("channel schedule cleared goes back to draft", "scheduled", None, "", [channel(scheduled_at=None)], False, "draft"),
    ("posted channel's own schedule does not schedule the post", "scheduled", None, "", [posted(scheduled_at=T1), channel("instagram_reels")], False, "draft"),
    # --- posted
    ("all channels posted", "scheduled", T1, "", [posted(), posted("instagram_reels")], False, "posted"),
    ("posted beats any schedule", "draft", T2, "", [posted(scheduled_at=T1)], False, "posted"),
    ("posted from new with no content", "new", None, "", [posted()], False, "posted"),
    ("posted beats touched", "draft", None, "", [posted()], True, "posted"),
    # --- un-posting
    ("one channel un-posted, post-level schedule kept", "posted", T1, "", [posted(), channel("instagram_reels")], False, "scheduled"),
    ("one channel un-posted, no schedule", "posted", None, "", [posted(), channel("instagram_reels")], False, "draft"),
    ("all channels un-posted without schedule", "posted", None, "", [channel(), channel("instagram_reels")], False, "draft"),
    ("last channel removed from posted post", "posted", None, "", [], False, "draft"),
]


@pytest.mark.parametrize(
    "previous,post_scheduled_at,notes,channels,touched,expected",
    [case[1:] for case in STATUS_CASES],
    ids=[case[0] for case in STATUS_CASES],
)
def test_derive_status(previous, post_scheduled_at, notes, channels, touched, expected):
    assert (
        rules.derive_status(
            previous=previous,
            post_scheduled_at=post_scheduled_at,
            notes=notes,
            channels=channels,
            touched=touched,
        )
        == expected
    )


def test_derived_status_is_always_a_known_status():
    assert {case[-1] for case in STATUS_CASES} == set(rules.POST_STATUSES)


def test_effective_schedule_prefers_the_channel_override():
    assert rules.effective_schedule(T1, T2) == T1
    assert rules.effective_schedule(None, T2) == T2
    assert rules.effective_schedule(None, None) is None


@pytest.mark.parametrize(
    "status,channels,expected",
    [
        ("posted", [posted(posted_at=T1), posted("instagram_reels", posted_at=T2)], T2),
        ("posted", [posted(posted_at=T2), posted("instagram_reels", posted_at=T1)], T2),
        ("posted", [posted(posted_at=None)], None),
        ("scheduled", [posted(posted_at=T1), channel("instagram_reels")], None),
        ("draft", [], None),
    ],
)
def test_derive_posted_at(status, channels, expected):
    assert rules.derive_posted_at(status, channels) == expected


READINESS_CASES = [
    ("no channels", [], False, [("no_channels", None)]),
    ("tiktok needs only a description", [channel(description="x")], True, []),
    ("tiktok without description", [channel()], False, [("description", "tiktok")]),
    ("whitespace description counts as blank", [channel(description="  ")], False, [("description", "tiktok")]),
    ("youtube needs title and description", [channel("youtube")], False, [("title", "youtube"), ("description", "youtube")]),
    ("youtube with only a title", [channel("youtube", title="T")], False, [("description", "youtube")]),
    ("whitespace title counts as blank", [channel("youtube", title="  ", description="d")], False, [("title", "youtube")]),
    ("youtube ready", [channel("youtube", title="T", description="d")], True, []),
    (
        "youtube shorts needs a title too",
        [channel("youtube_shorts", description="d")],
        False,
        [("title", "youtube_shorts")],
    ),
    (
        "every short channel reports in display order",
        [channel("youtube_shorts"), channel("instagram_reels"), channel("tiktok")],
        False,
        [
            ("description", "tiktok"),
            ("description", "instagram_reels"),
            ("title", "youtube_shorts"),
            ("description", "youtube_shorts"),
        ],
    ),
    (
        "all three shorts ready",
        [
            channel("tiktok", description="a"),
            channel("instagram_reels", description="b"),
            channel("youtube_shorts", title="t", description="c"),
        ],
        True,
        [],
    ),
]


@pytest.mark.parametrize(
    "channels,ready,missing",
    [case[1:] for case in READINESS_CASES],
    ids=[case[0] for case in READINESS_CASES],
)
def test_derive_readiness(channels, ready, missing):
    readiness = rules.derive_readiness(channels)
    assert readiness.ready is ready
    assert list(readiness.missing) == missing


def test_schedule_instants_cover_post_level_and_pending_channels():
    channels = [channel(scheduled_at=T2), channel("instagram_reels"), posted("youtube_shorts", scheduled_at=T1)]
    instants = rules.schedule_instants(status="scheduled", post_scheduled_at=T1, channels=channels)
    # post-level, tiktok's override, instagram inherits the post-level one; posted channel skipped.
    assert sorted(instants) == sorted([T1, T2, T1])


def test_schedule_instants_hide_posted_channels_unless_history_is_requested():
    channels = [posted(scheduled_at=T2)]
    assert rules.schedule_instants(status="posted", post_scheduled_at=None, channels=channels) == []
    assert rules.schedule_instants(
        status="posted", post_scheduled_at=None, channels=channels, include_posted_channels=True
    ) == [T2]
    # History only applies once the whole post is posted.
    assert (
        rules.schedule_instants(
            status="scheduled",
            post_scheduled_at=None,
            channels=[posted(scheduled_at=T2), channel("instagram_reels")],
            include_posted_channels=True,
        )
        == []
    )


def test_schedule_instants_without_channels_use_the_post_schedule():
    assert rules.schedule_instants(status="scheduled", post_scheduled_at=T1, channels=[]) == [T1]
    assert rules.schedule_instants(status="new", post_scheduled_at=None, channels=[]) == []


def test_vocabulary_matches_the_contract():
    assert rules.PLATFORMS == ("tiktok", "instagram_reels", "youtube_shorts", "youtube")
    assert rules.platforms_for_format("short") == ("tiktok", "instagram_reels", "youtube_shorts")
    assert rules.platforms_for_format("long") == ("youtube",)
    assert rules.platforms_for_slot_format("any") == rules.PLATFORMS
    assert rules.platforms_for_slot_format("long") == ("youtube",)
    assert [rules.requires_title(platform) for platform in rules.PLATFORMS] == [False, False, True, True]


def test_rule_modules_stay_pure():
    """rules.py and slots.py are unit tested without a database or a web framework."""
    import ast
    from pathlib import Path

    from trymypost_ai.application.organizer import slots

    forbidden = ("sqlalchemy", "fastapi", "starlette", "pydantic", "trymypost_ai.infrastructure")
    for module in (rules, slots):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported += [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imported.append(node.module or "")
        assert not [name for name in imported if name.startswith(forbidden)], (module.__name__, imported)
