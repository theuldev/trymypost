"""HTTP routes for the Google Drive connection, mounted under `/api/v1/integrations/drive`.

The routes are thin: the OAuth redirect flow lives in ``GoogleOAuthManager`` and everything else in the
signed-in account's ``DriveSyncEngine``. They mirror the Gmail connection routes: each account brings its own
Google OAuth client, and Google sends the browser back to the public callback below, which has no bearer
token and therefore finds the account through the transaction's ``state``.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.organizer import drive_state, service
from trymypost_ai.application.organizer.drive_engine import (
    DriveRejected,
    DriveSyncEngine,
    DriveUnavailable,
    get_drive_engine,
    get_drive_oauth_manager,
)
from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.db.tenancy import require_current_user_id
from trymypost_ai.integrations.google_oauth import GoogleOAuthManager
from trymypost_ai.transport.http.gmail_oauth_routes import _page
from trymypost_ai.transport.http.schemas.drive import (
    DriveConnectionOut,
    DriveFolderOut,
    DriveFolderPageOut,
    DriveFolderResolveRequest,
    DriveOAuthStartOut,
    DriveOAuthStartRequest,
    DriveOAuthStatusOut,
)

router = APIRouter(prefix="/integrations/drive", tags=["drive"])
public_router = APIRouter()

CALLBACK_PATH = "/integrations/drive/oauth/callback"

_STATUS_BY_ERROR = (
    (service.NotFound, 404),
    (service.Conflict, 409),
    (service.Invalid, 422),
    (DriveUnavailable, 503),
    (DriveRejected, 502),
)

# "root" is My Drive; anything else must look like a Drive id.
_FOLDER_ID_PATTERN = r"^(root|[A-Za-z0-9_-]{1,200})$"


def drive_redirect_uri() -> str:
    """The redirect URI to register in the account's Google OAuth client."""
    settings = get_settings()
    return f"{settings.public_base_url.rstrip('/')}{settings.api_prefix}{CALLBACK_PATH}"


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except service.OrganizerError as error:
        for error_type, status_code in _STATUS_BY_ERROR:
            if isinstance(error, error_type):
                raise HTTPException(status_code, error.code) from None
        raise


# --------------------------------------------------------------------------- OAuth callback (public)


@public_router.get(CALLBACK_PATH, include_in_schema=False)
async def drive_oauth_callback(
    state: str = "",
    code: str = "",
    error: str = "",
    manager: GoogleOAuthManager = Depends(get_drive_oauth_manager),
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


@router.get("", response_model=DriveConnectionOut)
async def get_connection(db: AsyncSession = Depends(get_db)):
    connection = await drive_state.get_connection(db)
    return {
        "connected": connection is not None,
        "email": connection.account_email if connection else None,
        "needs_reconnect": bool(connection and connection.needs_reconnect),
    }


@router.get("/oauth/redirect-uri")
async def get_redirect_uri():
    return {"redirect_uri": drive_redirect_uri()}


@router.post("/oauth/start", response_model=DriveOAuthStartOut)
async def start_oauth(
    body: DriveOAuthStartRequest, manager: GoogleOAuthManager = Depends(get_drive_oauth_manager)
):
    try:
        transaction_id, authorization_url = await manager.start(
            require_current_user_id(), body.client_id, body.client_secret, drive_redirect_uri()
        )
    except ValueError:
        raise HTTPException(422, "oauth_client_not_configured") from None
    except RuntimeError:
        raise HTTPException(409, "oauth_already_pending") from None
    return {"transaction_id": transaction_id, "authorization_url": authorization_url}


@router.get("/oauth/{transaction_id}", response_model=DriveOAuthStatusOut)
async def get_oauth_status(
    transaction_id: str, manager: GoogleOAuthManager = Depends(get_drive_oauth_manager)
):
    return manager.status(require_current_user_id(), transaction_id)


@router.post("/oauth/{transaction_id}/cancel")
async def cancel_oauth(
    transaction_id: str, manager: GoogleOAuthManager = Depends(get_drive_oauth_manager)
):
    await manager.cancel(require_current_user_id(), transaction_id)
    return {"status": "cancelled"}


@router.delete("", status_code=204, response_class=Response)
async def disconnect(engine: DriveSyncEngine = Depends(get_drive_engine)):
    """Forget the Drive login. Posts, copy, settings and slots are kept."""
    await engine.disconnect()
    return Response(status_code=204)


# --------------------------------------------------------------------------- folder picker


@router.get("/folders", response_model=DriveFolderPageOut)
async def list_folders(
    parent: str = Query(default="root", pattern=_FOLDER_ID_PATTERN),
    page_token: str | None = Query(default=None, max_length=512),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    with _http_errors():
        return await engine.browse_folders(parent, page_token)


# Fixed paths are registered ahead of anything shaped like `/folders/{...}`.
@router.get("/folders/shared", response_model=DriveFolderPageOut)
async def list_shared_folders(
    page_token: str | None = Query(default=None, max_length=512),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    """Folders other accounts shared with the connected one ("Shared with me"); `parent` is null."""
    with _http_errors():
        return await engine.browse_shared_folders(page_token)


@router.post("/folders/resolve", response_model=DriveFolderOut)
async def resolve_folder(
    body: DriveFolderResolveRequest, engine: DriveSyncEngine = Depends(get_drive_engine)
):
    """Turn a pasted folder link or id into a folder the connected account can open.

    422 `invalid_folder_reference` (no folder id in the text), 404 `folder_not_found` (no access
    or no such folder: Drive does not tell them apart) and 422 `not_a_folder`. The link is never
    fetched or logged.
    """
    with _http_errors():
        return await engine.resolve_folder(body.reference)
