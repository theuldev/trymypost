"""Pure folder-mapping rules: which folders count as mapped and where a file sits."""
from __future__ import annotations

from trymypost_ai.application.organizer.drive_folders import (
    FolderPair,
    Placement,
    folder_map,
    mapped_ids,
    pair_for,
)


def ref(identifier: str) -> dict:
    return {"id": identifier, "name": identifier}


FULL = {
    "short_unposted": ref("su"),
    "short_posted": ref("sp"),
    "long_unposted": ref("lu"),
    "long_posted": ref("lp"),
}


def test_a_full_distinct_mapping_builds_a_folder_map():
    mapping = folder_map(FULL)

    assert mapping is not None
    assert mapping.pairs["short"] == FolderPair("su", "sp")
    assert mapping.pairs["long"] == FolderPair("lu", "lp")
    assert [(p.format, p.kind, p.folder_id) for p in mapping.listing_order] == [
        ("short", "unposted", "su"),
        ("long", "unposted", "lu"),
        ("short", "posted", "sp"),
        ("long", "posted", "lp"),
    ]


def test_any_missing_or_repeated_folder_means_not_configured():
    assert folder_map({**FULL, "long_posted": None}) is None
    assert folder_map({**FULL, "long_posted": {"name": "no id"}}) is None
    assert folder_map({**FULL, "long_posted": ref("su")}) is None  # one folder, two roles
    assert folder_map({}) is None and folder_map(None) is None


def test_a_file_is_located_by_its_first_mapped_parent():
    mapping = folder_map(FULL)

    assert mapping.locate(["elsewhere", "sp"]) == Placement("short", "posted", "sp")
    assert mapping.locate(["lu"]) == Placement("long", "unposted", "lu")
    assert mapping.locate(["elsewhere"]) is None and mapping.locate([]) is None


def test_the_pair_of_one_format_only_needs_its_own_two_folders():
    partial = {"short_unposted": ref("su"), "short_posted": ref("sp")}

    assert pair_for(partial, "short") == FolderPair("su", "sp")
    assert pair_for(partial, "long") is None
    assert pair_for({"short_unposted": ref("x"), "short_posted": ref("x")}, "short") is None
    assert mapped_ids(partial) == {"su", "sp"}


def test_a_pair_knows_where_a_status_belongs():
    pair = FolderPair("su", "sp")

    assert [pair.desired(status) for status in ("new", "draft", "scheduled", "posted")] == [
        "su", "su", "su", "sp"
    ]
    assert (pair.kind_of("su"), pair.kind_of("sp"), pair.kind_of("zz"), pair.kind_of(None)) == (
        "unposted", "posted", None, None
    )
