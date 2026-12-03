import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.code_preset import CodeImagePreset
from scripts.migrate_legacy_data import (
    _add_rag_vectors_without_overwriting,
    _copy_media_without_overwriting,
    _copy_relational_tables,
)


def _preset(preset_id: str, name: str) -> CodeImagePreset:
    return CodeImagePreset(
        id=preset_id,
        name=name,
        theme="dark",
        language="python",
        syntax_theme="vscode-dark",
        font_family="monospace",
        font_size="14",
        padding="16",
        window_style="mac",
        show_line_numbers=True,
    )


@pytest.mark.asyncio
async def test_relational_import_is_idempotent_and_does_not_overwrite_existing_rows(tmp_path):
    source_url = f"sqlite+aiosqlite:///{(tmp_path / 'legacy.db').as_posix()}"
    target_url = f"sqlite+aiosqlite:///{(tmp_path / 'local.db').as_posix()}"
    source_engine = create_async_engine(source_url)
    target_engine = create_async_engine(target_url)
    try:
        async with source_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(
                lambda sync: sync.execute(
                    CodeImagePreset.__table__.insert().values(
                        id="legacy-id", name="Imported preset", theme="dark", language="python",
                        syntax_theme="vscode-dark", font_family="monospace", font_size="14",
                        padding="16", window_style="mac", show_line_numbers=True,
                    )
                )
            )
        async with target_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(
                lambda sync: sync.execute(
                    CodeImagePreset.__table__.insert().values(
                        id="legacy-id", name="Keep local preset", theme="dark", language="python",
                        syntax_theme="vscode-dark", font_family="monospace", font_size="14",
                        padding="16", window_style="mac", show_line_numbers=True,
                    )
                )
            )

        await _copy_relational_tables(source_url, target_url)
        await _copy_relational_tables(source_url, target_url)
        async with target_engine.connect() as connection:
            result = await connection.execute(
                CodeImagePreset.__table__.select().where(CodeImagePreset.id == "legacy-id")
            )
            row = result.mappings().one()
        assert row["name"] == "Keep local preset"
    finally:
        await source_engine.dispose()
        await target_engine.dispose()


def test_media_import_keeps_existing_local_files_and_copies_new_files(tmp_path):
    source = tmp_path / "source"
    target = tmp_path / "target"
    (source / "generated").mkdir(parents=True)
    (target / "generated").mkdir(parents=True)
    (source / "generated" / "same.png").write_bytes(b"legacy")
    (target / "generated" / "same.png").write_bytes(b"local")
    (source / "generated" / "new.png").write_bytes(b"new")

    copied = _copy_media_without_overwriting(source, target)

    assert copied == 1
    assert (target / "generated" / "same.png").read_bytes() == b"local"
    assert (target / "generated" / "new.png").read_bytes() == b"new"


def test_rag_import_keeps_existing_local_vectors_and_adds_new_ids():
    class Collection:
        def __init__(self):
            self.records = {"existing": ("local text", [1.0, 0.0], {"owner": "local"})}

        def get(self, *, ids, include):
            assert include == ["metadatas"]
            return {"ids": [item for item in ids if item in self.records]}

        def add(self, *, ids, embeddings, documents, metadatas):
            for item_id, vector, document, metadata in zip(
                ids, embeddings, documents, metadatas, strict=True
            ):
                if item_id in self.records:
                    raise AssertionError(f"attempted to overwrite {item_id}")
                self.records[item_id] = (document, vector, metadata)

    collection = Collection()

    imported = _add_rag_vectors_without_overwriting(
        collection,
        ids=["existing", "new"],
        embeddings=[[0.0, 1.0], [0.5, 0.5]],
        documents=["source text", "new source text"],
        metadatas=[{"owner": "source"}, {"owner": "source"}],
    )

    assert imported == 1
    assert collection.records["existing"] == (
        "local text",
        [1.0, 0.0],
        {"owner": "local"},
    )
    assert collection.records["new"] == (
        "new source text",
        [0.5, 0.5],
        {"owner": "source"},
    )
