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
