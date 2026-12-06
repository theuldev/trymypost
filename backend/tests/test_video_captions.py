import asyncio
import json
import math
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors

from trymypost_ai.infrastructure import video
from trymypost_ai.infrastructure.provider_errors import ProviderFailure
from trymypost_ai.integrations import video_captions
from trymypost_ai.integrations.video_captions import (
    CaptionResult,
    CaptionText,
    NormalizedCaptions,
    PlatformCaption,
    ShortsDescription,
    generate_captions,
    normalize_result,
)

PROMPT = "PROMPT-SENTINEL analise o video"
GOOD_ANSWER = {
    "title": "Como automatizar o estoque da sua loja",
    "instagram_reels": {"caption": "Pare de contar estoque na mao. Veja como funciona.", "hashtags": ["#estoque", "#automacao"]},
    "tiktok": {"caption": "Estoque sem planilha? Olha isso.", "hashtags": ["#estoque", "#tecnologia"]},
    "youtube_shorts": {"description": "Como automatizar o estoque. byteswork.com.br", "hashtags": ["#estoque"]},
}


def result(**overrides) -> CaptionResult:
    data = json.loads(json.dumps(GOOD_ANSWER))
    data.update(overrides)
    return CaptionResult.model_validate(data)


# ---------------------------------------------------------------- fake Gemini client

class FakeGemini:
    """Inline stand-in for genai.Client (same style as test_business_video.py)."""

    def __init__(self, monkeypatch, *, text=None, states=("ACTIVE",), upload_error=None, generate_error=None,
                 delete_error=None, generate_hook=None):
        self.text = json.dumps(GOOD_ANSWER) if text is None else text
        self.states = list(states)
        self.upload_error = upload_error
        self.generate_error = generate_error
        self.delete_error = delete_error
        self.generate_hook = generate_hook
        self.uploads, self.deleted, self.generate_calls, self.api_keys = [], [], [], []
        outer = self

        class Files:
            async def upload(self, **kwargs):
                if outer.upload_error:
                    raise outer.upload_error
                outer.uploads.append(kwargs)
                return outer.file(outer.states[0])

            async def get(self, *, name):
                outer.states.pop(0) if len(outer.states) > 1 else None
                return outer.file(outer.states[0])

            async def delete(self, *, name):
                outer.deleted.append(name)
                if outer.delete_error:
                    raise outer.delete_error

        class Models:
            async def generate_content(self, **kwargs):
                outer.generate_calls.append(kwargs)
                if outer.generate_hook:
                    await outer.generate_hook()
                if outer.generate_error:
                    raise outer.generate_error
                return SimpleNamespace(
                    text=outer.text,
                    usage_metadata=SimpleNamespace(prompt_token_count=11, candidates_token_count=7, total_token_count=18),
                )

        class Client:
            def __init__(self, **kwargs):
                outer.api_keys.append(kwargs.get("api_key"))
                self.aio = self
                self.files = Files()
                self.models = Models()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

        monkeypatch.setattr(video_captions.genai, "Client", Client)

    @staticmethod
    def file(state):
        return SimpleNamespace(name="files/test", state=SimpleNamespace(name=state))


async def run(tmp_path, **overrides):
    manifest = overrides.pop("manifest", tmp_path / "remote-captions.json")
    arguments = dict(api_key="fake-key", model="gemini-test", prompt=PROMPT, temperature=0.4,
                     manifest=manifest, credential_ref="credential-reference")
    arguments.update(overrides)
    return await generate_captions(tmp_path / "video.mp4", **arguments), manifest


@pytest.fixture(autouse=True)
def fast_provider(monkeypatch):
    monkeypatch.setattr(video_captions, "POLL_SECONDS", 0)


# ---------------------------------------------------------------- generate_captions

async def test_happy_path_returns_normalized_captions_usage_and_cleans_up(tmp_path, monkeypatch):
    seen_manifest = []

    async def during_generation():
        seen_manifest.append(json.loads((tmp_path / "remote-captions.json").read_text(encoding="utf-8")))

    fake = FakeGemini(monkeypatch, generate_hook=during_generation)
    (captions, usage), manifest = await run(tmp_path)

    assert isinstance(captions, NormalizedCaptions)
    assert captions.title == "Como automatizar o estoque da sua loja"
    assert set(captions.channels) == {"instagram_reels", "tiktok", "youtube_shorts"}
    assert captions.channels["tiktok"] == CaptionText("Estoque sem planilha? Olha isso.", ["#estoque", "#tecnologia"])
    assert captions.channels["youtube_shorts"].description == "Como automatizar o estoque. byteswork.com.br"
    assert usage == {"stage": "video_captions", "model": "gemini-test", "input_tokens": 11,
                     "output_tokens": 7, "total_tokens": 18, "cost_usd": None}
    # Remote reference recorded while the file existed, then removed together with the file.
    assert seen_manifest == [{"name": "files/test", "credential_ref": "credential-reference"}]
    assert fake.deleted == ["files/test"]
    assert not manifest.exists()
    # The key reaches the SDK, never the manifest.
    assert fake.api_keys == ["fake-key"]
    assert "fake-key" not in json.dumps(seen_manifest)

    call = fake.generate_calls[0]
    assert call["model"] == "gemini-test"
    assert call["contents"][1] == PROMPT
    assert call["contents"][0].name == "files/test"
    assert call["config"].response_mime_type == "application/json"
    assert call["config"].response_schema is CaptionResult
    assert call["config"].temperature == pytest.approx(0.4)
    assert fake.uploads[0]["config"].mime_type == "video/mp4"


@pytest.mark.parametrize("given, expected", [(None, None), (-1, 0.0), (7, 1.0), (0.0, 0.0), (math.nan, None)])
async def test_temperature_is_optional_and_clamped(tmp_path, monkeypatch, given, expected):
    fake = FakeGemini(monkeypatch)
    await run(tmp_path, temperature=given)
    assert fake.generate_calls[0]["config"].temperature == expected


async def test_waits_while_the_provider_is_processing_the_file(tmp_path, monkeypatch):
    fake = FakeGemini(monkeypatch, states=("PROCESSING", "PROCESSING", "ACTIVE"))
    (captions, _), _ = await run(tmp_path)
    assert captions.title
    assert fake.states == ["ACTIVE"]
    assert fake.deleted == ["files/test"]


async def test_file_that_never_becomes_active_is_rejected_and_removed(tmp_path, monkeypatch):
    fake = FakeGemini(monkeypatch, states=("PROCESSING", "FAILED"))
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == "provider_rejected"
    assert fake.generate_calls == []
    assert fake.deleted == ["files/test"]


async def test_processing_timeout_is_a_transient_provider_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(video_captions, "PROCESSING_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(video_captions, "POLL_SECONDS", 0.01)
    fake = FakeGemini(monkeypatch, states=("PROCESSING",))
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == "provider_unavailable"
    assert fake.deleted == ["files/test"]


async def test_remote_file_is_deleted_even_when_generation_fails(tmp_path, monkeypatch):
    fake = FakeGemini(monkeypatch, generate_error=RuntimeError("provider failed"))
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == "operation_failed"
    assert fake.deleted == ["files/test"]
    assert not (tmp_path / "remote-captions.json").exists()


async def test_manifest_is_kept_when_the_remote_delete_fails(tmp_path, monkeypatch):
    fake = FakeGemini(monkeypatch, delete_error=RuntimeError("network down"))
    (captions, _), manifest = await run(tmp_path)
    assert captions.title  # a failed delete never loses a good answer
    assert fake.deleted == ["files/test"]
    assert json.loads(manifest.read_text(encoding="utf-8")) == {"name": "files/test", "credential_ref": "credential-reference"}


async def test_manifest_is_kept_when_both_generation_and_delete_fail(tmp_path, monkeypatch):
    FakeGemini(monkeypatch, generate_error=RuntimeError("boom"), delete_error=RuntimeError("network down"))
    with pytest.raises(ProviderFailure):
        await run(tmp_path)
    assert (tmp_path / "remote-captions.json").is_file()


async def test_manifest_is_cleared_when_the_remote_file_is_already_gone(tmp_path, monkeypatch):
    gone = genai_errors.ClientError(404, {"error": {"message": "not found", "status": "NOT_FOUND"}})
    FakeGemini(monkeypatch, delete_error=gone)
    _, manifest = await run(tmp_path)
    assert not manifest.exists()


async def test_no_manifest_is_written_without_a_credential_reference(tmp_path, monkeypatch):
    fake = FakeGemini(monkeypatch, delete_error=RuntimeError("network down"))
    _, manifest = await run(tmp_path, credential_ref=None)
    assert not manifest.exists()
    assert fake.deleted == ["files/test"]


async def test_manifest_directory_is_created_when_missing(tmp_path, monkeypatch):
    FakeGemini(monkeypatch, delete_error=RuntimeError("network down"))
    target = tmp_path / "_cleanup" / "remote-captions.json"
    await run(tmp_path, manifest=target)
    assert target.is_file()


async def test_remote_file_is_deleted_when_the_task_is_cancelled(tmp_path, monkeypatch):
    started = asyncio.Event()

    async def hang():
        started.set()
        await asyncio.sleep(3600)

    fake = FakeGemini(monkeypatch, generate_hook=hang)
    task = asyncio.create_task(run(tmp_path))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert fake.deleted == ["files/test"]
    assert not (tmp_path / "remote-captions.json").exists()


@pytest.mark.parametrize("text", [
    "this is not json",
    "",
    None,
    "[]",
    json.dumps({"title": "x"}),
    json.dumps({**GOOD_ANSWER, "tiktok": {"caption": "ok"}}),
    json.dumps({**GOOD_ANSWER, "instagram_reels": {"caption": "ok", "hashtags": "#nope"}}),
])
async def test_invalid_or_incomplete_json_is_a_provider_rejection(tmp_path, monkeypatch, text):
    fake = FakeGemini(monkeypatch)
    fake.text = text
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == "provider_rejected"
    assert fake.deleted == ["files/test"]


async def test_invalid_answer_that_mentions_a_quota_is_not_misclassified_nor_leaked(tmp_path, monkeypatch):
    # The provider's own text must never steer the error code or reach the exception.
    FakeGemini(monkeypatch, text="429 rate limit RESOURCE_EXHAUSTED SECRET-PROVIDER-TEXT {")
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == "provider_rejected"
    assert "SECRET" not in str(raised.value) and "SECRET" not in repr(raised.value)
    assert raised.value.__cause__ is None


@pytest.mark.parametrize("error, code", [
    (genai_errors.ClientError(429, {"error": {"message": "quota SECRET-PROVIDER-TEXT", "status": "RESOURCE_EXHAUSTED"}}), "provider_rate_limited"),
    (genai_errors.ServerError(503, {"error": {"message": "overloaded", "status": "UNAVAILABLE"}}), "provider_unavailable"),
    (genai_errors.ClientError(400, {"error": {"message": "bad request", "status": "INVALID_ARGUMENT"}}), "provider_rejected"),
    (genai_errors.ClientError(403, {"error": {"message": "denied", "status": "PERMISSION_DENIED"}}), "provider_rejected"),
    (TimeoutError("took too long"), "provider_unavailable"),
    (RuntimeError("unexpected"), "operation_failed"),
])
async def test_sdk_errors_become_stable_provider_codes_without_provider_text(tmp_path, monkeypatch, error, code):
    fake = FakeGemini(monkeypatch, generate_error=error)
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == code
    assert str(raised.value) == code
    assert "SECRET" not in repr(raised.value)
    assert raised.value.__cause__ is None
    assert fake.deleted == ["files/test"]


async def test_upload_failure_maps_to_a_code_and_has_nothing_to_delete(tmp_path, monkeypatch):
    error = genai_errors.ClientError(429, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    fake = FakeGemini(monkeypatch, upload_error=error)
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == "provider_rate_limited"
    assert fake.deleted == []
    assert not (tmp_path / "remote-captions.json").exists()


async def test_provider_failures_pass_through_unchanged(tmp_path, monkeypatch):
    FakeGemini(monkeypatch, generate_error=ProviderFailure("provider_missing_credentials"))
    with pytest.raises(ProviderFailure) as raised:
        await run(tmp_path)
    assert raised.value.code == "provider_missing_credentials"


def test_caption_models_expose_the_documented_contract():
    assert list(CaptionResult.model_fields) == ["title", "instagram_reels", "tiktok", "youtube_shorts"]
    assert list(PlatformCaption.model_fields) == ["caption", "hashtags"]
    assert list(ShortsDescription.model_fields) == ["description", "hashtags"]
    assert "description" not in CaptionResult.model_json_schema()  # a docstring would be sent to the provider


# ---------------------------------------------------------------- normalize_result

def test_normalize_keeps_clean_input_and_orders_channels():
    normalized = normalize_result(result())
    assert list(normalized.channels) == ["instagram_reels", "tiktok", "youtube_shorts"]
    assert normalized.channels["instagram_reels"].hashtags == ["#estoque", "#automacao"]


@pytest.mark.parametrize("raw, expected", [
    (["estoque"], ["#estoque"]),
    (["#estoque"], ["#estoque"]),
    (["##estoque"], ["#estoque"]),
    (["  #estoque  "], ["#estoque"]),
    (["# estoque"], ["#estoque"]),
    (["#meu tag"], ["#meutag"]),
    (["#meu\ttag\nnovo"], ["#meutagnovo"]),
    (["#a#b"], ["#ab"]),
    (["#Estoque", "#ESTOQUE", "#estoque"], ["#Estoque"]),
    (["#IA", "ia", "# i a"], ["#IA"]),
    (["", "   ", "#", "###", "# #"], []),
    (["#ok", "", "#", "#fim"], ["#ok", "#fim"]),
    (["#" + "a" * 99], ["#" + "a" * 99]),
    (["#" + "a" * 100], []),
    (["#" + "a" * 100, "#curta"], ["#curta"]),
    (["#acao", "#AÇÃO", "#Ação"], ["#acao", "#AÇÃO"]),  # accents are significant, case is not
])
def test_normalize_hashtag_cleaning(raw, expected):
    normalized = normalize_result(result(youtube_shorts={"description": "texto", "hashtags": raw}))
    assert normalized.channels["youtube_shorts"].hashtags == expected


def test_normalize_hashtag_cleaning_is_case_insensitive_for_unicode_too():
    normalized = normalize_result(result(youtube_shorts={"description": "t", "hashtags": ["#Straße", "#STRASSE"]}))
    assert normalized.channels["youtube_shorts"].hashtags == ["#Straße"]


@pytest.mark.parametrize("platform, field, cap", [
    ("instagram_reels", "caption", 4),
    ("tiktok", "caption", 4),
    ("youtube_shorts", "description", 3),
])
def test_normalize_caps_the_number_of_hashtags_per_platform(platform, field, cap):
    tags = [f"#tag{index}" for index in range(10)]
    normalized = normalize_result(result(**{platform: {field: "texto", "hashtags": tags}}))
    assert normalized.channels[platform].hashtags == tags[:cap]


def test_normalize_caps_after_removing_duplicates_and_empty_tags():
    tags = ["#a", "#A", "", "#b", "#a", "#c", "#d", "#e"]
    normalized = normalize_result(result(youtube_shorts={"description": "t", "hashtags": tags}))
    assert normalized.channels["youtube_shorts"].hashtags == ["#a", "#b", "#c"]
    normalized = normalize_result(result(tiktok={"caption": "t", "hashtags": tags}))
    assert normalized.channels["tiktok"].hashtags == ["#a", "#b", "#c", "#d"]


@pytest.mark.parametrize("raw, expected", [
    ("  Um   titulo\n com\tquebras  ", "Um titulo com quebras"),
    ("Titulo curto", "Titulo curto"),
    ("", None),
    ("   \n\t ", None),
    ("a" * 100, "a" * 100),
    ("a" * 150, "a" * 100),
    ("palavra " * 20, ("palavra " * 12).strip()),
])
def test_normalize_title(raw, expected):
    assert normalize_result(result(title=raw)).title == expected


def test_normalize_title_is_cut_on_a_word_boundary_without_ellipsis():
    words = ["palavra"] * 30
    title = " ".join(words)
    cut = normalize_result(result(title=title)).title
    assert len(cut) <= 100
    assert cut == " ".join(["palavra"] * 12)  # 12 words = 95 chars, the 13th would need 103
    assert not cut.endswith(("...", "…"))
    assert title.startswith(cut)


def test_normalize_title_keeps_a_word_that_ends_exactly_on_the_limit():
    title = "x" * 92 + " " + "abcdefg" + " " + "tail"  # 92 + 1 + 7 = 100, then a space
    assert normalize_result(result(title=title)).title == "x" * 92 + " abcdefg"


def test_normalize_title_drops_a_dangling_separator_left_by_the_cut():
    title = "a" * 90 + ", " + "b" * 30
    assert normalize_result(result(title=title)).title == "a" * 90


def test_normalize_title_of_exactly_the_limit_is_untouched():
    title = " ".join(["abcd"] * 19 + ["abcde"])
    assert len(title) == 100
    assert normalize_result(result(title=title)).title == title


def test_normalize_omits_channels_without_text():
    normalized = normalize_result(result(
        instagram_reels={"caption": "   \n ", "hashtags": ["#sozinha"]},
        tiktok={"caption": "", "hashtags": []},
    ))
    assert list(normalized.channels) == ["youtube_shorts"]


def test_normalize_with_nothing_usable_returns_an_empty_result():
    normalized = normalize_result(result(
        title="  ",
        instagram_reels={"caption": "", "hashtags": ["#a"]},
        tiktok={"caption": " ", "hashtags": ["#a"]},
        youtube_shorts={"description": "\n", "hashtags": ["#a"]},
    ))
    assert normalized == NormalizedCaptions(None, {})


def test_normalize_strips_text_but_keeps_its_content_and_inner_line_breaks():
    normalized = normalize_result(result(tiktok={"caption": "\r\n  Linha 1 #inline\r\nLinha 2  \n", "hashtags": ["#fora"]}))
    assert normalized.channels["tiktok"].description == "Linha 1 #inline\nLinha 2"
    assert normalized.channels["tiktok"].hashtags == ["#fora"]


def test_normalize_does_not_mutate_its_input():
    original = result(tiktok={"caption": " x ", "hashtags": ["#A", "#a"]})
    snapshot = original.model_dump()
    normalize_result(original)
    assert original.model_dump() == snapshot


# ---------------------------------------------------------------- probe_for_analysis

def _has_ffmpeg() -> bool:
    try:
        video.executable("ffmpeg")
        video.executable("ffprobe")
        return True
    except ValueError:
        return False


needs_ffmpeg = pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg/ffprobe not installed")


def make_clip(path: Path, *, audio: bool = False, seconds: int = 1) -> Path:
    command = [video.executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
               f"color=c=blue:s=160x90:d={seconds}"]
    if audio:
        command += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac", "-shortest"]
    command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(command, check=True, capture_output=True)
    return path


def fake_mp4(path: Path, size: int = 64) -> Path:
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * max(0, size - 12))
    return path


def stub_ffprobe(monkeypatch, *, streams=None, duration="12.5", format_name="mov,mp4,m4a,3gp,3g2,mj2", **extra):
    streams = [{"codec_type": "video", "width": 1080, "height": 1920}] if streams is None else streams
    format_info = {"format_name": format_name, **extra}
    if duration is not None:
        format_info["duration"] = duration
    monkeypatch.setattr(video, "_ffprobe_json", lambda path: {"streams": streams, "format": format_info})


def rejection(path) -> str:
    with pytest.raises(video.VideoRejected) as raised:
        video.probe_for_analysis(path)
    return raised.value.code


def test_video_rejected_is_a_value_error_with_a_stable_code():
    error = video.VideoRejected("video_too_long")
    assert isinstance(error, ValueError) and error.code == "video_too_long" and str(error) == "video_too_long"
    for code in ("video_too_long", "video_too_large", "video_invalid"):
        assert video.VideoRejected(code).code == code
    with pytest.raises(ValueError):
        video.VideoRejected("anything else")


@needs_ffmpeg
def test_probe_reads_a_real_clip_without_decoding_or_writing(tmp_path):
    clip = make_clip(tmp_path / "clip.mp4")
    before = sorted(entry.name for entry in tmp_path.iterdir())
    info = video.probe_for_analysis(clip)
    assert info["width"] == 160 and info["height"] == 90
    assert info["duration"] == pytest.approx(1, abs=0.2)
    assert info["has_audio"] is False
    assert set(info) == {"duration", "width", "height", "has_audio"}
    assert sorted(entry.name for entry in tmp_path.iterdir()) == before  # no preview, no frames


@needs_ffmpeg
def test_probe_reports_audio_for_a_real_mov(tmp_path):
    source = make_clip(tmp_path / "with-audio.mov", audio=True)
    assert video.probe_for_analysis(source)["has_audio"] is True


@needs_ffmpeg
def test_probe_applies_the_real_limits(tmp_path, monkeypatch):
    clip = make_clip(tmp_path / "clip.mp4")
    monkeypatch.setattr(video, "MAX_DURATION", 0.5)
    assert rejection(clip) == "video_too_long"
    monkeypatch.setattr(video, "MAX_DURATION", 180)
    monkeypatch.setattr(video, "MAX_VIDEO_BYTES", 5)
    assert rejection(clip) == "video_too_large"


@needs_ffmpeg
def test_probe_rejects_corrupt_and_disguised_files(tmp_path):
    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"not a video at all")
    assert rejection(corrupt) == "video_invalid"
    audio_only = tmp_path / "tone.m4a"
    subprocess.run([video.executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=1", "-c:a", "aac", str(audio_only)], check=True, capture_output=True)
    assert rejection(audio_only) == "video_invalid"
    assert rejection(tmp_path / "missing.mp4") == "video_invalid"


def test_probe_accepts_the_edge_values(tmp_path, monkeypatch):
    path = fake_mp4(tmp_path / "edge.mp4")
    stub_ffprobe(monkeypatch, duration=str(video.MAX_DURATION),
                 streams=[{"codec_type": "video", "width": 7680, "height": 4320}, {"codec_type": "audio"}])
    assert video.probe_for_analysis(path) == {"duration": 180.0, "width": 7680, "height": 4320, "has_audio": True}
    monkeypatch.setattr(video, "MAX_VIDEO_BYTES", path.stat().st_size)
    assert video.probe_for_analysis(path)["duration"] == 180.0


def test_probe_rejects_a_video_longer_than_the_limit_and_names_the_reason(tmp_path, monkeypatch):
    path = fake_mp4(tmp_path / "long.mp4")
    stub_ffprobe(monkeypatch, duration="180.5")
    assert rejection(path) == "video_too_long"
    stub_ffprobe(monkeypatch, duration="3600")
    assert rejection(path) == "video_too_long"


def test_probe_rejects_an_oversized_file_before_running_ffprobe(tmp_path, monkeypatch):
    path = fake_mp4(tmp_path / "big.mp4", size=64)
    monkeypatch.setattr(video, "MAX_VIDEO_BYTES", 63)

    def explode(_path):
        raise AssertionError("ffprobe must not run for an oversized file")

    monkeypatch.setattr(video, "_ffprobe_json", explode)
    assert rejection(path) == "video_too_large"


@pytest.mark.parametrize("label, kwargs", [
    ("no streams", {"streams": []}),
    ("audio only", {"streams": [{"codec_type": "audio"}]}),
    ("cover art only", {"streams": [{"codec_type": "video", "width": 100, "height": 100, "disposition": {"attached_pic": 1}}]}),
    ("not mp4/mov", {"format_name": "matroska,webm"}),
    ("missing format name", {"format_name": ""}),
    ("zero duration", {"duration": "0"}),
    ("negative duration", {"duration": "-3"}),
    ("missing duration", {"duration": None}),
    ("unknown duration", {"duration": "N/A"}),
    ("nan duration", {"duration": "nan"}),
    ("infinite duration", {"duration": "inf"}),
    ("zero width", {"streams": [{"codec_type": "video", "width": 0, "height": 100}]}),
    ("missing size", {"streams": [{"codec_type": "video"}]}),
    ("above 8K", {"streams": [{"codec_type": "video", "width": 8000, "height": 4500}]}),
    ("garbage size", {"streams": [{"codec_type": "video", "width": "wide", "height": 100}]}),
])
def test_probe_rejects_invalid_metadata(tmp_path, monkeypatch, label, kwargs):
    path = fake_mp4(tmp_path / "bad.mp4")
    stub_ffprobe(monkeypatch, **kwargs)
    assert rejection(path) == "video_invalid", label


def test_probe_checks_the_file_signature_not_just_the_extension(tmp_path, monkeypatch):
    stub_ffprobe(monkeypatch)
    path = tmp_path / "fake.mp4"
    path.write_bytes(b"RIFF\x00\x00\x00\x00AVI LIST" + b"\x00" * 32)
    assert rejection(path) == "video_invalid"
    path.write_bytes(b"\x00\x00")  # shorter than the signature
    assert rejection(path) == "video_invalid"
    for tag in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"):
        path.write_bytes(b"\x00\x00\x00\x18" + tag + b"\x00" * 32)
        assert video.probe_for_analysis(path)["width"] == 1080


def test_probe_ignores_cover_art_when_a_real_video_stream_exists(tmp_path, monkeypatch):
    path = fake_mp4(tmp_path / "cover.mp4")
    stub_ffprobe(monkeypatch, streams=[
        {"codec_type": "video", "width": 600, "height": 600, "disposition": {"attached_pic": 1}},
        {"codec_type": "video", "width": 720, "height": 1280, "disposition": {"attached_pic": 0}},
    ])
    info = video.probe_for_analysis(path)
    assert (info["width"], info["height"]) == (720, 1280)


@pytest.mark.parametrize("metadata", [{}, {"streams": "nope", "format": "nope"}, {"streams": [None, 3], "format": []}])
def test_probe_tolerates_malformed_ffprobe_documents(tmp_path, monkeypatch, metadata):
    path = fake_mp4(tmp_path / "odd.mp4")
    monkeypatch.setattr(video, "_ffprobe_json", lambda _path: metadata)
    assert rejection(path) == "video_invalid"


def test_ffprobe_failures_are_invalid_videos_not_crashes(tmp_path, monkeypatch):
    path = fake_mp4(tmp_path / "x.mp4")
    monkeypatch.setattr(video, "executable", lambda name: name)

    def completed(returncode=0, stdout=b"{}"):
        return lambda *args, **kwargs: subprocess.CompletedProcess(args, returncode, stdout, b"")

    monkeypatch.setattr(video.subprocess, "run", completed(returncode=1))
    assert rejection(path) == "video_invalid"
    # A failing ffprobe is rejected even if it printed a document that would otherwise pass.
    passable = json.dumps({"streams": [{"codec_type": "video", "width": 720, "height": 1280}],
                           "format": {"format_name": "mov,mp4", "duration": "10"}}).encode()
    monkeypatch.setattr(video.subprocess, "run", completed(returncode=0, stdout=passable))
    assert video.probe_for_analysis(path)["width"] == 720
    monkeypatch.setattr(video.subprocess, "run", completed(returncode=1, stdout=passable))
    assert rejection(path) == "video_invalid"
    monkeypatch.setattr(video.subprocess, "run", completed(stdout=b"<<not json>>"))
    assert rejection(path) == "video_invalid"
    monkeypatch.setattr(video.subprocess, "run", completed(stdout=b"[1, 2]"))
    assert rejection(path) == "video_invalid"

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args, 30)

    monkeypatch.setattr(video.subprocess, "run", slow)
    assert rejection(path) == "video_invalid"


def test_missing_ffprobe_is_not_reported_as_a_bad_video(tmp_path, monkeypatch):
    path = fake_mp4(tmp_path / "x.mp4")

    def missing(name):
        raise ValueError("FFmpeg/ffprobe indisponivel")

    monkeypatch.setattr(video, "executable", missing)
    with pytest.raises(ValueError) as raised:
        video.probe_for_analysis(path)
    assert not isinstance(raised.value, video.VideoRejected)
