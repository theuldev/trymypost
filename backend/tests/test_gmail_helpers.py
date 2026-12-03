import base64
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
