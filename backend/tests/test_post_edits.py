import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.post import PostHistory, PostStatus


def seed_post(path, owner_id):
    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            db.add(PostHistory(
                id="post-1", user_id=owner_id, topic="Topic", style="Technical", audience="Developers",
                experience="Senior", objective="Authority", format="Listicle",
                status=PostStatus.COMPLETED,
                content=[{"variation": 1, "content": "Original one"},
                         {"variation": 2, "content": "Original two"}],
            ))
            await db.commit()
        await engine.dispose()
    asyncio.run(run())


def test_edits_validate_index_and_content_without_changing_original(api_client, test_db_path):
    seed_post(test_db_path, api_client.user_id)
    url = "/api/v1/history/post-1/edits"
    for index, content in [(-1, "edit"), (2, "edit"), (0, "  ")]:
        response = api_client.post(url, json={"post_index": index, "content": content})
        assert response.status_code == 422

    response = api_client.post(url, json={"post_index": 1, "content": "Edited two"})
    assert response.status_code == 200
    assert response.json()["post_index"] == 1
    assert response.json()["content"] == "Edited two"
    assert api_client.get(url).json()[0]["content"] == "Edited two"
    assert api_client.get("/api/v1/history/post-1").json()["posts_data"][1]["content"] == "Original two"
