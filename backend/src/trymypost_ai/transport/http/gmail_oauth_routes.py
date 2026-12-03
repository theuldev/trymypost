"""Public callback Google redirects the browser to after Gmail consent."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.integrations.gmail_oauth import gmail_oauth_manager

public_router = APIRouter()

CALLBACK_PATH = "/integrations/gmail/oauth/callback"


def gmail_redirect_uri() -> str:
    """The redirect URI to register in the user's Google OAuth client."""
    settings = get_settings()
    return f"{settings.public_base_url.rstrip('/')}{settings.api_prefix}{CALLBACK_PATH}"


def _page(title: str, message: str, status_code: int = 200) -> HTMLResponse:
    body = (
        "<!doctype html><html lang='pt-BR'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>TryMyPost</title><body style='font:16px system-ui,sans-serif;padding:3rem;color:#25334b'>"
        f"<h2>{html.escape(title)}</h2><p>{html.escape(message)}</p></body></html>"
    )
    return HTMLResponse(
        body,
        status_code=status_code,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@public_router.get(CALLBACK_PATH, include_in_schema=False)
async def gmail_oauth_callback(state: str = "", code: str = "", error: str = ""):
    transaction = await gmail_oauth_manager.complete(state, code, error or None)
    if transaction is None:
        return _page("Link inválido", "Esta autorização não é válida ou expirou. Volte ao TryMyPost e tente novamente.", 400)
    if transaction.status == "connected":
        return _page("Autorização concluída", "Você já pode fechar esta janela e voltar ao TryMyPost.")
    return _page("Não foi possível concluir", "Volte ao TryMyPost para ver o motivo e tentar novamente.", 400)
