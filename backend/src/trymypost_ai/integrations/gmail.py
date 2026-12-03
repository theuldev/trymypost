"""Small, auditable helpers for the Gmail desktop OAuth and send flow."""

from __future__ import annotations

import base64
import hashlib
import secrets
from email.message import EmailMessage
from urllib.parse import urlencode
from email_validator import EmailNotValidError, validate_email


GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
IDENTITY_SCOPES = ("openid", "email")
AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"


def create_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode("ascii")


def build_authorization_url(
    *, client_id: str, redirect_uri: str, state: str, code_challenge: str
) -> str:
    if not client_id.strip() or "\r" in client_id or "\n" in client_id:
        raise ValueError("A valid OAuth client ID is required")
    query = urlencode({
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join((*IDENTITY_SCOPES, GMAIL_SEND_SCOPE)),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    })
    return f"{AUTHORIZATION_ENDPOINT}?{query}"


def encode_gmail_message(*, recipient: str, subject: str, body: str) -> str:
    """Create Gmail's base64url RFC 2822 payload after rejecting header injection."""
    recipient = recipient.strip()
    subject = subject.strip()
    if not recipient or "\r" in recipient or "\n" in recipient:
        raise ValueError("A valid recipient email is required")
    try:
        recipient = validate_email(recipient, check_deliverability=False).normalized
    except EmailNotValidError:
        raise ValueError("A valid recipient email is required") from None
    if not subject or "\r" in subject or "\n" in subject:
        raise ValueError("A valid subject is required")
    if not body.strip():
        raise ValueError("Email body is required")
    message = EmailMessage()
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    return base64.urlsafe_b64encode(message.as_bytes()).rstrip(b"=").decode("ascii")
