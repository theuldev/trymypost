from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.application.posts import worker
from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostHistory, PostStatus


@pytest.mark.asyncio
async def test_completed_task_points_to_persisted_history(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'posts.db').as_posix()}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "AsyncSessionLocal", factory)
    async with factory() as db:
        db.add(GenerationTask(id="task-1", status=PostStatus.PENDING, progress=0))
        await db.commit()

    async def noop(*args, **kwargs):
        return None

    async def settings(*args, **kwargs):
        return SimpleNamespace(provider="test", model_name="test", guidelines="",
                               image_provider="NONE", tavily_api_key=None)

    async def posts(*args, **kwargs):
        return {"content": ["Original one", "Original two"]}

    monkeypatch.setattr(worker.LLMService, "get_settings", settings)
    monkeypatch.setattr(worker.LLMService, "create_llm", lambda _: object())
    monkeypatch.setattr(worker, "UsageTracker", lambda *args: SimpleNamespace(records=[]))
    monkeypatch.setattr(worker, "_run_post_from_description", posts)
    monkeypatch.setattr(worker, "notify_task_event", noop)
    monkeypatch.setattr(worker.AuditService, "log_post_generation_started", noop)
    monkeypatch.setattr(worker.AuditService, "log_post_generation_completed", noop)

    await worker.run_generation_pipeline("task-1", {
        "input_mode": "description", "description": "Hello", "topic": "Topic",
        "include_hooks": False, "include_review": False,
        "include_hashtags": False, "include_visual": False,
    })

    async with factory() as db:
        task = await db.get(GenerationTask, "task-1")
        assert task.status == PostStatus.COMPLETED
        history = await db.get(PostHistory, task.result["post_history_id"])
        assert history is not None
        assert history.content[1]["content"] == "Original two"
    await engine.dispose()
