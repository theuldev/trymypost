"""The request side every publishing platform shares: the post, its channel and the login state.

The routes ask a platform to publish, retry or cancel a channel; each platform's module validates its own
rules, but they all start by loading the post and its channel and by reading the login in a way that never
fails the request.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.organizer import service
from trymypost_ai.infrastructure.db.models.organizer import ContentPost, ContentPostChannel

logger = logging.getLogger(__name__)

CONNECTION_STATES = ("connected", "needs_reconnect", "not_connected")


async def connection_state_of(runtime: Any, db: AsyncSession, *, label: str) -> str:
    """The login state, or ``not_connected`` when it cannot be read: it decorates responses and gates a
    publish request, so a broken lookup must not fail either."""
    try:
        state = await runtime.connection_state(db)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.info("could not read the %s connection (%s)", label, type(error).__name__)
        return "not_connected"
    return state if state in CONNECTION_STATES else "not_connected"


async def load_post(db: AsyncSession, post_id: str, *, fresh: bool = False) -> ContentPost:
    post = await db.get(ContentPost, post_id, populate_existing=fresh)
    if post is None:
        raise service.NotFound("post_not_found")
    return post


def channel_of(post: ContentPost, platform: str) -> ContentPostChannel:
    channel = next((item for item in post.channels if item.platform == platform), None)
    if channel is None:
        raise service.NotFound("channel_not_found")
    return channel
