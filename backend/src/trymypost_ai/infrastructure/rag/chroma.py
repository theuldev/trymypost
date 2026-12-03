"""Chroma PersistentClient construction for local vector storage."""

from pathlib import Path


def create_persistent_client(path: str | Path):
    import chromadb

    vector_directory = Path(path).expanduser()
    vector_directory.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(vector_directory))
