"""Pure tests for slot expansion (DST-correct) and free-slot assignment."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from trymypost_ai.application.organizer import slots
from trymypost_ai.application.organizer.slots import (
    Candidate,
    Occurrence,
    ScheduledPost,
    SlotSpec,
)

UTC = timezone.utc
ALL_DAYS = (1, 2, 3, 4, 5, 6, 7)
SP = "America/Sao_Paulo"
NY = "America/New_York"


def utc(*parts) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def slot(slot_id="s1", time="18:00", tz=SP, weekdays=ALL_DAYS, format="any", platforms=(), active=True):
    return SlotSpec(slot_id, tuple(weekdays), time, format, tuple(platforms), active, tz)


def starts(occurrences) -> list[datetime]:
    return [item.starts_at for item in occurrences]


# --------------------------------------------------------------------------- expansion


def test_sao_paulo_has_no_dst_so_the_offset_is_minus_three_all_year():
    summer = slots.expand_occurrences([slot(time="21:00")], utc(2026, 12, 1, 12), utc(2026, 12, 2, 12))
    winter = slots.expand_occurrences([slot(time="21:00")], utc(2026, 7, 1, 12), utc(2026, 7, 2, 12))
    # 21:00 -03:00 is 00:00Z on the next day, in both seasons.
    assert starts(summer) == [utc(2026, 12, 2, 0, 0)]
    assert starts(winter) == [utc(2026, 7, 2, 0, 0)]


def test_range_is_inclusive_of_start_and_exclusive_of_end():
    daily = [slot(time="21:00")]
    exact = utc(2026, 12, 2, 0, 0)  # 21:00 on Dec 1 in Sao Paulo
    assert starts(slots.expand_occurrences(daily, exact, exact + timedelta(days=1))) == [exact]
    assert starts(slots.expand_occurrences(daily, exact + timedelta(minutes=1), exact + timedelta(days=1))) == []
    assert slots.expand_occurrences(daily, exact, exact) == []
    assert slots.expand_occurrences(daily, exact + timedelta(days=1), exact) == []


def test_local_date_can_differ_from_the_utc_date_at_both_ends_of_the_range():
    # 22:00 local on Dec 1 is 01:00Z on Dec 2: the range starts on Dec 2 in UTC.
    occurrences = slots.expand_occurrences([slot(time="22:00")], utc(2026, 12, 2, 0, 0), utc(2026, 12, 2, 2, 0))
    assert starts(occurrences) == [utc(2026, 12, 2, 1, 0)]
    # East of UTC the local day starts before the UTC day does: 08:00 in Tokyo is 23:00Z the day before.
    tokyo = slots.expand_occurrences([slot(time="08:00", tz="Asia/Tokyo")], utc(2026, 12, 1, 22, 0), utc(2026, 12, 1, 23, 30))
    assert starts(tokyo) == [utc(2026, 12, 1, 23, 0)]


def test_weekdays_are_iso_with_monday_as_one():
    monday_only = [slot(weekdays=(1,), time="12:00")]
    found = slots.expand_occurrences(monday_only, utc(2026, 12, 1), utc(2026, 12, 15))
    assert [item.starts_at.weekday() for item in found] == [0, 0]  # Dec 7 and Dec 14 2026 are Mondays
    assert starts(found) == [utc(2026, 12, 7, 15, 0), utc(2026, 12, 14, 15, 0)]
    sunday = slots.expand_occurrences([slot(weekdays=(7,), time="12:00")], utc(2026, 12, 1), utc(2026, 12, 15))
    assert starts(sunday) == [utc(2026, 12, 6, 15, 0), utc(2026, 12, 13, 15, 0)]


def test_inactive_slots_and_empty_weekdays_produce_nothing():
    assert slots.expand_occurrences([slot(active=False)], utc(2026, 12, 1), utc(2026, 12, 8)) == []
    assert slots.expand_occurrences([slot(weekdays=())], utc(2026, 12, 1), utc(2026, 12, 8)) == []


def test_occurrences_are_sorted_by_instant_then_slot_id():
    found = slots.expand_occurrences(
        [slot("b", "18:00"), slot("a", "18:00"), slot("c", "09:00")], utc(2026, 12, 1), utc(2026, 12, 2)
    )
    assert [(item.slot_id, item.starts_at) for item in found] == [
        ("c", utc(2026, 12, 1, 12, 0)),
        ("a", utc(2026, 12, 1, 21, 0)),
        ("b", utc(2026, 12, 1, 21, 0)),
    ]


def test_occurrence_carries_the_slot_format_and_platforms():
    found = slots.expand_occurrences([slot(format="short", platforms=("tiktok",))], utc(2026, 12, 1), utc(2026, 12, 2))
    assert found == [Occurrence("s1", utc(2026, 12, 1, 21, 0), "short", ("tiktok",))]


def test_new_york_offset_follows_the_season():
    winter = slots.expand_occurrences([slot(time="18:00", tz=NY)], utc(2026, 2, 1), utc(2026, 2, 2))
    summer = slots.expand_occurrences([slot(time="18:00", tz=NY)], utc(2026, 7, 1), utc(2026, 7, 2))
    assert starts(winter) == [utc(2026, 2, 1, 23, 0)]  # EST, UTC-5
    assert starts(summer) == [utc(2026, 7, 1, 22, 0)]  # EDT, UTC-4


def test_spring_forward_skips_a_nonexistent_local_time():
    # 2026-03-08: 02:00 jumps to 03:00 in New York, so 02:30 does not exist that day.
    found = slots.expand_occurrences([slot(time="02:30", tz=NY)], utc(2026, 3, 6), utc(2026, 3, 11))
    assert starts(found) == [
        utc(2026, 3, 6, 7, 30),   # Mar 6, EST (UTC-5)
        utc(2026, 3, 7, 7, 30),   # Mar 7, EST
        # Mar 8 is skipped
        utc(2026, 3, 9, 6, 30),   # Mar 9, EDT (UTC-4)
        utc(2026, 3, 10, 6, 30),  # Mar 10, EDT
    ]


def test_spring_forward_day_keeps_times_around_the_gap():
    found = slots.expand_occurrences(
        [slot("a", "01:59", tz=NY), slot("b", "03:00", tz=NY), slot("c", "12:00", tz=NY)],
        utc(2026, 3, 8, 0, 0),
        utc(2026, 3, 9, 0, 0),
    )
    assert [(item.slot_id, item.starts_at) for item in found] == [
        ("a", utc(2026, 3, 8, 6, 59)),   # 01:59 EST
        ("b", utc(2026, 3, 8, 7, 0)),    # 03:00 EDT, one minute later in real time
        ("c", utc(2026, 3, 8, 16, 0)),   # 12:00 EDT
    ]


def test_fall_back_uses_the_first_of_two_ambiguous_instants():
    # 2026-11-01: 02:00 EDT falls back to 01:00 EST, so 01:30 happens twice; take the first (EDT).
    found = slots.expand_occurrences([slot(time="01:30", tz=NY)], utc(2026, 10, 31), utc(2026, 11, 3))
    assert starts(found) == [
        utc(2026, 10, 31, 5, 30),  # EDT
        utc(2026, 11, 1, 5, 30),   # first 01:30, still EDT (UTC-4); the repeat would be 06:30Z
        utc(2026, 11, 2, 6, 30),   # EST (UTC-5)
    ]


def test_fall_back_day_evening_slot_moves_by_one_hour_in_utc():
    found = slots.expand_occurrences([slot(time="18:00", tz=NY)], utc(2026, 10, 31), utc(2026, 11, 3))
    assert starts(found) == [utc(2026, 10, 31, 22, 0), utc(2026, 11, 1, 23, 0), utc(2026, 11, 2, 23, 0)]


def test_southern_hemisphere_dst_in_a_zone_that_changes_clocks():
    # Sydney springs forward on 2026-10-04 (02:00 -> 03:00), so 02:30 is skipped that day.
    found = slots.expand_occurrences([slot(time="02:30", tz="Australia/Sydney")], utc(2026, 10, 1), utc(2026, 10, 6))
    local_days = sorted(item.starts_at.astimezone(ZoneInfo("Australia/Sydney")).day for item in found)
    assert 4 not in local_days
    assert local_days == [2, 3, 5, 6]


def test_find_occurrence_matches_to_the_minute_and_rejects_other_instants():
    spec = slot(time="21:00")
    assert slots.find_occurrence(spec, utc(2026, 12, 2, 0, 0, 30)) == Occurrence(
        "s1", utc(2026, 12, 2, 0, 0), "any", ()
    )
    assert slots.find_occurrence(spec, utc(2026, 12, 2, 0, 1)) is None
    assert slots.find_occurrence(slot(time="21:00", active=False), utc(2026, 12, 2, 0, 0)) is None


@pytest.mark.parametrize(
    "name,valid",
    [
        ("America/Sao_Paulo", True),
        ("America/New_York", True),
        ("UTC", True),
        ("Europe/Lisbon", True),
        ("Mars/Olympus_Mons", False),
        ("", False),
        (" ", False),
        (" UTC", False),
        ("../etc/passwd", False),
        ("America", False),
        ("America/", False),
    ],
)
def test_timezone_validation(name, valid):
    assert slots.is_valid_timezone(name) is valid


@pytest.mark.parametrize("value,valid", [("00:00", True), ("23:59", True), ("09:05", True), ("24:00", False), ("9:05", False), ("12:60", False), ("12:5", False), ("", False), ("12:00:00", False)])
def test_time_validation(value, valid):
    assert slots.is_valid_time(value) is valid
    if valid:
        parsed = slots.parse_time(value)
        assert f"{parsed.hour:02d}:{parsed.minute:02d}" == value
    else:
        with pytest.raises(ValueError):
            slots.parse_time(value)


# --------------------------------------------------------------------------- assignment

DAY = utc(2026, 12, 1)  # 2026-12-01 is a Tuesday


def daily(slot_id="s1", time="18:00", days=7, **kwargs):
    return slots.expand_occurrences([slot(slot_id, time, **kwargs)], DAY, DAY + timedelta(days=days))


def cand(post_id, post_format="short", platforms=("tiktok", "instagram_reels", "youtube_shorts"), ready=True):
    return Candidate(post_id, post_format, tuple(platforms), ready)


def plan(candidates, occurrences, scheduled=(), **kwargs):
    result = slots.plan_assignments(candidates, occurrences, scheduled, **kwargs)
    return [(item.post_id, item.scheduled_at, item.slot_id) for item in result.assignments], list(result.unassigned)


def test_candidates_are_served_first_come_first_served_in_slot_order():
    assigned, unassigned = plan([cand("old"), cand("mid"), cand("new")], daily())
    assert assigned == [
        ("old", utc(2026, 12, 1, 21, 0), "s1"),
        ("mid", utc(2026, 12, 2, 21, 0), "s1"),
        ("new", utc(2026, 12, 3, 21, 0), "s1"),
    ]
    assert unassigned == []


def test_an_occurrence_is_used_once_per_preview():
    one_day = daily(days=1)
    assigned, unassigned = plan([cand("a"), cand("b")], one_day)
    assert assigned == [("a", utc(2026, 12, 1, 21, 0), "s1")]
    assert unassigned == ["b"]


def test_occupied_occurrences_are_skipped():
    occupant = ScheduledPost("busy", "short", (utc(2026, 12, 1, 21, 0),))
    assigned, _ = plan([cand("a")], daily(), [occupant])
    assert assigned == [("a", utc(2026, 12, 2, 21, 0), "s1")]


def test_occupancy_is_compared_to_the_minute():
    occupant = ScheduledPost("busy", "short", (utc(2026, 12, 1, 21, 0, 45),))
    assigned, _ = plan([cand("a")], daily(), [occupant])
    assert assigned[0][1] == utc(2026, 12, 2, 21, 0)


def test_a_post_of_another_format_does_not_occupy_a_format_specific_slot():
    long_post = ScheduledPost("long-one", "long", (utc(2026, 12, 1, 21, 0),))
    short_slot = daily(format="short")
    assert plan([cand("a")], short_slot, [long_post])[0] == [("a", utc(2026, 12, 1, 21, 0), "s1")]
    # An `any` slot is occupied by a post of either format.
    assert plan([cand("a")], daily(format="any"), [long_post])[0] == [("a", utc(2026, 12, 2, 21, 0), "s1")]


def test_format_compatibility():
    long_slot = daily("long-slot", "10:00", format="long")
    short_slot = daily("short-slot", "11:00", format="short")
    any_slot = daily("any-slot", "12:00", format="any")
    occurrences = sorted(long_slot + short_slot + any_slot, key=lambda item: (item.starts_at, item.slot_id))
    assert plan([cand("s", "short")], occurrences)[0] == [("s", utc(2026, 12, 1, 14, 0), "short-slot")]
    assert plan([cand("l", "long", ("youtube",))], occurrences)[0] == [("l", utc(2026, 12, 1, 13, 0), "long-slot")]
    assert plan([cand("s", "short")], any_slot)[0][0][2] == "any-slot"
    assert plan([cand("s", "short")], long_slot) == ([], ["s"])


def test_slot_platforms_must_intersect_the_post_platforms():
    youtube_only = daily("yt", "09:00", platforms=("youtube_shorts",))
    unrestricted = daily("any", "18:00")
    occurrences = sorted(youtube_only + unrestricted, key=lambda item: (item.starts_at, item.slot_id))
    tiktok_only = cand("t", platforms=("tiktok",))
    with_shorts = cand("y", platforms=("tiktok", "youtube_shorts"))
    assert plan([tiktok_only], occurrences)[0][0][2] == "any"
    assert plan([with_shorts], occurrences)[0][0][2] == "yt"
    assert plan([tiktok_only], youtube_only) == ([], ["t"])
    assert plan([cand("none", platforms=())], youtube_only) == ([], ["none"])
    assert plan([cand("none", platforms=())], unrestricted)[0][0][2] == "any"


def test_only_ready_skips_incomplete_posts_without_consuming_a_slot():
    candidates = [cand("draft", ready=False), cand("ready")]
    assigned, unassigned = plan(candidates, daily(), only_ready=True)
    assert assigned == [("ready", utc(2026, 12, 1, 21, 0), "s1")]
    assert unassigned == ["draft"]
    # Without the flag readiness is ignored.
    assigned, unassigned = plan(candidates, daily())
    assert [item[0] for item in assigned] == ["draft", "ready"]
    assert unassigned == []


def test_slots_at_the_same_instant_do_not_double_book_compatible_posts():
    # Two slots at 18:00 share a minute. After the first post takes it, the second slot
    # is occupied too, exactly as `occupants` will report once the plan is applied.
    first_day = slots.expand_occurrences([slot("a", "18:00"), slot("b", "18:00")], DAY, DAY + timedelta(days=2))
    assigned, _ = plan([cand("one"), cand("two")], first_day)
    assert assigned == [("one", utc(2026, 12, 1, 21, 0), "a"), ("two", utc(2026, 12, 2, 21, 0), "a")]
    # A long-only slot at the same minute is a different format, so it stays free.
    mixed = slots.expand_occurrences(
        [slot("short", "18:00", format="short"), slot("long", "18:00", format="long")], DAY, DAY + timedelta(days=1)
    )
    assigned, _ = plan([cand("s", "short"), cand("l", "long", ("youtube",))], mixed)
    assert assigned == [("s", utc(2026, 12, 1, 21, 0), "short"), ("l", utc(2026, 12, 1, 21, 0), "long")]


def test_nothing_is_assigned_when_there_are_no_occurrences():
    assert plan([cand("a")], []) == ([], ["a"])


def test_plans_are_applicable_by_construction():
    """Every planned occurrence must be free under the same rule `occupants` uses."""
    candidates = [cand(f"p{index}") for index in range(10)]
    existing = [ScheduledPost("busy", "short", (utc(2026, 12, 2, 21, 0),))]
    result = slots.plan_assignments(candidates, daily(days=30), existing)
    index = slots.index_scheduled(existing)
    for item in result.assignments:
        occurrence = Occurrence(item.slot_id, item.scheduled_at, "any", ())
        assert slots.occupants(occurrence, index) == []
        index.setdefault(item.scheduled_at, []).append((item.post_id, "short"))
    assert len({item.scheduled_at for item in result.assignments}) == len(result.assignments)


def test_search_window_constants_follow_the_contract():
    assert slots.SEARCH_WINDOW_DAYS == 90
    assert slots.MAX_OCCURRENCE_RANGE_DAYS == 62
