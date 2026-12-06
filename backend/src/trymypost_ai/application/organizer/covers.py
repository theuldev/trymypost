"""Cover pictures: the image a person gives a post (a manual one has no Drive thumbnail to show).

Unlike the Drive thumbnail cache, which is rebuilt from Drive on demand, a cover is something the person chose and
cannot be rebuilt, so it lives under the data directory, one folder per account:

    <data>/organizer/covers/<user id>/<post id>.jpg

Whatever is uploaded is validated and re-encoded as a JPEG of at most ``MAX_EDGE_PIXELS`` on its longest side
(large enough for a 1280x720 YouTube thumbnail, and stripped of metadata such as the GPS position of a phone photo).
File names are the account's id and the post's UUID, both checked here, so no caller-controlled text ever reaches
the filesystem path. Which account a post belongs to is decided before this module is asked: the routes only call it
for a post the signed-in account owns.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from trymypost_ai.application.organizer import thumbnails
from trymypost_ai.infrastructure.config import APP_DATA_DIR

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_EDGE_PIXELS = 1280
MEDIA_TYPE = thumbnails.MEDIA_TYPE

_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def prepare_cover(content: bytes) -> bytes:
    """The JPEG to store for an uploaded picture. ``ValueError`` when it is not a readable, reasonably sized image."""
    return thumbnails.encode_jpeg(content, max_edge=MAX_EDGE_PIXELS)


class CoverStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self._root = Path(root) if root is not None else APP_DATA_DIR / "organizer" / "covers"

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, user_id: str, post_id: str) -> Path:
        """Where one cover is kept. ``ValueError`` unless ``user_id`` is a plain account id and ``post_id`` a UUID."""
        if not _USER_ID.fullmatch(user_id or ""):
            raise ValueError("cover folders are named after account ids")
        try:
            canonical = str(uuid.UUID(post_id))
        except (AttributeError, TypeError, ValueError):
            raise ValueError("covers are named after post UUIDs") from None
        if canonical != post_id:
            raise ValueError("covers are named after canonical post UUIDs")
        return self._root / user_id / f"{canonical}.jpg"

    def read(self, user_id: str, post_id: str) -> bytes | None:
        try:
            return self.path_for(user_id, post_id).read_bytes()
        except (ValueError, FileNotFoundError, IsADirectoryError, PermissionError):
            return None

    def write(self, user_id: str, post_id: str, jpeg: bytes) -> None:
        thumbnails.write_atomic(self.path_for(user_id, post_id), jpeg)

    def remove(self, user_id: str, post_id: str) -> None:
        try:
            self.path_for(user_id, post_id).unlink(missing_ok=True)
        except (ValueError, OSError):
            pass


def get_cover_store() -> CoverStore:
    """The process-wide store (also a FastAPI dependency, which tests replace with one in a temporary folder)."""
    return CoverStore()
