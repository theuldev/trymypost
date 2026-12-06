"""Pure slot logic: DST-correct occurrence expansion and free-slot assignment.

A posting slot is a wall-clock time ("18:00") on some weekdays in an IANA timezone.
Occurrences are instants in UTC. Nothing here touches the database.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Sequence
from zoneinfo import ZoneInfo

UTC = timezone.utc
SEARCH_WINDOW_DAYS = 90
MAX_OCCURRENCE_RANGE_DAYS = 62
_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


@dataclass(frozen=True)
class SlotSpec:
    id: str
    weekdays: tuple[int, ...]
    time: str
    format: str
    platforms: tuple[str, ...]
    active: bool
    timezone: str


@dataclass(frozen=True)
class Occurrence:
    slot_id: str
    starts_at: datetime
    format: str
    platforms: tuple[str, ...]


@dataclass(frozen=True)
class ScheduledPost:
    """A non-posted post and every instant it occupies."""

    post_id: str
    format: str
    instants: tuple[datetime, ...]


@dataclass(frozen=True)
class Candidate:
    post_id: str
    format: str
    # Channel platforms of the post, or the default channels of its format when it has none.
    platforms: tuple[str, ...]
    ready: bool = True


@dataclass(frozen=True)
class Assignment:
    post_id: str
    scheduled_at: datetime
    slot_id: str


@dataclass(frozen=True)
class AssignmentPlan:
    assignments: tuple[Assignment, ...]
    unassigned: tuple[str, ...]


def is_valid_timezone(name: str) -> bool:
    if not name or not name.strip() or name != name.strip():
        return False
    try:
        ZoneInfo(name)
    except Exception:  # unknown key, invalid path, missing tz database, directory name...
        return False
    return True


def is_valid_time(value: str) -> bool:
    return bool(_TIME_PATTERN.match(value))


def parse_time(value: str) -> time:
    match = _TIME_PATTERN.match(value)
    if not match:
        raise ValueError(f"invalid time {value!r}, expected HH:MM")
    return time(int(match.group(1)), int(match.group(2)))


def to_minute(value: datetime) -> datetime:
    """UTC, truncated to the minute: the resolution at which slots and posts are compared."""
    return value.astimezone(UTC).replace(second=0, microsecond=0)


def _local_to_utc(day: date, at: time, zone: ZoneInfo) -> datetime | None:
    """Wall-clock time in `zone` as a UTC instant.

    A time skipped by a spring-forward gap does not exist and returns None. A repeated
    time (fall-back) resolves to its first occurrence (fold=0).
    """
    naive = datetime.combine(day, at)
    local = naive.replace(tzinfo=zone, fold=0)
    instant = local.astimezone(UTC)
    if instant.astimezone(zone).replace(tzinfo=None) != naive:
        return None
    return instant


def expand_occurrences(
    slots: Iterable[SlotSpec], start: datetime, end: datetime
) -> list[Occurrence]:
    """Every occurrence of every active slot with `start <= starts_at < end`.

    Sorted by instant, then slot id.
    """
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    found: list[Occurrence] = []
    if end <= start:
        return found
    for slot in slots:
        if not slot.active or not slot.weekdays:
            continue
        zone = ZoneInfo(slot.timezone)
        at = parse_time(slot.time)
        weekdays = set(slot.weekdays)
        day = start.astimezone(zone).date()
        last_day = end.astimezone(zone).date()
        while day <= last_day:
            if day.isoweekday() in weekdays:
                instant = _local_to_utc(day, at, zone)
                if instant is not None and start <= instant < end:
                    found.append(Occurrence(slot.id, instant, slot.format, slot.platforms))
            day += timedelta(days=1)
    found.sort(key=lambda item: (item.starts_at, item.slot_id))
    return found


def find_occurrence(slot: SlotSpec, starts_at: datetime) -> Occurrence | None:
    """The occurrence of `slot` that starts at this minute, if there is one."""
    moment = to_minute(starts_at)
    matches = expand_occurrences([slot], moment, moment + timedelta(minutes=1))
    return matches[0] if matches else None


def format_compatible(slot_format: str, post_format: str) -> bool:
    return slot_format == "any" or slot_format == post_format


def platforms_compatible(slot_platforms: Sequence[str], post_platforms: Sequence[str]) -> bool:
    """An empty slot platform list accepts every channel."""
    return not slot_platforms or bool(set(slot_platforms) & set(post_platforms))


def index_scheduled(posts: Iterable[ScheduledPost]) -> dict[datetime, list[tuple[str, str]]]:
    """Minute -> [(post_id, format)] for every non-posted post's instants."""
    index: dict[datetime, list[tuple[str, str]]] = {}
    for post in posts:
        for instant in {to_minute(value) for value in post.instants}:
            index.setdefault(instant, []).append((post.post_id, post.format))
    return index


def occupants(
    occurrence: Occurrence, index: dict[datetime, list[tuple[str, str]]]
) -> list[str]:
    """Ids of scheduled posts whose format fits the slot and whose instant is this one."""
    return sorted(
        post_id
        for post_id, post_format in index.get(occurrence.starts_at, ())
        if format_compatible(occurrence.format, post_format)
    )


def plan_assignments(
    candidates: Sequence[Candidate],
    occurrences: Sequence[Occurrence],
    scheduled: Iterable[ScheduledPost] = (),
    *,
    only_ready: bool = False,
) -> AssignmentPlan:
    """First-come-first-served placement of candidates into free occurrences.

    Candidates are served in the order given (oldest first, set by the caller); each one
    takes the earliest free occurrence whose slot format and platforms fit. An occurrence
    is free when no scheduled post occupies it and nothing planned earlier in this same
    pass occupies it. "Occupies" uses the same rule as `occupants`: a post at that exact
    minute with a format compatible with the slot, so a plan can always be applied.
    Nothing is persisted.
    """
    index = index_scheduled(scheduled)
    ordered = sorted(occurrences, key=lambda item: (item.starts_at, item.slot_id))
    assignments: list[Assignment] = []
    unassigned: list[str] = []
    for candidate in candidates:
        if only_ready and not candidate.ready:
            unassigned.append(candidate.post_id)
            continue
        chosen: Occurrence | None = None
        for occurrence in ordered:
            if not format_compatible(occurrence.format, candidate.format):
                continue
            if not platforms_compatible(occurrence.platforms, candidate.platforms):
                continue
            if occupants(occurrence, index):
                continue
            chosen = occurrence
            break
        if chosen is None:
            unassigned.append(candidate.post_id)
            continue
        assignments.append(Assignment(candidate.post_id, chosen.starts_at, chosen.slot_id))
        index.setdefault(chosen.starts_at, []).append((candidate.post_id, candidate.format))
    return AssignmentPlan(tuple(assignments), tuple(unassigned))
