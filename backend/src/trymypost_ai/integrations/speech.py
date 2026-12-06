"""Local speech transcription of a short video (faster-whisper, CPU, int8).

The organizer sends providers that cannot take a video a contact sheet of frames plus the *transcript*
of the speech. The transcript is produced on this computer: the audio is decoded by our own FFmpeg
and transcribed by a small Whisper model that is downloaded once (first use) into `model_dir`.

Privacy: neither the audio, the transcript nor any library message is ever logged or put in an error.
Every failure of this stage is the text-free `SpeechUnavailable`.
"""
import asyncio
import gc
import os
import re
import threading
from collections.abc import Callable
from pathlib import Path

from trymypost_ai.infrastructure.video import run_tool

# huggingface_hub reads these when it is first imported (lazily, by the default loader below).
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

SAMPLE_RATE = 16_000
DECODE_TIMEOUT_SECONDS = 180
DEFAULT_MODEL = "base"
DEFAULT_MAX_CHARS = 6000

_WHITESPACE = re.compile(r"\s+")
# One model in memory at a time, even if two captions run together (memory is the scarce resource).
_MODEL_LOCK = threading.Lock()


class SpeechUnavailable(Exception):
    """The speech model could not be prepared or run, or the audio could not be decoded.

    Carries only a stable `code`, never text from the video, the model or a library.
    """

    code = "ai_speech_unavailable"

    def __init__(self) -> None:
        super().__init__(self.code)


# ---------------------------------------------------------------------------- pure helpers

def normalize_transcript(parts) -> str:
    """Join segment texts, collapsing every run of whitespace into one space."""
    return _WHITESPACE.sub(" ", " ".join(str(part) for part in parts)).strip()


def truncate_at_word(text: str, max_chars: int) -> str:
    """At most `max_chars` characters, cut on a word boundary (a single huge word is cut hard)."""
    if max_chars < 1:
        return ""
    if len(text) <= max_chars:
        return text
    head = text[:max_chars]
    if text[max_chars].isspace():
        return head.rstrip()
    if " " in head:
        return head.rsplit(" ", 1)[0].rstrip()
    return head


# ---------------------------------------------------------------------------- model and audio

def default_loader(model_name: str, model_dir: Path | None):
    """Build the faster-whisper model; downloads it into `model_dir` the first time."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from faster_whisper import WhisperModel  # heavy (ctranslate2, av, tokenizers): import on first use only

    if model_dir is not None:
        model_dir.mkdir(parents=True, exist_ok=True)
    return WhisperModel(
        model_name, device="cpu", compute_type="int8", cpu_threads=min(4, os.cpu_count() or 2),
        download_root=str(model_dir) if model_dir else None,
    )


async def _decode_audio(video: Path):
    """16 kHz mono float32 samples of the first audio stream, decoded with our own FFmpeg."""
    import numpy as np

    try:
        raw = await run_tool(
            "ffmpeg", "-v", "error", "-nostdin", "-i", str(video), "-vn", "-sn", "-ac", "1",
            "-ar", str(SAMPLE_RATE), "-f", "f32le", "-", timeout=DECODE_TIMEOUT_SECONDS,
        )
    except ValueError:  # non-zero exit or timeout
        raw = None
    if raw is None:
        # The audio of a file that has audio could not be read. Raised outside the `except` so no
        # exception (and no text of it) stays chained to this one.
        raise SpeechUnavailable()
    usable = len(raw) - len(raw) % 4
    if usable <= 0:
        # FFmpeg decoded the track without error and it holds no samples: there is no speech to hear.
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype=np.float32, count=usable // 4).copy()  # writable, detached from `raw`


def _run_model(audio, language: str | None, model_name: str, model_dir: Path | None,
               loader: Callable, max_chars: int) -> str:
    """Blocking: load the model, transcribe, release the model. Any failure is `SpeechUnavailable`."""
    with _MODEL_LOCK:
        model = segments = None
        text: str | None = None
        try:
            model = loader(model_name, model_dir)
            segments, _info = model.transcribe(
                audio, language=language, beam_size=1, vad_filter=True, condition_on_previous_text=False,
            )
            # `segments` is a lazy generator: the actual decoding happens while it is consumed.
            text = normalize_transcript(segment.text for segment in segments)
        except Exception:
            text = None
        finally:
            segments = model = None  # the lazy `segments` generator also references the model
            gc.collect()  # give the model's memory back right away
    if text is None:
        # Raised outside the `except`: the library's exception (its message, its traceback and with it
        # the model) is not chained to this one and is freed.
        raise SpeechUnavailable()
    return truncate_at_word(text, max_chars)


async def transcribe(video: Path, workdir: Path, *, language: str | None, has_audio: bool,
                     model_name: str = DEFAULT_MODEL, model_dir: Path | None = None,
                     loader: Callable | None = None, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Transcript of the speech in `video` (empty when there is no audio or nobody speaks).

    `language` is a Whisper code ("pt", "en") or None to auto-detect. `loader(model_name, model_dir)`
    returns an object with faster-whisper's `transcribe`; tests inject a fake so no model is downloaded.
    `workdir` is accepted for call-shape parity with the frames stage; the audio is piped, never written.
    Raises `SpeechUnavailable` when the audio cannot be decoded or the model cannot be loaded or run.
    """
    if not has_audio:
        return ""
    audio = await _decode_audio(video)
    if audio.size == 0:
        return ""
    return await asyncio.to_thread(
        _run_model, audio, language, model_name, model_dir, loader or default_loader, max_chars,
    )
