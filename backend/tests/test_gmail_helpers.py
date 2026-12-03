import base64
import asyncio
from email.header import decode_header, make_header
from email.parser import BytesParser
from email.policy import default
from urllib.parse import parse_qs, urlparse

import pytest

from trymypost_ai.integrations.gmail import (
    GMAIL_SEND_SCOPE,
    build_authorization_url,
    create_pkce_pair,
    encode_gmail_message,
)
from trymypost_ai.integrations.gmail_oauth import GmailOAuthManager


def test_authorization_uses_pkce_state_and_only_send_and_identity_scopes():
    verifier, challenge = create_pkce_pair()
    url = build_authorization_url(
        client_id="desktop-client.apps.googleusercontent.com",
        redirect_uri="http://127.0.0.1:41827/oauth/callback",
        state="random-state-value",
        code_challenge=challenge,
    )
    query = parse_qs(urlparse(url).query)

    assert len(verifier) >= 43
    assert query["state"] == ["random-state-value"]
    assert query["code_challenge_method"] == ["S256"]
    assert set(query["scope"][0].split()) == {"openid", "email", GMAIL_SEND_SCOPE}
    assert "gmail.readonly" not in query["scope"][0]


def test_message_is_utf8_and_encoded_for_gmail_api():
    raw = encode_gmail_message(
        recipient="recruiter@example.com",
        subject="Olá, vaga de engenharia",
        body="Mensagem sintética.\nAté logo.",
    )
    padded = raw + "=" * (-len(raw) % 4)
    message = BytesParser(policy=default).parsebytes(base64.urlsafe_b64decode(padded))

    assert message["To"] == "recruiter@example.com"
    assert str(make_header(decode_header(message["Subject"]))) == "Olá, vaga de engenharia"
    assert "Mensagem sintética." in message.get_content()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"recipient": "bad@example.com\nBcc: victim@example.com", "subject": "Hello", "body": "Body"},
        {"recipient": "person@example.com, other@example.com", "subject": "Hello", "body": "Body"},
        {"recipient": "person@example.com", "subject": "Hello\nBcc: victim@example.com", "body": "Body"},
        {"recipient": "person@example.com", "subject": "Hello", "body": "  "},
    ],
)
def test_message_rejects_header_injection_and_empty_body(kwargs):
    with pytest.raises(ValueError):
        encode_gmail_message(**kwargs)


def test_loopback_callback_rejects_wrong_state_without_exchanging_code():
    async def exercise():
        manager = GmailOAuthManager()
        transaction_id, authorization_url = await manager.start(
            "synthetic-desktop-client-id", "synthetic-desktop-client-secret"
        )
        redirect_uri = parse_qs(urlparse(authorization_url).query)["redirect_uri"][0]
        assert urlparse(redirect_uri).path == ""
        port = urlparse(redirect_uri).port
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(
            b"GET /?state=attacker-state&code=synthetic-code HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\nConnection: close\r\n\r\n"
        )
        await writer.drain()
        response = await reader.read()
        writer.close()
        await writer.wait_closed()
        try:
            status = manager.status(transaction_id)
            assert b"200 OK" in response
            assert status["status"] == "failed"
            assert status["error"] == "oauth_state_mismatch"
        finally:
            await manager.close()

    asyncio.run(exercise())


def test_cancelled_oauth_closes_its_temporary_loopback_listener():
    async def exercise():
        manager = GmailOAuthManager()
        transaction_id, authorization_url = await manager.start(
            "synthetic-desktop-client-id", "synthetic-desktop-client-secret"
        )
        port = urlparse(parse_qs(urlparse(authorization_url).query)["redirect_uri"][0]).port
        await manager.cancel(transaction_id)
        assert manager.status(transaction_id)["error"] == "oauth_cancelled"
        with pytest.raises(OSError):
            await asyncio.open_connection("127.0.0.1", port)
        await manager.close()

    asyncio.run(exercise())
