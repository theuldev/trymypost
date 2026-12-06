"""Pure folder-mapping rules: which folders count as mapped, where a file sits and where a posted one is filed."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from trymypost_ai.application.organizer.drive_folders import (
    POSTED_DEPTH,
    FolderPair,
    Placement,
    folder_map,
    mapped_ids,
    pair_for,
    posted_folder_path,
    posted_root_above,
    video_folder_name,
)

# The Drive client's own folder-name rule (``integrations.drive._FOLDER_NAME``): every name built here must pass it.
DRIVE_FOLDER_NAME = re.compile(r"^[0-9A-Za-z][0-9A-Za-z _-]{0,99}$")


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


# --------------------------------------------------------------------------- where a posted video is filed


def test_the_path_is_the_local_date_and_time_then_the_video_name():
    moment = datetime(2026, 12, 22, 14, 0, tzinfo=timezone.utc)

    assert posted_folder_path(moment, "America/Sao_Paulo", "RAG.mp4") == ("22_12_2026", "11_00", "RAG")
    assert posted_folder_path(moment, "America/New_York", "RAG.mp4") == ("22_12_2026", "09_00", "RAG")
    assert posted_folder_path(moment, None, "RAG.mp4")[1] == "11_00"  # the default zone is Sao Paulo
    assert posted_folder_path(moment, "Not/A_Zone", "RAG.mp4")[1] == "11_00"  # an unknown zone falls back too
    assert posted_folder_path(datetime(2026, 12, 22, 14, 0), None, "RAG.mp4")[1] == "11_00"  # naive means UTC


def test_the_date_follows_the_local_day_across_midnight():
    late = datetime(2026, 12, 23, 1, 30, tzinfo=timezone.utc)  # still the 22nd in Sao Paulo

    assert posted_folder_path(late, "America/Sao_Paulo", "a.mp4")[:2] == ("22_12_2026", "22_30")


@pytest.mark.parametrize(
    "file_name, folder",
    [
        ("RAG.mp4", "RAG"),
        ("Introdução ao RAG.mov", "Introducao ao RAG"),
        ("aula 1.2 (final).mp4", "aula 1 2 final"),
        ("  _-espaços  e   traços-_ .mp4", "espacos e tracos-_"),
        ("arquivo.tar.gz", "arquivo tar"),
        ("sem-extensao", "sem-extensao"),
        ("pasta/escondida/video.mp4", "video"),
        ("C:\\videos\\clip.mp4", "clip"),
        ("日本語.mp4", "video"),
        ("", "video"),
        (None, "video"),
        (".mp4", "mp4"),
    ],
)
def test_the_video_folder_is_the_file_name_without_its_extension_in_letters_drive_accepts(file_name, folder):
    name = video_folder_name(file_name)

    assert name == folder
    assert DRIVE_FOLDER_NAME.match(name) and name == name.strip()


def test_a_long_file_name_is_cut_to_what_a_folder_name_can_hold():
    name = video_folder_name("a" * 99 + " bcd.mp4")

    assert len(name) <= 100 and DRIVE_FOLDER_NAME.match(name) and name == name.strip()


@dataclass
class Folder:
    parents: tuple[str, ...]
    trashed: bool = False


def tree(**folders: Folder):
    async def lookup(folder_id: str) -> Folder | None:
        return folders.get(folder_id)

    return lookup


async def test_a_folder_one_to_three_levels_under_a_posted_folder_belongs_to_it():
    lookup = tree(
        date=Folder(("sp",)), time=Folder(("date",)), video=Folder(("time",)), extra=Folder(("video",)),
    )

    assert POSTED_DEPTH == 3
    for folder in ("date", "time", "video"):
        assert await posted_root_above(folder, {"sp", "lp"}, lookup) == "sp"
    assert await posted_root_above("extra", {"sp", "lp"}, lookup) is None  # four levels down: not ours


async def test_a_folder_is_not_ours_when_the_way_up_is_unclear_or_trashed():
    lookup = tree(
        other=Folder(("su",)),  # under the UNposted folder
        shared=Folder(("a", "b")),  # two parents: no single way up
        gone=Folder(("sp",), trashed=True),
        below_gone=Folder(("gone",)),
    )

    for folder in ("other", "shared", "gone", "below_gone", "unknown"):
        assert await posted_root_above(folder, {"sp"}, lookup) is None
