"""The four mapped Drive folders and the questions the sync and move code ask about them.

Pure functions over the ``folders`` JSON stored in ``organizer_settings``
(``{"short_unposted": {"id": ..., "name": ...}, ...}``), plus one walk up the folder tree
(``posted_root_above``) through a lookup the caller passes in. A file's *format* is decided only
by which pair of folders it sits in, and nothing in the organizer ever moves a file outside
the two folders of its own format.

A posted video is filed under the "posted" folder in ``dd_mm_yyyy/HH_MM/<video name>/`` of the
moment it was scheduled for (``posted_folder_path``). Anything one to ``POSTED_DEPTH`` levels under
the "posted" folder still counts as "posted" (the older ``dd-mm-yyyy HH-mm`` folders, one level
down, included): ``Placement.root_id`` names the mapped folder it belongs to, while ``folder_id``
stays the file's real parent.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Iterable, Mapping, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from trymypost_ai.application.organizer import rules

KINDS: tuple[str, ...] = ("unposted", "posted")

# Used to write the dated folders' names when the account has no posting slot to take a zone from.
DEFAULT_TIMEZONE = "America/Sao_Paulo"

# How far under a "posted" folder a video may sit and still count as posted: date, time and video
# folders. The older single ``dd-mm-yyyy HH-mm`` folder is one level down, so it is covered too.
POSTED_DEPTH = 3

VIDEO_FOLDER_FALLBACK = "video"
_VIDEO_FOLDER_MAX = 100
# What the Drive client accepts in a folder name: ASCII letters and digits first, then also spaces,
# dashes and underscores (anything else could alter its search query).
_NOT_ALLOWED = re.compile(r"[^0-9A-Za-z _-]+")


def _local(moment: datetime, timezone_name: str | None) -> datetime:
    try:
        zone = ZoneInfo(timezone_name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo(DEFAULT_TIMEZONE)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(zone)


def video_folder_name(file_name: str | None) -> str:
    """The name of the folder a posted video is filed into: its file name without the extension.

    Accents are dropped (``Introdução`` -> ``Introducao``) and anything else the Drive client does not
    accept in a folder name becomes a space, so the name is always one it can create.
    """
    stem = PurePosixPath((file_name or "").replace("\\", "/")).stem if file_name else ""
    ascii_only = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode("ascii")
    cleaned = " ".join(_NOT_ALLOWED.sub(" ", ascii_only).split())
    cleaned = cleaned.lstrip(" _-")[:_VIDEO_FOLDER_MAX].rstrip()
    return cleaned or VIDEO_FOLDER_FALLBACK


def posted_folder_path(moment: datetime, timezone_name: str | None, file_name: str | None) -> tuple[str, str, str]:
    """``(dd_mm_yyyy, HH_MM, video name)``: the folders a posted video is filed into, outermost first.

    ``moment`` is when the post was scheduled for (or posted, when it had no schedule), written in the
    account's time zone. Underscores instead of slashes and colons, which a folder name cannot hold.
    """
    local = _local(moment, timezone_name)
    return local.strftime("%d_%m_%Y"), local.strftime("%H_%M"), video_folder_name(file_name)


class _Folder(Protocol):
    parents: tuple[str, ...] | list[str]
    trashed: bool


async def posted_root_above(
    folder_id: str,
    roots: Collection[str],
    lookup: Callable[[str], Awaitable[_Folder | None]],
) -> str | None:
    """The "posted" folder (one of ``roots``) that ``folder_id`` sits under, else ``None``.

    ``folder_id`` is a file's parent: it may be one to ``POSTED_DEPTH`` levels under the root, and every
    folder on the way must have exactly one parent. ``lookup`` returns a folder (``None`` when it cannot
    be seen, or is not a folder); a trashed folder on the way means the file is not ours.
    """
    current = folder_id
    for _ in range(POSTED_DEPTH):
        folder = await lookup(current)
        if folder is None or folder.trashed:
            return None
        root = next((parent for parent in folder.parents if parent in roots), None)
        if root is not None:
            return root
        if len(folder.parents) != 1:
            return None
        current = folder.parents[0]
    return None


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
    """Where a file sits among the mapped folders.

    ``folder_id`` is the file's real parent; ``root_id`` is the mapped folder it belongs to when
    that parent is a folder under the "posted" folder (``None``: the parent is the mapped folder).
    """

    format: str
    kind: str
    folder_id: str
    root_id: str | None = None

    @property
    def root(self) -> str:
        return self.root_id or self.folder_id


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

    def posted_roots(self) -> dict[str, str]:
        """``{posted folder id: format}`` for the folders whose sub-folders count as posted."""
        return {pair.posted: post_format for post_format, pair in self.pairs.items()}

    def in_posted_folder(self, root_id: str, folder_id: str) -> Placement | None:
        """The placement of a file whose parent ``folder_id`` sits under ``root_id``."""
        post_format = self.posted_roots().get(root_id)
        if post_format is None:
            return None
        return Placement(post_format, "posted", folder_id, root_id)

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

