"""Request and response models for the YouTube connection routes.

Shapes mirror the Drive connection (``schemas/drive.py``): snake_case JSON. Nothing here ever
carries a token, a client secret or an upload session URI back to the client.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class YoutubeOAuthStartRequest(BaseModel):
    client_id: str = Field(..., min_length=10, max_length=320)
    client_secret: str = Field(..., min_length=5, max_length=512)


class YoutubeConnectionOut(BaseModel):
    connected: bool
    email: str | None
    needs_reconnect: bool


class YoutubeOAuthStartOut(BaseModel):
    transaction_id: str
    authorization_url: str


class YoutubeOAuthStatusOut(BaseModel):
    status: Literal["pending", "connected", "failed", "expired"]
    email: str | None
    error: str | None
