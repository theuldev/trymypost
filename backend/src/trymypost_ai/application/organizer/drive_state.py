"""Access to the Drive singleton rows (connection and sync cursor).

Kept free of the rest of the organizer so ``service`` can reset the cursor when the folder
mapping changes without creating an import cycle.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.db.tenancy import singleton_id
from trymypost_ai.infrastructure.db.models.organizer import DriveConnection, DriveSyncState



async def get_connection(db: AsyncSession) -> DriveConnection | None:
    return await db.get(DriveConnection, singleton_id())


async def get_sync_state(db: AsyncSession) -> DriveSyncState:
    """The cursor row, created on first use."""
    state = await db.get(DriveSyncState, singleton_id())
    if state is None:
        state = DriveSyncState(id=singleton_id(), updated_at=datetime.now(timezone.utc))
        db.add(state)
        # Sessions run without autoflush; flushing makes the new row visible to the next
        # `get`, so a second call in the same transaction cannot create a duplicate.
        await db.flush()
    return state


async def reset_cursor(db: AsyncSession) -> None:
    """Forget the changes page token so the next run does a full, idempotent import.

    The caller commits.
    """
    state = await get_sync_state(db)
    state.changes_page_token = None
    state.updated_at = datetime.now(timezone.utc)

