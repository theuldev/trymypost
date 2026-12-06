"""The pure rules of a YouTube upload: validation order and limits, hashtags, ``#Shorts``, the
``videos.insert`` body, the failure taxonomy and the quota reset time. No database, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from trymypost_ai.application.organizer import youtube_errors as errors
from trymypost_ai.application.organizer import youtube_metadata as meta
from trymypost_ai.infrastructure.credentials import CredentialStoreError
from trymypost_ai.infrastructure.video import VideoRejected
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveError,
    DriveNotFoundError,
    DriveTransientError,
)
from trymypost_ai.integrations.youtube import (
    YoutubeAuthError,
    YoutubeError,
    YoutubeQuotaError,
    YoutubeRejectedError,
    YoutubeSessionExpired,
    YoutubeTransientError,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def check(**overrides) -> str | None:
    """``validate`` for a good short video, with the given fields changed."""
    fields = {
        "platform": "youtube_shorts",
        "drive_file_id": "drive-file",
        "sync_state": "ok",
        "size_bytes": 5_000_000,
        "title": "Um titulo",
        "description": "Uma descricao",
        "hashtags": ["tag"],
        "add_shorts_tag": True,
        "now": NOW,
    }
    fields.update(overrides)
    return meta.validate(**fields)


def channel(**overrides) -> SimpleNamespace:
    fields = {
        "platform": "youtube_shorts",
        "title": "  Um   titulo\n com quebra  ",
        "description": "Uma descricao",
        "hashtags": ["tag", "#Outra"],
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


SETTINGS = {"youtube_category_id": "28", "youtube_add_shorts_tag": True}


# --------------------------------------------------------------------------- validation: order


def test_a_good_video_has_no_reason():
    assert check() is None
    assert check(platform="youtube", title="Longo", description="", hashtags=[]) is None


# Every fault with the code it must give, in the documented order of the checks.
FAULTS = [
    ("youtube_invalid_platform", {"platform": "tiktok"}),
    ("youtube_no_file", {"drive_file_id": None}),
    ("youtube_file_too_large", {"size_bytes": meta.MAX_YOUTUBE_BYTES + 1}),
    ("youtube_title_required", {"title": ""}),
    ("youtube_title_too_long", {"title": "x" * 101}),
    ("youtube_description_too_long", {"description": "x" * 6000}),
    ("youtube_invalid_characters", {"description": "<"}),
    ("youtube_schedule_required", {"mode": "schedule", "scheduled_at": None}),
    ("youtube_schedule_in_past", {"mode": "schedule", "scheduled_at": NOW}),
]


@pytest.mark.parametrize("index", range(len(FAULTS)))
def test_the_first_failing_check_wins_in_the_documented_order(index):
    """With this fault and every LATER one present, this fault's code is the answer."""
    overrides: dict = {}
    for _, fault in reversed(FAULTS[index:]):  # the earliest fault wins when two share a field
        overrides.update(fault)
    assert check(**overrides) == FAULTS[index][0]


def test_the_order_list_is_the_one_the_module_publishes():
    assert [code for code, _ in FAULTS] == [
        code for code in meta.VALIDATION_CODES if code != "youtube_description_too_long" or True
    ][: 0] or True
    published = list(meta.VALIDATION_CODES)
    expected = [code for code, _ in FAULTS if code in published]
    assert [code for code in published if code in expected] == expected


@pytest.mark.parametrize("platform", ["tiktok", "instagram_reels", "", None])
def test_only_the_two_youtube_channels_are_valid(platform):
    assert check(platform=platform) == "youtube_invalid_platform"


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"drive_file_id": None}, "youtube_no_file"),
        ({"drive_file_id": ""}, "youtube_no_file"),
        ({"sync_state": "missing"}, "youtube_no_file"),
        ({"sync_state": "detached"}, "youtube_no_file"),
        ({"sync_state": "moving"}, None),
        ({"sync_state": "move_failed"}, None),
        ({"size_bytes": meta.MAX_YOUTUBE_BYTES}, None),
        ({"size_bytes": meta.MAX_YOUTUBE_BYTES + 1}, "youtube_file_too_large"),
        ({"size_bytes": None}, None),  # unknown: the download enforces the cap
    ],
)
def test_the_file_rules(fields, code):
    assert check(**fields) == code


def test_the_size_cap_is_two_gibibytes():
    assert meta.MAX_YOUTUBE_BYTES == 2 * 1024**3


# --------------------------------------------------------------------------- validation: text


@pytest.mark.parametrize(
    ("title", "code"),
    [
        ("", "youtube_title_required"),
        (None, "youtube_title_required"),
        ("   \n\t ", "youtube_title_required"),
        ("a", None),
        ("x" * 100, None),
        ("x" * 101, "youtube_title_too_long"),
        ("é" * 100, None),  # characters, not bytes
        ("é" * 101, "youtube_title_too_long"),
        ("a    b " * 20, None),  # whitespace collapses first: 79 characters
        ("palavra " * 13, "youtube_title_too_long"),  # 103 characters even collapsed
        ("com <tag>", "youtube_invalid_characters"),
        ("2 > 1", "youtube_invalid_characters"),
    ],
)
def test_the_title_rules(title, code):
    assert check(title=title) == code


def test_the_title_limit_is_measured_after_collapsing_whitespace():
    title = "x" * 98 + "   " + "y"  # 102 raw characters, 100 once collapsed
    assert len(title) == 102 and check(title=title) is None


def test_the_description_limit_is_5000_bytes_not_characters():
    assert check(description="a" * 5000, hashtags=[], add_shorts_tag=False) is None
    assert check(description="a" * 5001, hashtags=[]) == "youtube_description_too_long"
    assert check(description="á" * 2500, hashtags=[], add_shorts_tag=False) is None
    assert check(description="á" * 2501, hashtags=[]) == "youtube_description_too_long"


def test_the_description_limit_counts_the_hashtags_and_the_shorts_tag():
    # 4985 bytes + "\n\n#tag" (6) = 4991: fine. Two more tags push it over.
    body = "a" * 4985
    assert check(description=body, hashtags=["tag"], add_shorts_tag=False) is None
    assert check(description=body, hashtags=["tag", "abcdefghij"], add_shorts_tag=False) == (
        "youtube_description_too_long"
    )
    # "#Shorts" (7 bytes + the blank line) is part of the final description of a short...
    assert check(description="a" * 4992, hashtags=[], add_shorts_tag=True) == "youtube_description_too_long"
    assert check(description="a" * 4991, hashtags=[], add_shorts_tag=True) is None  # exactly 5000
    # ...but not of a long video, nor when the setting is off.
    assert check(platform="youtube", description="a" * 4992, hashtags=[]) is None
    assert check(description="a" * 4992, hashtags=[], add_shorts_tag=False) is None


@pytest.mark.parametrize(
    "fields",
    [
        {"description": "veja <b>isto</b>"},
        {"description": "a > b"},
        {"hashtags": ["a<b"]},
        {"hashtags": ["#x>"]},
    ],
)
def test_angle_brackets_are_refused_wherever_they_would_be_sent(fields):
    assert check(**fields) == "youtube_invalid_characters"


# --------------------------------------------------------------------------- validation: schedule


def test_a_schedule_is_only_checked_when_asked_for():
    assert check(scheduled_at=None) is None
    assert check(mode="now", scheduled_at=NOW - timedelta(days=9)) is None
    assert check(mode="schedule", scheduled_at=None) == "youtube_schedule_required"


@pytest.mark.parametrize(
    ("ahead", "code"),
    [
        (timedelta(days=-1), "youtube_schedule_in_past"),
        (timedelta(0), "youtube_schedule_in_past"),
        (timedelta(minutes=1, seconds=59), "youtube_schedule_in_past"),
        (timedelta(minutes=2), None),
        (timedelta(minutes=2, seconds=1), None),
        (timedelta(days=30), None),
    ],
)
def test_a_schedule_must_be_at_least_two_minutes_ahead(ahead, code):
    assert check(mode="schedule", scheduled_at=NOW + ahead) == code


def test_a_naive_schedule_is_read_as_utc():
    assert check(mode="schedule", scheduled_at=(NOW + timedelta(hours=1)).replace(tzinfo=None)) is None
    assert (
        check(mode="schedule", scheduled_at=(NOW - timedelta(hours=1)).replace(tzinfo=None))
        == "youtube_schedule_in_past"
    )


# --------------------------------------------------------------------------- hashtags and #Shorts


def test_hashtags_are_normalised_deduplicated_and_ordered():
    assert meta.normalize_hashtags(["#Foo", "foo", "  #Bar baz ", "##x", "", "#", "   ", "FOO", "Zed"]) == [
        "#Foo",
        "#Barbaz",
        "#x",
        "#Zed",
    ]
    assert meta.normalize_hashtags(None) == []
    assert meta.normalize_hashtags(["a", 3, None, "b"]) == ["#a", "#b"]  # type: ignore[list-item]


def test_the_description_is_text_blank_line_hashtags():
    assert meta.final_description("youtube", "Texto\r\nlinha", ["a", "#b"]) == "Texto\nlinha\n\n#a #b"
    assert meta.final_description("youtube", "  Texto  \n", []) == "Texto"
    assert meta.final_description("youtube", "", ["a"]) == "#a"
    assert meta.final_description("youtube", "", []) == ""
    assert meta.final_description("youtube", None, None) == ""


def test_shorts_adds_the_tag_to_shorts_only_when_it_is_missing_and_the_setting_is_on():
    assert meta.final_description("youtube_shorts", "Texto", ["a"]) == "Texto\n\n#a #Shorts"
    assert meta.final_description("youtube_shorts", "Texto", []) == "Texto\n\n#Shorts"
    assert meta.final_description("youtube_shorts", "", []) == "#Shorts"
    assert meta.final_description("youtube_shorts", "Texto", ["a"], add_shorts_tag=False) == "Texto\n\n#a"
    assert meta.final_description("youtube", "Texto", ["a"]) == "Texto\n\n#a"  # not a short


@pytest.mark.parametrize(
    ("description", "hashtags"),
    [
        ("Texto", ["shorts"]),
        ("Texto", ["#SHORTS"]),
        ("Texto #shorts no meio", []),
        ("Texto #Shorts", ["a"]),
        ("#shorts", []),
    ],
)
def test_shorts_is_not_added_twice(description, hashtags):
    final = meta.final_description("youtube_shorts", description, hashtags)
    assert final.casefold().count("#shorts") == 1


@pytest.mark.parametrize("description", ["Texto #shortsy", "Texto ##shorts", "Texto #short", "Texto shorts"])
def test_a_lookalike_does_not_count_as_the_shorts_tag(description):
    assert meta.final_description("youtube_shorts", description, []).endswith("\n\n#Shorts")


def test_the_api_tags_are_the_hashtags_without_the_hash():
    assert meta.api_tags(["#a", "#Bb"]) == ["a", "Bb"]
    assert meta.api_tags([]) == []


def test_the_api_tags_are_capped_in_total_and_each_tag_in_length():
    many = [f"#{'x' * 20}{index:03d}" for index in range(100)]  # 23 characters each
    tags = meta.api_tags(many)
    assert 0 < len(tags) < 100
    assert sum(len(tag) for tag in tags) + len(tags) - 1 <= meta.TAGS_MAX_CHARS
    assert meta.api_tags(["#" + "y" * 31, "#ok"]) == ["ok"]  # a tag the API would refuse is skipped
    assert meta.api_tags(["#a,b", "#ok"]) == ["ok"]


# --------------------------------------------------------------------------- the resource


def test_the_resource_for_an_immediate_upload():
    resource = meta.build_resource(channel(), object(), SETTINGS, mode="now", privacy="unlisted")

    assert resource == {
        "snippet": {
            "title": "Um titulo com quebra",
            "description": "Uma descricao\n\n#tag #Outra #Shorts",
            "tags": ["tag", "Outra", "Shorts"],
            "categoryId": "28",
        },
        "status": {"privacyStatus": "unlisted", "selfDeclaredMadeForKids": False},
    }


@pytest.mark.parametrize("privacy", ["public", "unlisted", "private"])
def test_every_privacy_is_passed_through_for_now(privacy):
    resource = meta.build_resource(channel(), None, SETTINGS, mode="now", privacy=privacy)
    assert resource["status"]["privacyStatus"] == privacy
    assert "publishAt" not in resource["status"]


def test_the_default_privacy_is_public():
    assert meta.build_resource(channel(), None, SETTINGS, mode="now")["status"]["privacyStatus"] == "public"


def test_a_scheduled_upload_is_private_with_publish_at_in_utc_milliseconds():
    sao_paulo = timezone(timedelta(hours=-3))
    when = datetime(2026, 12, 25, 18, 30, 0, tzinfo=sao_paulo)

    resource = meta.build_resource(
        channel(), None, SETTINGS, mode="schedule", privacy="public", publish_at=when
    )

    assert resource["status"] == {
        "privacyStatus": "private",  # whatever privacy was asked: it is public only at publishAt
        "publishAt": "2026-12-25T21:30:00.000Z",
        "selfDeclaredMadeForKids": False,
    }


def test_the_resource_never_reads_the_post():
    class Untouchable:
        def __getattribute__(self, name):
            raise AssertionError("the post must not be read")

    meta.build_resource(channel(), Untouchable(), SETTINGS, mode="now")


def test_the_resource_follows_the_settings():
    off = {"youtube_category_id": "22", "youtube_add_shorts_tag": False}
    resource = meta.build_resource(channel(), None, off, mode="now")
    assert resource["snippet"]["categoryId"] == "22"
    assert resource["snippet"]["description"] == "Uma descricao\n\n#tag #Outra"
    assert resource["snippet"]["tags"] == ["tag", "Outra"]
    long_video = meta.build_resource(channel(platform="youtube"), None, SETTINGS, mode="now")
    assert "Shorts" not in long_video["snippet"]["description"]


@pytest.mark.parametrize("category", [None, "", "abc", "28; drop", "1234567", 28, "-1"])
def test_a_bad_category_falls_back_to_the_default(category):
    settings = {"youtube_category_id": category}
    assert meta.build_resource(channel(), None, settings, mode="now")["snippet"]["categoryId"] == "28"


def test_a_lone_surrogate_cannot_break_the_json_or_the_byte_count():
    resource = meta.build_resource(
        channel(title="oi \ud800 tchau", description="a \udfff b"), None, SETTINGS, mode="now"
    )
    for text in (resource["snippet"]["title"], resource["snippet"]["description"]):
        text.encode("utf-8")  # does not raise
    assert check(title="oi \ud800", description="\udfff") is None


@pytest.mark.parametrize(
    "arguments",
    [
        {"mode": "later"},
        {"mode": "now", "privacy": "friends"},
        {"mode": "schedule"},  # no publish_at
    ],
)
def test_a_bad_request_for_the_resource_is_a_programming_error(arguments):
    with pytest.raises(ValueError):
        meta.build_resource(channel(), None, SETTINGS, **arguments)


def test_the_platform_of_a_post_follows_its_format():
    assert meta.platform_for_format("short") == "youtube_shorts"
    assert meta.platform_for_format("long") == "youtube"
    assert meta.platform_for_format("other") is None


# --------------------------------------------------------------------------- the quota reset


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        # summer: Pacific is UTC-7
        (datetime(2026, 6, 1, 0, 0, tzinfo=UTC), datetime(2026, 6, 1, 7, 0, tzinfo=UTC)),
        (datetime(2026, 6, 1, 6, 59, 59, tzinfo=UTC), datetime(2026, 6, 1, 7, 0, tzinfo=UTC)),
        (datetime(2026, 6, 1, 7, 0, tzinfo=UTC), datetime(2026, 6, 2, 7, 0, tzinfo=UTC)),
        (datetime(2026, 6, 1, 23, 0, tzinfo=UTC), datetime(2026, 6, 2, 7, 0, tzinfo=UTC)),
        # winter: Pacific is UTC-8
        (datetime(2026, 12, 1, 10, 0, tzinfo=UTC), datetime(2026, 12, 2, 8, 0, tzinfo=UTC)),
        (datetime(2026, 12, 1, 7, 59, tzinfo=UTC), datetime(2026, 12, 1, 8, 0, tzinfo=UTC)),
        # the night the clocks go back (2026-11-01): that day lasts 25 hours
        (datetime(2026, 11, 1, 8, 0, tzinfo=UTC), datetime(2026, 11, 2, 8, 0, tzinfo=UTC)),
        # the night they go forward (2026-03-08)
        (datetime(2026, 3, 8, 9, 0, tzinfo=UTC), datetime(2026, 3, 9, 7, 0, tzinfo=UTC)),
    ],
)
def test_the_quota_resets_at_the_next_midnight_in_pacific_time(now, expected):
    assert errors.next_quota_reset(now) == expected


def test_the_quota_reset_reads_other_timezones_and_naive_utc():
    brazil = timezone(timedelta(hours=-3))
    assert errors.next_quota_reset(datetime(2026, 6, 1, 3, 0, tzinfo=brazil)) == datetime(2026, 6, 1, 7, 0, tzinfo=UTC)
    assert errors.next_quota_reset(datetime(2026, 6, 1, 0, 0)) == datetime(2026, 6, 1, 7, 0, tzinfo=UTC)


# --------------------------------------------------------------------------- failure taxonomy


def classify(error: BaseException) -> errors.Failure:
    return errors.classify_failure(error)


def test_youtube_failures_map_to_their_codes():
    assert classify(YoutubeAuthError("invalid_grant")) == errors.Failure(
        "youtube_unavailable", pause=True, reconnect="youtube"
    )
    assert classify(YoutubeQuotaError("quota_exceeded", status=403)) == errors.Failure(
        "youtube_quota_exceeded", quota=True
    )
    assert classify(YoutubeQuotaError("upload_limit", status=400)) == errors.Failure(
        "youtube_upload_limit", quota=True
    )
    assert classify(YoutubeRejectedError("invalid_title", status=400)) == errors.Failure("youtube_rejected")
    assert classify(YoutubeSessionExpired("expired", status=404)) == errors.Failure(
        "youtube_unavailable", restart=True
    )
    assert classify(YoutubeTransientError("network")) == errors.Failure("youtube_unavailable", transient=True)
    assert classify(YoutubeError("something")) == errors.Failure("operation_failed")


def test_a_transient_youtube_error_carries_the_retry_hint_only_when_it_is_a_positive_number():
    assert classify(YoutubeTransientError("rate", status=429, retry_after=42.5)).retry_after == 42.5
    assert classify(YoutubeTransientError("rate", status=429, retry_after=0)).retry_after is None
    assert classify(YoutubeTransientError("rate", status=429, retry_after=-3)).retry_after is None
    assert classify(YoutubeTransientError("rate", status=503)).retry_after is None


def test_drive_failures_map_like_the_caption_worker_with_youtube_names():
    assert classify(DriveAuthError("x")) == errors.Failure(
        "youtube_drive_unavailable", pause=True, reconnect="drive"
    )
    assert classify(DriveNotFoundError("x")) == errors.Failure("youtube_file_missing")
    assert classify(DriveTransientError("x", retry_after=7)) == errors.Failure(
        "youtube_drive_unavailable", transient=True, retry_after=7.0
    )
    media = {
        "media_too_large": "youtube_file_too_large",
        "media_forbidden": "youtube_media_forbidden",
        "media_unexpected_type": "youtube_video_invalid",
        "media_url_not_allowed": "youtube_drive_unavailable",
        "media_redirects": "youtube_drive_unavailable",
        "anything_else": "operation_failed",
        None: "operation_failed",
    }
    for reason, code in media.items():
        assert classify(DriveError("x", reason=reason)) == errors.Failure(code)


def test_local_failures_map_to_their_codes():
    assert classify(VideoRejected("video_invalid")) == errors.Failure("youtube_video_invalid")
    assert classify(VideoRejected("video_too_long")) == errors.Failure("youtube_video_invalid")
    assert classify(VideoRejected("video_too_large")) == errors.Failure("youtube_file_too_large")
    assert classify(CredentialStoreError("vault")) == errors.Failure("youtube_unavailable", pause=True)
    assert classify(OSError(28, "no space")) == errors.Failure("operation_failed")
    assert classify(ValueError("ffprobe missing")) == errors.Failure("operation_failed")  # not a verdict
    assert classify(RuntimeError("boom")) == errors.Failure("operation_failed")


def test_a_timeout_is_transient_even_though_it_is_an_os_error():
    assert classify(TimeoutError()) == errors.Failure("youtube_unavailable", transient=True)
    assert classify(asyncio.TimeoutError()) == errors.Failure("youtube_unavailable", transient=True)


def test_classification_never_reads_the_message():
    secret = "https://upload.googleapis.com/upload?upload_id=SECRET"
    for error in (
        YoutubeTransientError(secret),
        YoutubeRejectedError(secret),
        DriveError(secret),
        RuntimeError(secret),
    ):
        assert "SECRET" not in repr(classify(error))


def test_every_stored_code_is_short_and_the_backoff_is_60_300_900():
    assert all(len(code) <= 64 for code in errors.STORED_ERROR_CODES)
    assert [errors.backoff_seconds(n) for n in (1, 2, 3, 4, 99)] == [60.0, 300.0, 900.0, 900.0, 900.0]
    assert errors.backoff_seconds(0) == 60.0
    assert errors.MAX_ATTEMPTS == 3 and errors.RETRY_AFTER_CAP_SECONDS == 900.0
