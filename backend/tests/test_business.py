import asyncio
import io
import json
import zipfile

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

API = "/api/v1"
PROFILE = {
    "name": "Empresa Teste", "presentation": "Soluções para pequenos negócios",
    "products_services": "Gestão de estoque", "audience": "Lojistas",
    "tone": "Claro e próximo", "differentiators": "Atendimento local",
    "default_cta": "Conheça o produto", "website": "https://example.com",
    "primary_color": "#2463eb", "secondary_color": "#101827",
}
ANALYSIS = {
    "summary": "Demonstração do controle de estoque", "speech": "",
    "key_messages": ["Consultar estoque"], "visual_demonstrations": ["Tela com produtos"],
    "on_screen_text": ["Estoque"], "thumbnail_moments": [0.2, 0.5, 0.8],
    "needs_more_context": False, "missing_information": "",
}


def test_upload_requires_company_before_preparing_video(api_client):
    response = api_client.post(f"{API}/video-kits", files={"file": ("demo.mp4", b"video")}, data={"platforms": '["instagram"]'})
    assert response.status_code == 409


def test_company_profile_is_independent_and_validated(api_client):
    assert api_client.get(f"{API}/company-profile").json() is None
    assert api_client.put(f"{API}/company-profile", json={**PROFILE, "name": " "}).status_code == 422
    assert api_client.put(f"{API}/company-profile", json=PROFILE).status_code == 200
    assert api_client.get(f"{API}/company-profile").json()["name"] == "Empresa Teste"
    personal = api_client.get(f"{API}/candidate-profile").json()
    assert personal["personal"]["full_name"] is None
    assert api_client.get(f"{API}/video-kits").json() == []


@pytest.fixture
def business_files(api_client, tmp_path, monkeypatch):
    from trymypost_ai.application.business import service
    from trymypost_ai.infrastructure import video
    monkeypatch.setattr(service, "business_root", lambda: tmp_path / "business")

    async def prepare(path, directory):
        from PIL import Image
        for index in range(3):
            Image.new("RGB", (320, 180), "blue").save(directory / f"frame-{index}.png")
        return {"duration": 1.0, "width": 320, "height": 180, "has_audio": False}

    monkeypatch.setattr(video, "inspect_and_prepare", prepare)
    api_client.put(f"{API}/company-profile", json=PROFILE)
    return service


def upload(client):
    response = client.post(f"{API}/video-kits", files={"file": ("demo.mp4", b"video", "video/mp4")},
                           data={"platforms": json.dumps(["instagram", "linkedin"]), "objective": "Apresentar"})
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_requires_company_and_rejects_bad_inputs(api_client, business_files):
    for name, platforms in [("file.exe", '["instagram"]'), ("file.mp4", '["unknown"]'), ("file.mp4", '[]')]:
        response = api_client.post(f"{API}/video-kits", files={"file": (name, b"x")}, data={"platforms": platforms})
        assert response.status_code == 422
    kit = upload(api_client)
    api_client.put(f"{API}/company-profile", json={**PROFILE, "name": "Nova empresa"})
    saved = api_client.get(f"{API}/video-kits/{kit['id']}").json()
    assert saved["company_snapshot"]["name"] == "Empresa Teste"
    assert saved["video"]["has_audio"] is False
    assert api_client.get(f"{API}/history").json()["total"] == 0
    assert api_client.post(f"{API}/video-kits/{kit['id']}/copy", json={}).status_code == 409


def test_analysis_review_and_platform_edits_survive_other_changes(api_client, business_files):
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    assert api_client.put(f"{base}/analysis", json=ANALYSIS).status_code == 200
    assert api_client.put(f"{base}/copy/tiktok", json={"title": "x", "description": "y"}).status_code == 422
    assert api_client.put(f"{base}/copy/instagram", json={"title": "Meu título", "description": "Editado"}).status_code == 200
    assert api_client.put(f"{base}/copy/linkedin", json={"title": "LinkedIn", "description": "Profissional"}).status_code == 200
    saved = api_client.get(base).json()
    assert saved["copies"]["instagram"]["description"] == "Editado"
    assert saved["analysis_reviewed"] is True
    task = api_client.post(f"{base}/copy", json={"platform": "linkedin"}).json()
    assert api_client.post(f"{base}/copy", json={}).status_code == 409
    assert api_client.post(f"{base}/cancel").status_code == 200
    assert api_client.get(base).json()["task"]["status"] == "cancelled"
    assert task["task_id"]
    assert api_client.get(base).json()["copies"]["instagram"]["description"] == "Editado"


def test_insufficient_analysis_needs_complement(api_client, business_files):
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    analysis = {**ANALYSIS, "summary": "", "key_messages": [], "visual_demonstrations": [], "on_screen_text": [],
                "needs_more_context": True, "missing_information": "Qual produto?"}
    assert api_client.put(f"{base}/analysis", json=analysis).status_code == 200
    assert api_client.post(f"{base}/copy", json={}).status_code == 422


def test_thumbnail_export_and_delete_keep_files_private(api_client, business_files):
    from PIL import Image
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    config = {"mode": "frame", "frame_index": 1, "title": "Gestão fácil • ação", "text_y": 0.7,
              "logo_x": 0.1, "logo_y": 0.1, "crop_x": 0.5, "crop_y": 0.5, "zoom": 1.0, "primary_color": "#ffcc00"}
    assert api_client.put(f"{base}/thumbnail", json=config).status_code == 200
    assert api_client.put(f"{base}/copy/instagram", json={"title": "Ação", "description": "Descrição #gestão"}).status_code == 200
    png = api_client.get(f"{base}/files/thumbnail.png")
    assert png.status_code == 200
    assert Image.open(io.BytesIO(png.content)).size == (1080, 1920)
    assert Image.open(io.BytesIO(png.content)).getpixel((130, 1320)) == (255, 204, 0)
    archive = api_client.get(f"{base}/export")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as bundle:
        assert "thumb.png" in bundle.namelist()
        assert "Descrição #gestão" in bundle.read("instagram.txt").decode("utf-8")
    assert api_client.get(f"{base}/files/../../company-profile").status_code != 200
    assert api_client.delete(base).status_code == 200
    assert not (business_files.business_root() / kit["id"]).exists()
    assert api_client.get(base).status_code == 404


async def run_task(test_db_path, monkeypatch, handler):
    from trymypost_ai.application.business import service
    from trymypost_ai.application.tasks.local_task_runner import LocalTaskRunner
    engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(service, "session_factory", factory)
    runner = LocalTaskRunner(factory, {"video_analysis": handler, "video_copy": handler, "video_thumbnail": handler})
    assert await runner.run_once()
    await engine.dispose()


def test_failed_thumbnail_preserves_copy_and_can_retry(api_client, business_files, test_db_path, monkeypatch):
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    api_client.put(f"{base}/analysis", json=ANALYSIS)
    api_client.put(f"{base}/copy/instagram", json={"title": "Título", "description": "Preservado"})

    async def fail(*args):
        raise RuntimeError("provider unavailable with secret detail")

    monkeypatch.setattr(business_files, "generate_background", fail)
    assert api_client.post(f"{base}/thumbnail", json={"mode": "ai"}).status_code == 200
    asyncio.run(run_task(test_db_path, monkeypatch, business_files.run_video_task))
    saved = api_client.get(base).json()
    assert saved["task"]["status"] == "failed"
    assert "secret detail" not in str(saved)
    assert saved["copies"]["instagram"]["description"] == "Preservado"
    assert api_client.post(f"{base}/thumbnail", json={"mode": "ai"}).status_code == 200


def test_regeneration_only_changes_requested_platform(api_client, business_files, test_db_path, monkeypatch):
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    api_client.put(f"{base}/analysis", json=ANALYSIS)
    api_client.put(f"{base}/copy/instagram", json={"title": "Manual", "description": "Não sobrescrever"})

    async def generate(profile, analysis, briefing, platform):
        assert profile["name"] == "Empresa Teste"
        assert platform == "linkedin"
        return {"title": "Novo", "description": "Profissional"}, {"model": "test", "total_tokens": 42}

    monkeypatch.setattr(business_files, "generate_platform_copy", generate)
    api_client.post(f"{base}/copy", json={"platform": "linkedin"})
    asyncio.run(run_task(test_db_path, monkeypatch, business_files.run_video_task))
    saved = api_client.get(base).json()
    assert saved["copies"]["instagram"]["description"] == "Não sobrescrever"
    assert saved["copies"]["linkedin"]["title"] == "Novo"
    assert saved["usage"][0]["total_tokens"] == 42
    assert saved["task"]["status"] == "completed"


def test_running_generation_is_cancelled_before_it_can_overwrite_edits(api_client, business_files, test_db_path, monkeypatch):
    from sqlalchemy import select
    from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    api_client.put(f"{base}/analysis", json=ANALYSIS)
    api_client.put(f"{base}/copy/instagram", json={"title": "Manual", "description": "Edição preservada"})
    api_client.post(f"{base}/copy", json={"platform": "instagram"})

    async def scenario():
        started = asyncio.Event()
        cancelled = asyncio.Event()
        async def generate(*args):
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                cancelled.set()
            return {"title": "Sobrescrito", "description": "Sobrescrito"}, {}
        monkeypatch.setattr(business_files, "generate_platform_copy", generate)
        runner = asyncio.create_task(run_task(test_db_path, monkeypatch, business_files.run_video_task))
        await asyncio.wait_for(started.wait(), 3)
        async with business_files.session_factory() as db:
            task = await db.scalar(select(GenerationTask))
            task.status = PostStatus.CANCELLED
            await db.commit()
        await asyncio.wait_for(cancelled.wait(), 3)
        await asyncio.wait_for(runner, 3)

    asyncio.run(scenario())
    assert api_client.get(base).json()["copies"]["instagram"]["description"] == "Edição preservada"


def test_cancel_during_thumbnail_composition_preserves_previous_png(api_client, business_files, test_db_path, monkeypatch):
    import threading
    from sqlalchemy import select
    from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
    from PIL import Image
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    api_client.put(f"{base}/analysis", json=ANALYSIS)
    api_client.put(f"{base}/thumbnail", json={"mode": "frame", "title": "Anterior"})
    previous = api_client.get(f"{base}/files/thumbnail.png").content
    api_client.post(f"{base}/thumbnail", json={"mode": "ai", "title": "Cancelada"})
    started, release = threading.Event(), threading.Event()
    real_compose = business_files.compose_thumbnail

    async def background(kit, directory):
        Image.new("RGB", (1080, 1920), "red").save(directory / "background.png")
        return {}
    def compose(*args, **kwargs):
        real_compose(*args, **kwargs)
        started.set()
        release.wait(timeout=5)
    monkeypatch.setattr(business_files, "generate_background", background)
    monkeypatch.setattr(business_files, "compose_thumbnail", compose)

    async def scenario():
        runner = asyncio.create_task(run_task(test_db_path, monkeypatch, business_files.run_video_task))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            async with business_files.session_factory() as db:
                task = await db.scalar(select(GenerationTask))
                task.status = PostStatus.CANCELLED
                await db.commit()
        finally:
            release.set()
        await asyncio.wait_for(runner, 3)
    asyncio.run(scenario())
    assert api_client.get(f"{base}/files/thumbnail.png").content == previous
    assert api_client.get(base).json()["thumbnail"]["title"] == "Anterior"


def test_retry_failed_regeneration_keeps_original_target(api_client, business_files, test_db_path, monkeypatch):
    kit = upload(api_client)
    base = f"{API}/video-kits/{kit['id']}"
    api_client.put(f"{base}/analysis", json=ANALYSIS)
    for platform in ("instagram", "linkedin"):
        api_client.put(f"{base}/copy/{platform}", json={"title": "Manual", "description": "Preservar"})
    async def fail(*args):
        raise RuntimeError("error")
    monkeypatch.setattr(business_files, "generate_platform_copy", fail)
    api_client.post(f"{base}/copy", json={"platform": "linkedin"})
    asyncio.run(run_task(test_db_path, monkeypatch, business_files.run_video_task))
    async def generate(profile, analysis, briefing, platform):
        assert platform == "linkedin"
        return {"title": "Novo", "description": "Regenerado"}, {}
    monkeypatch.setattr(business_files, "generate_platform_copy", generate)
    assert api_client.post(f"{base}/retry").status_code == 200
    asyncio.run(run_task(test_db_path, monkeypatch, business_files.run_video_task))
    saved = api_client.get(base).json()
    assert saved["copies"]["linkedin"]["description"] == "Regenerado"
    assert saved["copies"]["instagram"]["description"] == "Preservar"


def test_recovery_restores_uncommitted_files_and_removes_interrupted_upload(api_client, business_files, monkeypatch, test_db_path):
    import uuid
    kit = upload(api_client)
    directory = business_files.kit_directory(kit["id"])
    staging = directory / f".stage-{uuid.uuid4()}"
    staging.mkdir()
    (directory / "thumbnail.png").write_bytes(b"new-uncommitted")
    (staging / "previous-thumbnail.png").write_bytes(b"previous-saved")
    (staging / "publish.json").write_text('{"thumbnail.png": true}')
    orphan = business_files.business_root() / str(uuid.uuid4())
    orphan.mkdir()
    (orphan / "partial.mp4").write_bytes(b"partial")
    async def recover():
        engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}")
        monkeypatch.setattr(business_files, "session_factory", async_sessionmaker(engine, expire_on_commit=False))
        await business_files.recover_business_files()
        await engine.dispose()
    asyncio.run(recover())
    assert (directory / "thumbnail.png").read_bytes() == b"previous-saved"
    assert not staging.exists()
    assert not orphan.exists()


def test_partial_recovery_journal_does_not_prevent_startup(api_client, business_files, monkeypatch, test_db_path):
    import uuid
    kit = upload(api_client)
    directory = business_files.kit_directory(kit["id"])
    staging = directory / f".stage-{uuid.uuid4()}"
    staging.mkdir()
    (staging / "publish.json").write_text('{"thumbnail')
    (staging / "previous-thumbnail.png").write_bytes(b"previous")
    async def recover():
        engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}")
        monkeypatch.setattr(business_files, "session_factory", async_sessionmaker(engine, expire_on_commit=False))
        try:
            await business_files.recover_business_files()
        finally:
            await engine.dispose()
    asyncio.run(recover())
    assert (directory / "thumbnail.png").read_bytes() == b"previous"
    assert not staging.exists()


def test_deletion_can_finish_after_files_were_already_removed(api_client, business_files):
    import shutil
    kit = upload(api_client)
    directory = business_files.kit_directory(kit["id"])
    assert directory.is_relative_to(business_files.business_root())
    shutil.rmtree(directory)
    assert api_client.delete(f"{API}/video-kits/{kit['id']}").status_code == 200
    assert api_client.get(f"{API}/video-kits/{kit['id']}").status_code == 404
