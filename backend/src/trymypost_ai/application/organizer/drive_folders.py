"""The four mapped Drive folders and the questions the sync and move code ask about them.

Pure functions over the ``folders`` JSON stored in ``organizer_settings``
(``{"short_unposted": {"id": ..., "name": ...}, ...}``). A file's *format* is decided only
by which pair of folders it sits in, and nothing in the organizer ever moves a file outside
the two folders of its own format.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from trymypost_ai.application.organizer import rules

KINDS: tuple[str, ...] = ("unposted", "posted")


def folder_key(post_format: str, kind: str) -> str:
    return f"{post_format}_{kind}"


def _folder_id(folders: Mapping[str, Any] | None, post_format: str, kind: str) -> str | None:
    ref = (folders or {}).get(folder_key(post_format, kind))
    if isinstance(ref, Mapping) and ref.get("id"):
        return str(ref["id"])
    return None


@dataclass(frozen=True)
class FolderPair:
    """The folder a file of one format waits in, and the folder it moves to once posted."""

    unposted: str
    posted: str

    def desired(self, status: str) -> str:
        return self.posted if status == "posted" else self.unposted

    def kind_of(self, folder_id: str | None) -> str | None:
        if folder_id == self.unposted:
            return "unposted"
        if folder_id == self.posted:
            return "posted"
        return None


@dataclass(frozen=True)
class Placement:
    """Where a file sits among the mapped folders."""

    format: str
    kind: str
    folder_id: str


@dataclass(frozen=True)
class FolderMap:
    """All four folders; only built when every one is mapped and no two are the same."""

    pairs: Mapping[str, FolderPair]

    def locate(self, parents: Iterable[str]) -> Placement | None:
        """The first parent that is one of the mapped folders, or ``None``."""
        by_id = {
            pair_id: (post_format, kind)
            for post_format, pair in self.pairs.items()
            for kind, pair_id in (("unposted", pair.unposted), ("posted", pair.posted))
        }
        for parent in parents:
            if parent in by_id:
                post_format, kind = by_id[parent]
                return Placement(post_format, kind, parent)
        return None

    @property
    def listing_order(self) -> list[Placement]:
        """Unposted folders first, so a file is first seen where it waits to be posted."""
        return [
            Placement(post_format, kind, getattr(self.pairs[post_format], kind))
            for kind in KINDS
            for post_format in rules.FORMATS
        ]


def pair_for(folders: Mapping[str, Any] | None, post_format: str) -> FolderPair | None:
    """The two folders of one format, or ``None`` when either is unmapped or they coincide."""
    unposted = _folder_id(folders, post_format, "unposted")
    posted = _folder_id(folders, post_format, "posted")
    if unposted is None or posted is None or unposted == posted:
        return None
    return FolderPair(unposted, posted)


def folder_map(folders: Mapping[str, Any] | None) -> FolderMap | None:
    """``None`` unless the four folders are mapped to four different Drive folders."""
    ids: list[str] = []
    pairs: dict[str, FolderPair] = {}
    for post_format in rules.FORMATS:
        pair = pair_for(folders, post_format)
        if pair is None:
            return None
        pairs[post_format] = pair
        ids.extend((pair.unposted, pair.posted))
    if len(set(ids)) != len(ids):
        return None
    return FolderMap(pairs)


def mapped_ids(folders: Mapping[str, Any] | None) -> set[str]:
    return {
        folder_id
        for post_format in rules.FORMATS
        for kind in KINDS
        if (folder_id := _folder_id(folders, post_format, kind)) is not None
    }

