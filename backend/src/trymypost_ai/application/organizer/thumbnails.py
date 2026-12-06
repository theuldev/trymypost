"""Thumbnail cache for Drive-linked posts.

Drive's ``thumbnailLink`` is a signed, short-lived URL. It is only ever used in memory to
fetch the picture through ``DriveClient.fetch_thumbnail``; it is never stored, logged or
returned. The picture is re-encoded as a small JPEG (so whatever Drive sent is validated as
a real raster image and stripped of metadata) and written to
``<cache dir>/organizer/thumbs/<post id>.jpg``.

The cache lives under the cache directory, not the data directory: it is rebuilt on demand
and is deliberately not part of backups. File names are always a server-generated post UUID,
checked here, so no caller-controlled text ever reaches the filesystem path.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from PIL import Image, UnidentifiedImageError

from trymypost_ai.integrations.drive import DriveAuthError, DriveClient, DriveError

logger = logging.getLogger(__name__)

THUMBNAIL_CONCURRENCY = 3
MAX_THUMBNAIL_BYTES = 2_000_000
MAX_SOURCE_PIXELS = 25_000_000
MAX_EDGE_PIXELS = 640
JPEG_QUALITY = 85
MEDIA_TYPE = "image/jpeg"


@dataclass(frozen=True)
class ThumbnailJob:
    """One picture to download. ``link`` is a secret-bearing URL: keep it out of any repr."""

    post_id: str
    link: str = field(repr=False)


@dataclass
class ThumbnailResult:
    cached: set[str] = field(default_factory=set)
    auth_failed: bool = False


def thumbs_dir(cache_dir: Path | str) -> Path:
    return Path(cache_dir) / "organizer" / "thumbs"


def thumbnail_path(cache_dir: Path | str, post_id: str) -> Path:
    """Path of one cached thumbnail. Raises ``ValueError`` unless ``post_id`` is a UUID."""
    try:
        canonical = str(uuid.UUID(post_id))
    except (AttributeError, TypeError, ValueError):
        raise ValueError("thumbnail names are post UUIDs") from None
    if canonical != post_id:
        raise ValueError("thumbnail names are canonical post UUIDs")
    directory = thumbs_dir(cache_dir)
    path = directory / f"{canonical}.jpg"
    if path.parent != directory:  # pragma: no cover - the canonical form has no separators
        raise ValueError("thumbnail path escapes the cache")
    return path


def encode_jpeg(content: bytes, max_edge: int = MAX_EDGE_PIXELS) -> bytes:
    """Re-encode any raster image as a JPEG whose longest side is at most ``max_edge`` pixels (never
    enlarged); ``ValueError`` if it is not an image."""
    try:
        with Image.open(io.BytesIO(content)) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > MAX_SOURCE_PIXELS:
                raise ValueError("thumbnail dimensions are not acceptable")
            image.load()
            if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
                rgba = image.convert("RGBA")
                flattened = Image.new("RGB", rgba.size, (255, 255, 255))
                flattened.paste(rgba, mask=rgba.getchannel("A"))
                picture = flattened
            else:
                picture = image.convert("RGB")
            picture.thumbnail((max_edge, max_edge))
            output = io.BytesIO()
            picture.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return output.getvalue()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("thumbnail is not a readable image") from None


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.stem}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_cached(cache_dir: Path | str, post_id: str) -> bytes | None:
    try:
        path = thumbnail_path(cache_dir, post_id)
        return path.read_bytes()
    except (ValueError, FileNotFoundError, IsADirectoryError, PermissionError):
        return None


def is_cached(cache_dir: Path | str, post_id: str) -> bool:
    try:
        return thumbnail_path(cache_dir, post_id).is_file()
    except ValueError:
        return False


def remove_cached(cache_dir: Path | str, post_id: str) -> None:
    try:
        thumbnail_path(cache_dir, post_id).unlink(missing_ok=True)
    except (ValueError, OSError):
        pass


async def download_thumbnail(
    client: DriveClient, cache_dir: Path | str, job: ThumbnailJob
) -> bool:
    """Fetch, validate and cache one thumbnail. ``True`` on success.

    Failures other than a dead login are non-fatal (``False``): a missing picture must never
    fail a sync. ``DriveAuthError`` propagates so the caller can ask for a reconnect.
    """
    try:
        fetched = await client.fetch_thumbnail(job.link, MAX_THUMBNAIL_BYTES)
        data = await asyncio.to_thread(encode_jpeg, fetched.content)
        await asyncio.to_thread(write_atomic, thumbnail_path(cache_dir, job.post_id), data)
        return True
    except DriveAuthError:
        raise
    except DriveError as error:
        logger.info("thumbnail not cached (%s)", error.reason or type(error).__name__)
    except (ValueError, OSError) as error:
        logger.info("thumbnail not cached (%s)", type(error).__name__)
    return False


async def download_many(
    client: DriveClient,
    cache_dir: Path | str,
    jobs: Iterable[ThumbnailJob],
    *,
    concurrency: int = THUMBNAIL_CONCURRENCY,
) -> ThumbnailResult:
    """Download thumbnails with bounded concurrency, collecting which posts got one."""
    result = ThumbnailResult()
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(job: ThumbnailJob) -> None:
        async with semaphore:
            if result.auth_failed:
                return
            try:
                if await download_thumbnail(client, cache_dir, job):
                    result.cached.add(job.post_id)
            except DriveAuthError:
                result.auth_failed = True

    await asyncio.gather(*(one(job) for job in jobs))
    return result

