"""Request and response models for the Google Drive connection and sync routes.

Shapes mirror ``apps/desktop/src/features/organizer/drive.ts`` (snake_case JSON, ISO-8601 UTC
timestamps ending in "Z"). Nothing here ever carries a token, a client secret or a thumbnail
URL back to the client.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class DriveOAuthStartRequest(BaseModel):
    client_id: str = Field(..., min_length=10, max_length=320)
    client_secret: str = Field(..., min_length=5, max_length=512)


class DriveConnectionOut(BaseModel):
    connected: bool
    email: str | None
    needs_reconnect: bool


class DriveOAuthStartOut(BaseModel):
    transaction_id: str
    authorization_url: str


class DriveOAuthStatusOut(BaseModel):
    status: Literal["pending", "connected", "failed", "expired"]
    email: str | None
    error: str | None


class DriveFolderOut(BaseModel):
    id: str
    name: str
    # Whether files can be moved into and out of the folder (Drive's canAddChildren and
    # canRemoveChildren); null when Google did not say, which is "unknown", not "no".
    can_move: bool | None


class DriveFolderResolveRequest(BaseModel):
    """A pasted Drive folder link or bare id. Only the id is ever extracted from it."""

    reference: str = Field(..., min_length=1, max_length=2048)


class DriveFolderPageOut(BaseModel):
    parent: DriveFolderOut | None
    items: list[DriveFolderOut]
    next_page_token: str | None


class DriveLastImportOut(BaseModel):
    count: int
    at: str


class DriveSyncStatusOut(BaseModel):
    state: Literal["disconnected", "not_configured", "idle", "syncing", "error", "needs_reconnect"]
    last_sync_at: str | None
    last_error: str | None
    pending_moves: int
    failed_moves: int
    last_import: DriveLastImportOut | None

