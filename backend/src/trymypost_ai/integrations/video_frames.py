"""One JPEG "contact sheet" with evenly spaced frames of a short video.

Providers other than Gemini cannot take a video, so the organizer sends them a single image: a grid
of frames in chronological order (left to right, top to bottom). The sheet keeps the video's aspect
ratio (a 9:16 clip gives tall cells, never stretched or squared) and is re-encoded in steps until it
fits `max_bytes`, because some hosted vision models limit inline base64 images (NVIDIA: ~180 KB).

Frames are decoded by our own FFmpeg (one short, time-limited call per frame) into temporary files
inside `workdir`, which are always removed. Nothing about the video is logged or put in an error.
"""
import asyncio
import contextlib
import io
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from trymypost_ai.infrastructure.video import VideoRejected, executable, run_tool

FRAME_TIMEOUT_SECONDS = 30
# Frames are decoded no larger than this (long edge, never upscaled): the sheet cells are smaller.
FRAME_LONG_EDGE = 480
GUTTER = 4
BACKGROUND = (16, 16, 16)
# (longest sheet edge in px, JPEG quality) from the best to the smallest; the last entry is the floor.
QUALITY_STEPS: tuple[tuple[int, int], ...] = (
    (1280, 80), (1280, 70), (1024, 70), (1024, 60), (896, 55), (768, 50), (640, 45), (512, 40), (448, 35),
)
_SCALE_FILTER = (
    f"scale=w='min({FRAME_LONG_EDGE},iw)':h='min({FRAME_LONG_EDGE},ih)':force_original_aspect_ratio=decrease"
)


# ---------------------------------------------------------------------------- pure helpers

def frame_timestamps(duration_s: float, count: int) -> list[float]:
    """Midpoint of each of `count` equal slices of the video, in seconds, in chronological order."""
    if count < 1:
        raise ValueError("count must be positive")
    return [round(duration_s * (index + 0.5) / count, 3) for index in range(count)]


@dataclass(frozen=True)
class GridPlan:
    """Geometry of the sheet: `columns` x `rows` cells of `cell_width` x `cell_height`, `gutter` apart."""

    columns: int
    rows: int
    cell_width: int
    cell_height: int
    gutter: int

    @property
    def width(self) -> int:
        return self.columns * self.cell_width + (self.columns + 1) * self.gutter

    @property
    def height(self) -> int:
        return self.rows * self.cell_height + (self.rows + 1) * self.gutter

    def origin(self, index: int) -> tuple[int, int]:
        """Top-left corner of cell `index` (row-major: left to right, then top to bottom)."""
        row, column = divmod(index, self.columns)
        return (self.gutter + column * (self.cell_width + self.gutter),
                self.gutter + row * (self.cell_height + self.gutter))


def plan_grid(frame_width: int, frame_height: int, columns: int, rows: int, max_edge: int,
              gutter: int = GUTTER) -> GridPlan:
    """Cells with the frame's own aspect ratio, as large as fits `max_edge` on both sheet sides.

    A cell is never larger than the frame (no upscaling). Vertical videos therefore give tall cells
    and a tall sheet, horizontal ones wide cells and a wide sheet.
    """
    if min(frame_width, frame_height, columns, rows) < 1:
        raise ValueError("frame size and grid must be positive")
    room_x = max_edge - (columns + 1) * gutter
    room_y = max_edge - (rows + 1) * gutter
    if room_x < columns or room_y < rows:
        raise ValueError("max_edge is too small for this grid")
    scale = min(1.0, room_x / (columns * frame_width), room_y / (rows * frame_height))
    cell_width = max(1, math.floor(frame_width * scale))
    cell_height = max(1, math.floor(frame_height * scale))
    return GridPlan(columns, rows, cell_width, cell_height, gutter)


def fit_in_cell(frame_width: int, frame_height: int, cell_width: int, cell_height: int) -> tuple[int, int]:
    """Largest size with the frame's aspect ratio that fits the cell (never larger than the cell)."""
    scale = min(cell_width / frame_width, cell_height / frame_height)
    return max(1, min(cell_width, round(frame_width * scale))), max(1, min(cell_height, round(frame_height * scale)))


def fit_to_budget(render: Callable[[int, int], bytes], steps: Sequence[tuple[int, int]], max_bytes: int) -> bytes:
    """First rendering (best quality first) within `max_bytes`; else the smallest one produced.

    `render(max_edge, quality)` returns the encoded sheet. The last step is the quality floor: when
    even that is too big the smallest result is returned and the caller proceeds with it.
    """
    if not steps:
        raise ValueError("steps must not be empty")
    smallest: bytes | None = None
    for max_edge, quality in steps:
        data = render(max_edge, quality)
        if len(data) <= max_bytes:
            return data
        if smallest is None or len(data) < len(smallest):
            smallest = data
    assert smallest is not None
    return smallest


# ---------------------------------------------------------------------------- composition

def compose_sheet(frames: Sequence, columns: int, rows: int, max_edge: int):
    """Paste PIL `frames` (chronological) into one grid image no larger than `max_edge` per side."""
    from PIL import Image

    if not frames or len(frames) > columns * rows:
        raise ValueError("unexpected number of frames")
    plan = plan_grid(frames[0].width, frames[0].height, columns, rows, max_edge)
    sheet = Image.new("RGB", (plan.width, plan.height), BACKGROUND)
    for index, frame in enumerate(frames):
        width, height = fit_in_cell(frame.width, frame.height, plan.cell_width, plan.cell_height)
        cell = frame if (width, height) == frame.size else frame.resize((width, height), Image.Resampling.LANCZOS)
        left, top = plan.origin(index)
        # Centre a frame that is smaller than the cell on one axis (aspect ratio is never changed).
        sheet.paste(cell, (left + (plan.cell_width - width) // 2, top + (plan.cell_height - height) // 2))
    return sheet


def _encode_jpeg(image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def _compose_from_files(paths: Sequence[Path], columns: int, rows: int, max_bytes: int) -> bytes:
    from PIL import Image

    frames = []
    try:
        for path in paths:
            with Image.open(path) as opened:
                frames.append(opened.convert("RGB"))
    except (OSError, ValueError, Image.DecompressionBombError):
        # UnidentifiedImageError is an OSError; nothing from the file is kept.
        raise VideoRejected("video_invalid") from None
    return fit_to_budget(
        lambda max_edge, quality: _encode_jpeg(compose_sheet(frames, columns, rows, max_edge), quality),
        QUALITY_STEPS, max_bytes,
    )


# ---------------------------------------------------------------------------- extraction

async def _run_extraction(video: Path, target: Path, seek: tuple[str, str]) -> bool:
    """One FFmpeg call; True when it wrote a frame. A failed/timed-out call is `video_invalid`."""
    try:
        await run_tool(
            "ffmpeg", "-v", "error", "-nostdin", "-y", *seek, "-i", str(video),
            "-frames:v", "1", "-an", "-sn", "-vf", _SCALE_FILTER, str(target),
            timeout=FRAME_TIMEOUT_SECONDS,
        )
    except ValueError:  # run_tool: non-zero exit or timeout (its message is never propagated)
        raise VideoRejected("video_invalid") from None
    try:
        return target.stat().st_size > 0
    except OSError:
        return False


async def _extract_frame(video: Path, target: Path, second: float) -> None:
    if await _run_extraction(video, target, ("-ss", f"{second:.3f}")):
        return
    # FFmpeg exits 0 without a frame when `second` lies past the last frame (the container duration is a
    # little longer than the last frame's time). Take the first frame of the last second instead.
    if await _run_extraction(video, target, ("-sseof", "-1")):
        return
    raise VideoRejected("video_invalid")


async def build_contact_sheet(video: Path, workdir: Path, *, duration_s: float, columns: int = 3,
                              rows: int = 3, max_bytes: int = 120_000) -> bytes:
    """Return ONE JPEG with `columns * rows` evenly spaced frames of `video`, within `max_bytes`.

    Frame `i` is taken at `(i + 0.5) / N` of `duration_s`. Raises `VideoRejected("video_invalid")` when a
    frame cannot be extracted or decoded (the plain `ValueError` of a missing FFmpeg is not translated).
    If even the smallest encoding exceeds `max_bytes` that smallest result is returned.
    """
    if columns < 1 or rows < 1:
        raise ValueError("columns and rows must be positive")
    if not isinstance(duration_s, (int, float)) or not math.isfinite(duration_s) or duration_s <= 0:
        raise VideoRejected("video_invalid")
    executable("ffmpeg")  # fail with the "tools unavailable" error before any work, not as a bad video
    workdir.mkdir(parents=True, exist_ok=True)
    count = columns * rows
    targets = [workdir / f"contact-frame-{index}.png" for index in range(count)]
    try:
        for target, second in zip(targets, frame_timestamps(float(duration_s), count)):
            await _extract_frame(video, target, second)
        return await asyncio.to_thread(_compose_from_files, targets, columns, rows, max_bytes)
    finally:
        for target in targets:
            with contextlib.suppress(OSError):
                target.unlink(missing_ok=True)
