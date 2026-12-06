"""Inspect/decode untrusted uploads before any provider call; no shell expansion."""
import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

MAX_VIDEO_BYTES = 250 * 1024 * 1024
MAX_DURATION = 180


def executable(name: str) -> str:
    suffix = ".exe" if sys.platform == "win32" else ""
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).parents[2])) / "video-tools" / (name + suffix)
    if bundled.is_file():
        return str(bundled)
    found = shutil.which(name)
    if not found:
        raise ValueError("FFmpeg/ffprobe indisponível. Reinstale o aplicativo com as ferramentas de vídeo.")
    return found


async def run_tool(name: str, *args: str, timeout: float = 180) -> bytes:
    # The desktop deliberately uses WindowsSelectorEventLoop, which cannot
    # create asyncio subprocess transports. Run pipe I/O in a worker thread.
    process = subprocess.Popen(
        [executable(name), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
    )
    try:
        stdout, stderr = await asyncio.to_thread(process.communicate, timeout=timeout)
        if process.returncode:
            raise ValueError("Vídeo inválido ou corrompido. Não foi possível decodificar o arquivo.")
        return stdout
    except subprocess.TimeoutExpired:
        raise ValueError("O vídeo não pôde ser processado a tempo. Tente um arquivo menor.") from None
    finally:
        if process.poll() is None:
            process.kill()
            await asyncio.to_thread(process.wait)


async def extract_frame(path: Path, output: Path, seconds: float):
    await run_tool("ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", str(seconds), "-i", str(path),
                   "-frames:v", "1", "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease", str(output))
    if not output.is_file():
        raise ValueError("Não foi possível extrair esse frame.")


async def inspect_and_prepare(path: Path, directory: Path) -> dict:
    if path.stat().st_size > MAX_VIDEO_BYTES:
        raise ValueError("O vídeo excede 250 MB.")
    metadata = json.loads(await run_tool("ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path), timeout=30))
    streams = metadata.get("streams", [])
    visual = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    duration = float(metadata.get("format", {}).get("duration", 0))
    names = metadata.get("format", {}).get("format_name", "").split(",")
    # ISO BMFF signature + demuxer + decoded stream, never trust the suffix/MIME alone.
    with path.open("rb") as handle:
        signature = handle.read(12)
    if not visual or not {"mov", "mp4"}.intersection(names) or signature[4:8] not in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"):
        raise ValueError("Envie um MP4 ou MOV válido contendo vídeo.")
    if not math.isfinite(duration) or not 0 < duration <= MAX_DURATION:
        raise ValueError("O vídeo deve ter até 3 minutos e duração válida.")
    width, height = int(visual.get("width", 0)), int(visual.get("height", 0))
    if min(width, height) <= 0 or width * height > 33_177_600:
        raise ValueError("Resolução de vídeo inválida ou acima de 8K.")
    # Full decode catches truncated/corrupt streams before upload to AI.
    await run_tool("ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(path), "-f", "null", "-", timeout=240)
    await run_tool("ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(path), "-map", "0:v:0", "-map", "0:a?",
                   "-vf", "scale=1280:1280:force_original_aspect_ratio=decrease:force_divisible_by=2", "-c:v", "libx264",
                   "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
                   str(directory / "preview.mp4"), timeout=300)
    for index, fraction in enumerate((0.2, 0.5, 0.8)):
        await extract_frame(directory / "preview.mp4", directory / f"frame-{index}.png", duration * fraction)
    return {"duration": duration, "width": width, "height": height,
            "has_audio": any(s.get("codec_type") == "audio" for s in streams)}


class VideoRejected(ValueError):
    """A video that must not be sent to the provider; `code` is a stable, text-free reason."""

    CODES = ("video_too_long", "video_too_large", "video_invalid")

    def __init__(self, code: str):
        if code not in self.CODES:
            raise ValueError("Unsupported video rejection code")
        self.code = code
        super().__init__(code)


_ISO_BMFF_SIGNATURES = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip")


def _ffprobe_json(path: Path) -> dict:
    """Blocking ffprobe call (container/stream metadata only, no decoding)."""
    try:
        completed = subprocess.run(
            [executable("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
            **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
        )
        if completed.returncode:
            raise VideoRejected("video_invalid")
        metadata = json.loads(completed.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, UnicodeDecodeError):
        raise VideoRejected("video_invalid") from None
    if not isinstance(metadata, dict):
        raise VideoRejected("video_invalid")
    return metadata


def probe_for_analysis(path: Path) -> dict:
    """Cheap, header-only validation of a video before it is uploaded to the provider.

    Applies the same limits as `inspect_and_prepare` (size, MP4/MOV container, a real video
    stream, 0 < duration <= MAX_DURATION, resolution cap) using a single ffprobe call. It
    never decodes the file and never re-encodes or cuts frames.

    The call is blocking (a subprocess with a 30 s timeout): async callers must run it with
    `asyncio.to_thread`. Raises `VideoRejected` with a stable `code`; a missing ffprobe
    surfaces as the plain `ValueError` raised by `executable`.
    """
    try:
        size = path.stat().st_size
    except OSError:
        raise VideoRejected("video_invalid") from None
    if size > MAX_VIDEO_BYTES:
        raise VideoRejected("video_too_large")
    metadata = _ffprobe_json(path)
    streams = metadata.get("streams", [])
    streams = [s for s in streams if isinstance(s, dict)] if isinstance(streams, list) else []
    visual = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    container = metadata.get("format") if isinstance(metadata.get("format"), dict) else {}
    names = str(container.get("format_name", "")).split(",")
    try:
        with path.open("rb") as handle:
            signature = handle.read(12)
    except OSError:
        raise VideoRejected("video_invalid") from None
    if not visual or not {"mov", "mp4"}.intersection(names) or signature[4:8] not in _ISO_BMFF_SIGNATURES:
        raise VideoRejected("video_invalid")
    try:
        duration = float(container.get("duration", 0))
    except (TypeError, ValueError):
        raise VideoRejected("video_invalid") from None
    if not math.isfinite(duration) or duration <= 0:
        raise VideoRejected("video_invalid")
    if duration > MAX_DURATION:
        raise VideoRejected("video_too_long")
    try:
        width, height = int(visual.get("width", 0)), int(visual.get("height", 0))
    except (TypeError, ValueError):
        raise VideoRejected("video_invalid") from None
    if min(width, height) <= 0 or width * height > 33_177_600:
        raise VideoRejected("video_invalid")
    return {"duration": duration, "width": width, "height": height,
            "has_audio": any(s.get("codec_type") == "audio" for s in streams)}


# Containers YouTube takes that ffprobe names with these ``format_name`` tokens. MP4/MOV files
# also have to start like ISO BMFF; the others are recognised by ffprobe alone.
_UPLOAD_CONTAINERS = frozenset({"mov", "mp4", "matroska", "webm", "avi"})


def probe_for_upload(path: Path) -> dict:
    """Header-only validation of a video that is about to be published (not analysed).

    Same checks as `probe_for_analysis` (a real video stream, a known container, a finite
    positive duration, a sane resolution, one ffprobe call, no decoding) WITHOUT its length and
    size caps: the 180 s and 250 MB limits belong to the AI captions, not to a long video sent
    to YouTube. The size cap of the upload is the caller's (the engine enforces 2 GiB).

    Blocking, like `probe_for_analysis`: async callers use `asyncio.to_thread`. Raises
    `VideoRejected("video_invalid")` for anything unusable.
    """
    try:
        size = path.stat().st_size
    except OSError:
        raise VideoRejected("video_invalid") from None
    if size <= 0:
        raise VideoRejected("video_invalid")
    metadata = _ffprobe_json(path)
    streams = metadata.get("streams", [])
    streams = [s for s in streams if isinstance(s, dict)] if isinstance(streams, list) else []
    visual = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    container = metadata.get("format") if isinstance(metadata.get("format"), dict) else {}
    names = set(str(container.get("format_name", "")).split(","))
    if not visual or not _UPLOAD_CONTAINERS.intersection(names):
        raise VideoRejected("video_invalid")
    if {"mov", "mp4"}.intersection(names):
        try:
            with path.open("rb") as handle:
                signature = handle.read(12)
        except OSError:
            raise VideoRejected("video_invalid") from None
        if signature[4:8] not in _ISO_BMFF_SIGNATURES:
            raise VideoRejected("video_invalid")
    try:
        duration = float(container.get("duration", 0))
        width, height = int(visual.get("width", 0)), int(visual.get("height", 0))
    except (TypeError, ValueError):
        raise VideoRejected("video_invalid") from None
    if not math.isfinite(duration) or duration <= 0:
        raise VideoRejected("video_invalid")
    if min(width, height) <= 0 or width * height > 33_177_600:
        raise VideoRejected("video_invalid")
    return {"duration": duration, "width": width, "height": height,
            "has_audio": any(s.get("codec_type") == "audio" for s in streams)}

