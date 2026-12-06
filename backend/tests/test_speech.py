"""Local speech transcription: audio decoding with our FFmpeg, a fake model (never downloaded)."""
import asyncio
import gc
import os
import subprocess
import types
import sys
import threading
import time
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest

from trymypost_ai.infrastructure import video
from trymypost_ai.integrations import speech


def _has_ffmpeg() -> bool:
    try:
        video.executable("ffmpeg")
        return True
    except ValueError:
        return False


needs_ffmpeg = pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg not installed")

SECRET = "SECRET-SPEECH-TEXT"


@pytest.fixture(scope="module")
def clip_with_audio(tmp_path_factory) -> Path:
    if not _has_ffmpeg():
        pytest.skip("FFmpeg not installed")
    path = tmp_path_factory.mktemp("speech-clip") / "clip.mp4"
    command = [video.executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
               "color=c=blue:s=160x90:d=1", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    subprocess.run(command, check=True, capture_output=True)
    return path


class FakeModel:
    """Stands in for faster_whisper.WhisperModel: records the call, yields scripted segments."""

    def __init__(self, texts=("  Olá   mundo ", "tudo\nbem"), error: Exception | None = None):
        self.texts = texts
        self.error = error
        self.calls: list[tuple] = []

    def transcribe(self, audio, **kwargs):
        self.calls.append((audio, kwargs))
        error = self.error

        def segments():
            for index, text in enumerate(self.texts):
                if error is not None and index == 1:
                    raise error
                yield SimpleNamespace(text=text, start=index, end=index + 1)

        if error is not None and not self.texts:
            raise error
        return segments(), SimpleNamespace(language="pt")


def loader_for(model, record=None):
    def loader(model_name, model_dir):
        if record is not None:
            record.append((model_name, model_dir))
        return model

    return loader


# ---------------------------------------------------------------- pure helpers

def test_normalize_transcript_collapses_whitespace_and_blank_parts():
    assert speech.normalize_transcript(["  Olá   mundo ", "", "tudo\nbem\t!", "   "]) == "Olá mundo tudo bem !"
    assert speech.normalize_transcript([]) == ""


def test_truncate_cuts_on_a_word_boundary():
    text = "um dois três quatro cinco"
    assert speech.truncate_at_word(text, 100) == text
    assert speech.truncate_at_word(text, len(text)) == text
    assert speech.truncate_at_word(text, 14) == "um dois três"      # 'quatro' would be cut: dropped whole
    assert speech.truncate_at_word(text, 12) == "um dois três"      # the limit falls right after a word
    assert speech.truncate_at_word(text, 13) == "um dois três"      # ...or right on the space
    assert speech.truncate_at_word("palavragigante resto", 5) == "palav"  # a single huge word is cut hard
    assert speech.truncate_at_word(text, 0) == ""


@pytest.mark.parametrize("limit", [5, 7, 20, 33, 50])
def test_truncate_never_exceeds_the_limit_or_splits_words(limit):
    words = ("alpha beta gamma delta epsilon zeta " * 6).split()
    text = " ".join(words)
    cut = speech.truncate_at_word(text, limit)
    assert len(cut) <= limit
    assert cut == "" or cut.split() == words[: len(cut.split())] and text.startswith(cut)
    if len(cut) < len(text) and " " in text[:limit]:
        assert text[len(cut)] == " "  # cut at a boundary


def test_speech_unavailable_has_a_stable_code_and_never_carries_text():
    error = speech.SpeechUnavailable()
    assert error.code == "ai_speech_unavailable"
    assert error.args == ("ai_speech_unavailable",) and str(error) == "ai_speech_unavailable"
    assert isinstance(error, Exception)


def test_huggingface_telemetry_and_symlink_warnings_are_off():
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] == "1"


# ---------------------------------------------------------------- transcription

async def test_a_video_without_audio_returns_nothing_and_touches_nothing(tmp_path, monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError("must not decode audio")

    def no_loader(*args):
        raise AssertionError("must not load a model")

    monkeypatch.setattr(speech, "run_tool", forbidden)
    assert await speech.transcribe(tmp_path / "x.mp4", tmp_path, language="pt", has_audio=False, loader=no_loader) == ""


@needs_ffmpeg
async def test_audio_is_decoded_to_16khz_mono_float_and_transcribed(clip_with_audio, tmp_path):
    import numpy as np

    model = FakeModel()
    loads: list[tuple] = []
    model_dir = tmp_path / "models"
    text = await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True,
                                   model_dir=model_dir, loader=loader_for(model, loads))
    assert text == "Olá mundo tudo bem"
    assert loads == [("base", model_dir)]
    (audio, kwargs), = model.calls
    assert isinstance(audio, np.ndarray) and audio.dtype == np.float32 and audio.ndim == 1
    assert abs(audio.size - 16_000) < 2_000  # one second at 16 kHz
    assert float(np.abs(audio).max()) > 0.1  # the sine is really there
    assert audio.flags.writeable
    assert kwargs == {"language": "pt", "beam_size": 1, "vad_filter": True, "condition_on_previous_text": False}
    assert list(tmp_path.iterdir()) == []  # the audio is piped, never written to disk


@needs_ffmpeg
async def test_language_none_means_auto_detect_and_the_model_name_is_configurable(clip_with_audio, tmp_path):
    model = FakeModel(texts=("hello",))
    loads: list[tuple] = []
    text = await speech.transcribe(clip_with_audio, tmp_path, language=None, has_audio=True,
                                   model_name="small", loader=loader_for(model, loads))
    assert text == "hello" and loads == [("small", None)]
    assert model.calls[0][1]["language"] is None


@needs_ffmpeg
async def test_long_speech_is_cut_to_max_chars_on_a_word(clip_with_audio, tmp_path):
    words = ["palavra%02d" % index for index in range(40)]
    model = FakeModel(texts=(" ".join(words[:20]), " ".join(words[20:])))
    text = await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True, max_chars=100,
                                   loader=loader_for(model))
    assert 80 <= len(text) <= 100
    assert text.split() == words[: len(text.split())]  # whole words only
    full = await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True,
                                   loader=loader_for(FakeModel(texts=(" ".join(words),))))
    assert full == " ".join(words) and len(full) < speech.DEFAULT_MAX_CHARS


@needs_ffmpeg
async def test_silence_yields_an_empty_transcript(clip_with_audio, tmp_path):
    assert await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True,
                                   loader=loader_for(FakeModel(texts=()))) == ""


@needs_ffmpeg
async def test_the_model_is_released_after_use(clip_with_audio, tmp_path):
    refs = []

    def loader(model_name, model_dir):
        model = FakeModel()
        refs.append(weakref.ref(model))
        return model

    await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True, loader=loader)
    gc.collect()
    assert refs and refs[0]() is None

    def failing(model_name, model_dir):
        model = FakeModel(error=RuntimeError(SECRET))
        refs.append(weakref.ref(model))
        return model

    with pytest.raises(speech.SpeechUnavailable):
        await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True, loader=failing)
    gc.collect()
    assert refs[1]() is None  # also released when it failed


def _hf_errors():
    errors = [OSError(SECRET), ConnectionError(SECRET), TimeoutError(SECRET), RuntimeError(SECRET), ValueError(SECRET),
              PermissionError(SECRET), MemoryError()]
    try:
        from huggingface_hub import errors as hub_errors

        errors.append(hub_errors.LocalEntryNotFoundError(SECRET))
        errors.append(hub_errors.HfHubHTTPError(SECRET))
    except Exception:  # the library's error constructors vary between versions
        pass
    return errors


@needs_ffmpeg
@pytest.mark.parametrize("failure", _hf_errors(), ids=lambda error: type(error).__name__)
async def test_any_failure_to_load_the_model_is_speech_unavailable_without_text(clip_with_audio, tmp_path, failure):
    def loader(model_name, model_dir):
        raise failure

    with pytest.raises(speech.SpeechUnavailable) as raised:
        await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True, loader=loader)
    assert raised.value.code == "ai_speech_unavailable"
    assert SECRET not in str(raised.value) and SECRET not in repr(raised.value)
    assert raised.value.__cause__ is None and raised.value.__context__ is None


@needs_ffmpeg
async def test_a_failure_while_transcribing_is_speech_unavailable(clip_with_audio, tmp_path):
    model = FakeModel(error=RuntimeError(SECRET))
    with pytest.raises(speech.SpeechUnavailable) as raised:
        await speech.transcribe(clip_with_audio, tmp_path, language="pt", has_audio=True, loader=loader_for(model))
    assert SECRET not in repr(raised.value)


async def test_undecodable_audio_of_a_file_that_has_audio_is_not_silently_empty(tmp_path):
    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"this is not media at all")
    loaded = []
    with pytest.raises(speech.SpeechUnavailable):
        await speech.transcribe(corrupt, tmp_path, language="pt", has_audio=True,
                                loader=lambda *args: loaded.append(args))
    assert loaded == []  # no model is loaded for audio that could not be read


async def test_audio_decode_timeout_is_speech_unavailable(tmp_path, monkeypatch):
    async def timed_out(*args, **kwargs):
        raise ValueError("O vídeo não pôde ser processado a tempo.")

    monkeypatch.setattr(speech, "run_tool", timed_out)
    with pytest.raises(speech.SpeechUnavailable):
        await speech.transcribe(tmp_path / "x.mp4", tmp_path, language="pt", has_audio=True, loader=loader_for(FakeModel()))


async def test_decoding_uses_our_ffmpeg_with_the_expected_format_and_a_timeout(tmp_path, monkeypatch):
    seen = {}

    async def fake_run_tool(name, *args, timeout):
        seen.update(name=name, args=args, timeout=timeout)
        return b""

    monkeypatch.setattr(speech, "run_tool", fake_run_tool)
    # A decoded track without a single sample means there is nothing to say (not an error).
    assert await speech.transcribe(tmp_path / "x.mp4", tmp_path, language="pt", has_audio=True,
                                   loader=loader_for(FakeModel())) == ""
    args = seen["args"]
    assert seen["name"] == "ffmpeg" and seen["timeout"] <= 300
    for flag, value in (("-ar", "16000"), ("-ac", "1"), ("-f", "f32le")):
        assert args[args.index(flag) + 1] == value
    assert "-vn" in args and args[-1] == "-"


async def test_two_transcriptions_never_hold_a_model_at_the_same_time(tmp_path, monkeypatch):
    import numpy as np

    async def fake_run_tool(name, *args, timeout):
        return np.zeros(1600, dtype=np.float32).tobytes()

    monkeypatch.setattr(speech, "run_tool", fake_run_tool)
    active = 0
    peak = 0
    guard = threading.Lock()

    def loader(model_name, model_dir):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)

        class Model(FakeModel):
            def transcribe(self, audio, **kwargs):
                nonlocal active
                with guard:
                    active -= 1
                return super().transcribe(audio, **kwargs)

        return Model()

    results = await asyncio.gather(*(
        speech.transcribe(tmp_path / "x.mp4", tmp_path, language="pt", has_audio=True, loader=loader)
        for _ in range(3)
    ))
    assert results == ["Olá mundo tudo bem"] * 3
    assert peak == 1


# ---------------------------------------------------------------- default loader (no download)

def test_default_loader_configures_faster_whisper_for_cpu_int8(tmp_path, monkeypatch):
    try:
        import faster_whisper
    except ImportError:  # an optional extra: the loader only needs the name `WhisperModel` to exist
        faster_whisper = types.ModuleType("faster_whisper")
        faster_whisper.WhisperModel = None
        monkeypatch.setitem(sys.modules, "faster_whisper", faster_whisper)

    created = {}

    class FakeWhisperModel:
        def __init__(self, name, **kwargs):
            created.update(name=name, **kwargs)

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModel)
    model_dir = tmp_path / "cache" / "whisper"
    assert isinstance(speech.default_loader("base", model_dir), FakeWhisperModel)
    assert created["name"] == "base" and created["device"] == "cpu" and created["compute_type"] == "int8"
    assert 1 <= created["cpu_threads"] <= 4
    assert created["download_root"] == str(model_dir) and model_dir.is_dir()
    speech.default_loader("base", None)
    assert created["download_root"] is None


def test_the_speech_module_does_not_import_the_heavy_libraries_by_itself():
    code = ("import sys, trymypost_ai.integrations.speech; "
            "print(any(m in sys.modules for m in ('faster_whisper', 'ctranslate2', 'av', 'tokenizers', 'numpy')))")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.stdout.strip() == "False", result.stderr[-300:]

