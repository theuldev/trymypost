from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Collection

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


SESSION_HEADER = b"x-trymypost-session"
_SESSION_PATTERN = re.compile(rb"[0-9a-f]{64}")


class DesktopSessionMiddleware:
    """Require the current sidecar session on every non-preflight HTTP request."""

    def __init__(
        self,
        app: ASGIApp,
        token_provider: Callable[[Scope], str | None],
        allowed_origins: Collection[str],
    ) -> None:
        self.app = app
        self.token_provider = token_provider
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = scope.get("headers", [])
        origins = [value for name, value in headers if name.lower() == b"origin"]
        if origins:
            if len(origins) != 1:
                await JSONResponse(
                    {"detail": "Forbidden"}, status_code=403
                )(scope, receive, send)
                return
            try:
                origin = origins[0].decode("ascii")
            except UnicodeDecodeError:
                origin = ""
            if origin not in self.allowed_origins:
                await JSONResponse(
                    {"detail": "Forbidden"}, status_code=403
                )(scope, receive, send)
                return

        if scope.get("method") != "OPTIONS":
            supplied_tokens = [
                value for name, value in headers if name.lower() == SESSION_HEADER
            ]
            if len(supplied_tokens) != 1 or _SESSION_PATTERN.fullmatch(
                supplied_tokens[0]
            ) is None:
                await JSONResponse(
                    {"detail": "Unauthorized"}, status_code=401
                )(scope, receive, send)
                return

            expected = self.token_provider(scope)
            if (
                not isinstance(expected, str)
                or re.fullmatch(r"[0-9a-f]{64}", expected) is None
                or not secrets.compare_digest(
                    expected, supplied_tokens[0].decode("ascii")
                )
            ):
                await JSONResponse(
                    {"detail": "Unauthorized"}, status_code=401
                )(scope, receive, send)
                return

        await self.app(scope, receive, send)
