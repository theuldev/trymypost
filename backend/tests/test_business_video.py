import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from trymypost_ai.infrastructure import video


@pytest.fixture
async def real_video(tmp_path):
    source = tmp_path / "source.mp4"
    await video.run_tool("ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=c=blue:s=160x90:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source))
    return source


async def test_real_video_without_audio_is_normalized_and_frames_decode(real_video, tmp_path):
    from PIL import Image
    result = await video.inspect_and_prepare(real_video, tmp_path)
    assert result["duration"] == 1
    assert result["has_audio"] is False
    assert (tmp_path / "preview.mp4").is_file()
    for index in range(3):
        with Image.open(tmp_path / f"frame-{index}.png") as image:
            image.verify()


def test_video_tools_run_with_the_desktop_selector_event_loop():
    loop = asyncio.SelectorEventLoop()
    try:
        output = loop.run_until_complete(video.run_tool("ffmpeg", "-version"))
        assert output.startswith(b"ffmpeg version")
    finally:
        loop.close()


async def test_corrupt_disguised_and_oversized_videos_are_rejected(tmp_path, real_video, monkeypatch):
    corrupt = tmp_path / "invalid.mp4"
    corrupt.write_bytes(b"not a video")
    with pytest.raises(ValueError, match="inválido|corrompido"):
        await video.inspect_and_prepare(corrupt, tmp_path)
    monkeypatch.setattr(video, "MAX_VIDEO_BYTES", 5)
    with pytest.raises(ValueError, match="250 MB"):
        await video.inspect_and_prepare(real_video, tmp_path)


async def test_duration_exceeded_before_decode_and_provider_upload(real_video, tmp_path, monkeypatch):
    monkeypatch.setattr(video, "MAX_DURATION", 0.5)
    with pytest.raises(ValueError, match="3 minutos"):
        await video.inspect_and_prepare(real_video, tmp_path)
    assert not (tmp_path / "preview.mp4").exists()


async def test_gemini_upload_is_deleted_even_when_generation_fails(tmp_path, monkeypatch):
    from trymypost_ai.integrations import video_analysis
    deleted = []
    class Files:
        async def upload(self, **kwargs):
            return SimpleNamespace(name="files/test", state=SimpleNamespace(name="ACTIVE"))
        async def delete(self, *, name):
            deleted.append(name)
    class Models:
        async def generate_content(self, **kwargs):
            raise RuntimeError("provider failed")
    class Client:
        aio = None
        def __init__(self, **kwargs):
            self.aio = self
            self.files = Files()
            self.models = Models()
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
    monkeypatch.setattr(video_analysis.genai, "Client", Client)
    manifest = tmp_path / "remote-upload.json"
    with pytest.raises(RuntimeError):
        await video_analysis.analyze_video(tmp_path / "preview.mp4", "fake", "test", manifest, "reference")
    assert deleted == ["files/test"]
    assert not manifest.exists()


async def test_copy_prompt_excludes_personal_profile_and_guidelines(monkeypatch):
    from trymypost_ai.application.business import service
    from trymypost_ai.application.services.llm_service import LLMService
    captured = []
    async def settings(db):
        return SimpleNamespace(model_name="test-model", guidelines="PRIVATE_PERSONAL_SENTINEL", user_profile="PRIVATE_RESUME_SENTINEL")
    class LLM:
        async def ainvoke(self, messages):
            captured.extend(messages)
            return SimpleNamespace(content='{"title":"Estoque","description":"Conheça nossa gestão #estoque"}', usage_metadata={"total_tokens": 20})
    monkeypatch.setattr(LLMService, "get_settings", settings)
    monkeypatch.setattr(LLMService, "create_llm", lambda config: LLM())
    copy, usage = await service.generate_platform_copy({"name": "Empresa", "default_cta": "Conheça"}, {"summary": "Tela de estoque"}, {}, "linkedin")
    prompt = "\n".join(message.content for message in captured)
    assert "PRIVATE_PERSONAL_SENTINEL" not in prompt
    assert "PRIVATE_RESUME_SENTINEL" not in prompt
    assert "Empresa" in prompt and "Tela de estoque" in prompt
    assert copy["title"] == "Estoque" and usage["total_tokens"] == 20


async def test_remote_cleanup_does_not_delete_files_being_analyzed(tmp_path, monkeypatch):
    from trymypost_ai.application.business import service
    from google import genai
    from trymypost_ai.infrastructure.credentials import CredentialReference
    monkeypatch.setattr(service, "business_root", lambda: tmp_path)
    active, finished = tmp_path / "active", tmp_path / "finished"
    active.mkdir(); finished.mkdir()
    reference = str(CredentialReference.new())
    for directory in (active, finished):
        (directory / "remote-test.json").write_text(json.dumps({"name": f"files/{directory.name}", "credential_ref": reference}))
    removed = []
    class Client:
        def __init__(self, **kwargs): self.aio = self; self.files = self
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def delete(self, *, name): removed.append(name)
    monkeypatch.setattr(genai, "Client", Client)
    monkeypatch.setattr(service, "get_credential_store", lambda: SimpleNamespace(get=lambda ref: "fake-key"))
    service.running_kits.add("active")
    try:
        await service.cleanup_remote_files()
    finally:
        service.running_kits.discard("active")
    assert removed == ["files/finished"]
    assert (active / "remote-test.json").exists()
    assert not (finished / "remote-test.json").exists()


async def test_mov_with_audio_is_accepted_and_normalized(tmp_path):
    source = tmp_path / "with-audio.mov"
    await video.run_tool("ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=c=green:s=160x90:d=1", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(source))
    result = await video.inspect_and_prepare(source, tmp_path)
    assert result["has_audio"] is True
    assert (tmp_path / "preview.mp4").is_file()
