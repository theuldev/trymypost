"""HTTP routes for the YouTube connection, mounted under `/api/v1/integrations/youtube`.

The routes are thin and copy ``drive_routes.py``: the OAuth redirect flow lives in the shared
``GoogleOAuthManager`` and the stored login in the signed-in account's ``YoutubeRuntime``. Google sends the
browser back to the public callback below, which has no bearer token and therefore finds the account through the
transaction's ``state``. Publishing a video is not here: it belongs to the organizer routes
(``/organizer/posts/{id}/channels/{platform}/youtube/...``).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.organizer.youtube_hub import get_youtube_oauth_manager
from trymypost_ai.application.organizer.youtube_runtime import YoutubeRuntime, get_youtube_runtime
from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.db.tenancy import require_current_user_id
from trymypost_ai.integrations.google_oauth import GoogleOAuthManager
from trymypost_ai.transport.http.gmail_oauth_routes import _page
from trymypost_ai.transport.http.schemas.youtube import (
    YoutubeConnectionOut,
    YoutubeOAuthStartOut,
    YoutubeOAuthStartRequest,
    YoutubeOAuthStatusOut,
)

router = APIRouter(prefix="/integrations/youtube", tags=["youtube"])
public_router = APIRouter()

CALLBACK_PATH = "/integrations/youtube/oauth/callback"


def youtube_redirect_uri() -> str:
    """The redirect URI to register in the account's Google OAuth client."""
    settings = get_settings()
    return f"{settings.public_base_url.rstrip('/')}{settings.api_prefix}{CALLBACK_PATH}"


# --------------------------------------------------------------------------- OAuth callback (public)


@public_router.get(CALLBACK_PATH, include_in_schema=False)
async def youtube_oauth_callback(
    state: str = "",
    code: str = "",
    error: str = "",
    manager: GoogleOAuthManager = Depends(get_youtube_oauth_manager),
):
    transaction = await manager.complete(state, code, error or None)
    if transaction is None:
        return _page(
            "Link inválido",
            "Esta autorização não é válida ou expirou. Volte ao TryMyPost e tente novamente.",
            400,
        )
    if transaction.status == "connected":
        return _page("Autorização concluída", "Você já pode fechar esta janela e voltar ao TryMyPost.")
    return _page("Não foi possível concluir", "Volte ao TryMyPost para ver o motivo e tentar novamente.", 400)


# --------------------------------------------------------------------------- connection


@router.get("", response_model=YoutubeConnectionOut)
async def get_connection(
    db: AsyncSession = Depends(get_db), runtime: YoutubeRuntime = Depends(get_youtube_runtime)
):
    return await runtime.status(db)


@router.get("/oauth/redirect-uri")
async def get_redirect_uri():
    return {"redirect_uri": youtube_redirect_uri()}


@router.post("/oauth/start", response_model=YoutubeOAuthStartOut)
async def start_oauth(
    body: YoutubeOAuthStartRequest, manager: GoogleOAuthManager = Depends(get_youtube_oauth_manager)
):
    try:
        transaction_id, authorization_url = await manager.start(
            require_current_user_id(), body.client_id, body.client_secret, youtube_redirect_uri()
        )
    except ValueError:
        raise HTTPException(422, "oauth_client_not_configured") from None
    except RuntimeError:
        raise HTTPException(409, "oauth_already_pending") from None
    return {"transaction_id": transaction_id, "authorization_url": authorization_url}


@router.get("/oauth/{transaction_id}", response_model=YoutubeOAuthStatusOut)
async def get_oauth_status(
    transaction_id: str, manager: GoogleOAuthManager = Depends(get_youtube_oauth_manager)
):
    return manager.status(require_current_user_id(), transaction_id)


@router.post("/oauth/{transaction_id}/cancel")
async def cancel_oauth(
    transaction_id: str, manager: GoogleOAuthManager = Depends(get_youtube_oauth_manager)
):
    await manager.cancel(require_current_user_id(), transaction_id)
    return {"status": "cancelled"}


@router.delete("", status_code=204, response_class=Response)
async def disconnect(runtime: YoutubeRuntime = Depends(get_youtube_runtime)):
    """Forget the YouTube login (local credentials and row only; nothing is revoked at Google).
    Posts, copy, settings and upload jobs are kept."""
    await runtime.disconnect()
    return Response(status_code=204)
