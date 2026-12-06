"""Tests for the pasted Drive folder reference parser (pure: it extracts an id, never fetches)."""
from __future__ import annotations

import ast
import logging
import socket
from pathlib import Path

import pytest

from trymypost_ai.application.organizer import drive_links
from trymypost_ai.application.organizer.drive_links import (
    MAX_REFERENCE_LENGTH,
    parse_drive_folder_reference,
)

REAL_ID = "14a9u-Orf-yVEWws_k00VLqDPogh4EA9z"
OTHER_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
ROOT = "https://drive.google.com"


# --------------------------------------------------------------------------- accepted


@pytest.mark.parametrize(
    "text, expected",
    [
        # the real shape the person pasted
        (f"{ROOT}/drive/folders/{REAL_ID}?hl=pt-br", REAL_ID),
        # folder links, in every shape Drive hands out
        (f"{ROOT}/drive/folders/{REAL_ID}", REAL_ID),
        (f"{ROOT}/drive/folders/{REAL_ID}/", REAL_ID),
        (f"{ROOT}/drive/folders/{REAL_ID}?usp=sharing", REAL_ID),
        (f"{ROOT}/drive/folders/{REAL_ID}?usp=drive_link&resourcekey=0-AbCdEf123", REAL_ID),
        (f"{ROOT}/drive/folders/{REAL_ID}?resourcekey=0-AbCdEf123&hl=pt-br#fragment", REAL_ID),
        (f"{ROOT}/drive/folders/{REAL_ID}#frag", REAL_ID),
        (f"{ROOT}/drive/u/0/folders/{REAL_ID}", REAL_ID),
        (f"{ROOT}/drive/u/12/folders/{REAL_ID}?hl=pt-br", REAL_ID),
        (f"{ROOT}/drive/mobile/folders/{REAL_ID}", REAL_ID),
        (f"{ROOT}/drive/u/1/mobile/folders/{REAL_ID}?usp=sharing", REAL_ID),
        (f"{ROOT}/folders/{REAL_ID}", REAL_ID),
        (f"{ROOT}/folders/{REAL_ID}?usp=sharing", REAL_ID),
        # open links
        (f"{ROOT}/open?id={REAL_ID}", REAL_ID),
        (f"{ROOT}/open?id={REAL_ID}&usp=sharing", REAL_ID),
        (f"{ROOT}/open?usp=sharing&id={REAL_ID}&resourcekey=0-x", REAL_ID),
        (f"{ROOT}/open?id={REAL_ID}#x", REAL_ID),
        (f"{ROOT}/open/?id={REAL_ID}", REAL_ID),
        # scheme and host are case-insensitive
        (f"HTTPS://Drive.Google.COM/drive/folders/{REAL_ID}", REAL_ID),
        # surrounding whitespace is trimmed
        (f"  {ROOT}/drive/folders/{REAL_ID}?hl=pt-br \n", REAL_ID),
        (f"\t{ROOT}/open?id={OTHER_ID}\r\n", OTHER_ID),
        (f" {ROOT}/drive/folders/{REAL_ID} ", REAL_ID),  # a non-breaking space from rich text
        # a bare id
        (REAL_ID, REAL_ID),
        (f"  {REAL_ID}\n", REAL_ID),
        (OTHER_ID, OTHER_ID),
        ("a" * 10, "a" * 10),
        ("A-_" * 66 + "Zz", "A-_" * 66 + "Zz"),  # 200 characters
    ],
)
def test_folder_links_and_bare_ids_yield_the_id(text, expected):
    assert parse_drive_folder_reference(text) == expected


def test_the_longest_accepted_input_is_2048_characters():
    base = f"{ROOT}/drive/folders/{REAL_ID}?x="
    exact = base + "a" * (MAX_REFERENCE_LENGTH - len(base))
    assert len(exact) == MAX_REFERENCE_LENGTH == 2048
    assert parse_drive_folder_reference(exact) == REAL_ID
    assert parse_drive_folder_reference(exact + "a") is None


# --------------------------------------------------------------------------- rejected: not a reference


@pytest.mark.parametrize("value", [None, 123, 1.5, b"https://drive.google.com", ["x"], {"a": 1}, object()])
def test_non_text_input_is_rejected(value):
    assert parse_drive_folder_reference(value) is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "\n\t",
        "a" * 9,  # too short for an id
        "a" * 201,  # too long for an id
        "root",
        "My Drive",
        "pasta-de-videos.mp4",  # a dot is not an id character
        "abc/def_ghi-jkl",
        "id_with_$_sign",
        "x" * 5000,
    ],
)
def test_text_that_is_not_an_id_or_a_link_is_rejected(text):
    assert parse_drive_folder_reference(text) is None


# --------------------------------------------------------------------------- rejected: scheme and host


@pytest.mark.parametrize(
    "text",
    [
        # not https
        f"http://drive.google.com/drive/folders/{REAL_ID}",
        f"ftp://drive.google.com/drive/folders/{REAL_ID}",
        f"javascript:alert('{REAL_ID}')",
        f"JavaScript:void({REAL_ID})",
        f"data:text/html,{REAL_ID}",
        f"file:///C:/drive/folders/{REAL_ID}",
        "file://drive.google.com/drive/folders/" + REAL_ID,
        f"drive.google.com/drive/folders/{REAL_ID}",  # no scheme
        f"//drive.google.com/drive/folders/{REAL_ID}",  # scheme-relative
        f"https:/drive.google.com/drive/folders/{REAL_ID}",
        f"https:drive.google.com/drive/folders/{REAL_ID}",
        # another host, or something that only looks like Drive
        f"https://docs.google.com/drive/folders/{REAL_ID}",
        f"https://www.drive.google.com/drive/folders/{REAL_ID}",
        f"https://drive.google.com.evil.example/drive/folders/{REAL_ID}",
        f"https://evildrive.google.com/drive/folders/{REAL_ID}",
        f"https://drive-google.com/drive/folders/{REAL_ID}",
        f"https://drive.google.com./drive/folders/{REAL_ID}",
        f"https://evil.example/drive.google.com/drive/folders/{REAL_ID}",
        f"https://evil.example/?next=https://drive.google.com/drive/folders/{REAL_ID}",
        f"https://evil.example#https://drive.google.com/drive/folders/{REAL_ID}",
        f"https://drive.google.com:8443/drive/folders/{REAL_ID}",
        f"https://drive.google.com:443/drive/folders/{REAL_ID}",
        f"https://127.0.0.1/drive/folders/{REAL_ID}",
        f"https://localhost/drive/folders/{REAL_ID}",
        # user info in the URL
        f"https://user:pass@drive.google.com/drive/folders/{REAL_ID}",
        f"https://user@drive.google.com/drive/folders/{REAL_ID}",
        f"https://drive.google.com@evil.example/drive/folders/{REAL_ID}",
        f"https://drive.google.com:pass@evil.example/drive/folders/{REAL_ID}",
        f"https://drive.google.com\\@evil.example/drive/folders/{REAL_ID}",
        f"https://drive.google.com\\.evil.example/drive/folders/{REAL_ID}",
        # malformed authority
        f"https://[::1/drive/folders/{REAL_ID}",
        f"https://[drive.google.com]/drive/folders/{REAL_ID}",
        "https://",
        "https://drive.google.com",
        "https://drive.google.com/",
    ],
)
def test_other_schemes_hosts_and_user_info_are_rejected(text):
    assert parse_drive_folder_reference(text) is None


# --------------------------------------------------------------------------- rejected: not a folder link


@pytest.mark.parametrize(
    "text",
    [
        # files, downloads and other Drive pages
        f"{ROOT}/file/d/{REAL_ID}/view",
        f"{ROOT}/file/d/{REAL_ID}/view?usp=sharing",
        f"{ROOT}/file/d/{REAL_ID}",
        f"{ROOT}/uc?id={REAL_ID}&export=download",
        f"{ROOT}/drive/my-drive",
        f"{ROOT}/drive/shared-with-me",
        f"{ROOT}/drive/recent",
        f"{ROOT}/drive/search?q={REAL_ID}",
        f"{ROOT}/viewerng/viewer?url={REAL_ID}",
        f"{ROOT}/thumbnail?id={REAL_ID}",
        # folder links without a usable id
        f"{ROOT}/drive/folders",
        f"{ROOT}/drive/folders/",
        f"{ROOT}/drive/folders/short",
        f"{ROOT}/drive/folders/{'a' * 201}",
        f"{ROOT}/drive/folders/{REAL_ID}!",
        f"{ROOT}/drive/folders/%41{REAL_ID[1:]}",
        f"{ROOT}/drive/folders/{REAL_ID};params",
        # paths that merely contain a folder path
        f"{ROOT}/drive/folders/{REAL_ID}/extra",
        f"{ROOT}/drive/folders/{REAL_ID}/{OTHER_ID}",
        f"{ROOT}/x/drive/folders/{REAL_ID}",
        f"{ROOT}//drive/folders/{REAL_ID}",
        f"{ROOT}/drive/u/x/folders/{REAL_ID}",
        f"{ROOT}/drive/u/0/other/folders/{REAL_ID}",
        f"{ROOT}/drive/u/1234/folders/{REAL_ID}",
        f"{ROOT}/drive/folders/../file/d/{REAL_ID}",
        # open links without exactly one usable id
        f"{ROOT}/open",
        f"{ROOT}/open?id=",
        f"{ROOT}/open?id=short",
        f"{ROOT}/open?foo={REAL_ID}",
        f"{ROOT}/open?ID={REAL_ID}",
        f"{ROOT}/open?id={REAL_ID}!",
        f"{ROOT}/open?id={REAL_ID}&id={OTHER_ID}",
        f"{ROOT}/open?id={REAL_ID}&id={REAL_ID}",
        f"{ROOT}/open/x?id={REAL_ID}",
        f"{ROOT}/opened?id={REAL_ID}",
        # a folder path that also carries a (possibly different) id parameter is ambiguous
        f"{ROOT}/drive/folders/{REAL_ID}?id={OTHER_ID}",
        f"{ROOT}/drive/folders/{REAL_ID}?id={REAL_ID}",
        f"{ROOT}/folders/{REAL_ID}?id={OTHER_ID}",
        # someone else's page that mentions a Drive link in the query
        f"{ROOT}/drive/my-drive?next={ROOT}/drive/folders/{REAL_ID}",
    ],
)
def test_links_that_are_not_drive_folder_or_open_links_are_rejected(text):
    assert parse_drive_folder_reference(text) is None


# --------------------------------------------------------------------------- rejected: not exactly one reference


@pytest.mark.parametrize(
    "text",
    [
        f"{ROOT}/drive/folders/{REAL_ID} {ROOT}/drive/folders/{OTHER_ID}",
        f"{ROOT}/drive/folders/{REAL_ID}\n{ROOT}/drive/folders/{OTHER_ID}",
        f"{ROOT}/drive/folders/{REAL_ID}\r\n{ROOT}/open?id={OTHER_ID}",
        f"{ROOT}/drive/folders/{REAL_ID},{ROOT}/drive/folders/{OTHER_ID}",
        f"{ROOT}/drive/folders/{REAL_ID}{ROOT}/drive/folders/{OTHER_ID}",
        f"{REAL_ID} {OTHER_ID}",
        f"{REAL_ID}\n{OTHER_ID}",
        f"{REAL_ID},{OTHER_ID}",
        f"{REAL_ID};{OTHER_ID}",
        f"minha pasta: {ROOT}/drive/folders/{REAL_ID}",
        f"{ROOT}/drive/folders/{REAL_ID} (pasta)",
        f"<{ROOT}/drive/folders/{REAL_ID}>",
        f'"{ROOT}/drive/folders/{REAL_ID}"',
        f"{REAL_ID} extra",
    ],
)
def test_text_holding_several_references_or_extra_words_is_rejected(text):
    assert parse_drive_folder_reference(text) is None


@pytest.mark.parametrize(
    "text",
    [
        f"{ROOT}/drive/folders/{REAL_ID}\x00",
        f"{ROOT}/drive/folders/{REAL_ID}\x07",
        f"{ROOT}/drive/folders/{REAL_ID}\x7f",
        f"{ROOT}/drive/folders/{REAL_ID[:5]}\t{REAL_ID[5:]}",  # URL parsers silently drop tabs/newlines
        f"{ROOT}/drive/folders/{REAL_ID[:5]}\n{REAL_ID[5:]}",
        f"{ROOT}/drive/fol\r\nders/{REAL_ID}",
        f"htt\nps://drive.google.com/drive/folders/{REAL_ID}",
        f"{ROOT}/drive/folders/{REAL_ID}\u00e9",
        f"{ROOT}/drive/folders/{REAL_ID}?q=\u2026",
        f"{ROOT}/drive/folders/{REAL_ID}\u200b",  # zero-width space
        f"{ROOT}/drive/folders/{REAL_ID[:5]}\u00a0{REAL_ID[5:]}",  # non-breaking space inside the id (only the ends are trimmed)
        f"{REAL_ID}\x00",
        f"{REAL_ID}\u00e9",
        f"https://drive.google.com\u3002evil.example/drive/folders/{REAL_ID}",
        f"https://drive.g\u043eogle.com/drive/folders/{REAL_ID}",  # Cyrillic o
    ],
)
def test_control_characters_and_non_ascii_text_are_rejected(text):
    assert parse_drive_folder_reference(text) is None


def test_a_query_with_too_many_fields_is_rejected_instead_of_parsed():
    query = "&".join(f"k{n}=v" for n in range(150))
    assert parse_drive_folder_reference(f"{ROOT}/open?id={REAL_ID}&{query}") is None


# --------------------------------------------------------------------------- it never fetches or logs


_NETWORK_AND_IO_MODULES = {
    "httpx", "requests", "urllib.request", "http", "http.client", "socket", "ssl", "asyncio",
    "aiohttp", "subprocess", "os", "pathlib", "logging",
}


def test_the_module_imports_nothing_that_can_do_io():
    tree = ast.parse(Path(drive_links.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported <= {"__future__", "re", "urllib.parse"}
    assert not imported & _NETWORK_AND_IO_MODULES


def test_parsing_opens_no_connection_and_logs_nothing(monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise AssertionError("the parser tried to use the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    secret = "0-TopSecretResourceKey"

    with caplog.at_level(logging.DEBUG):
        assert parse_drive_folder_reference(f"{ROOT}/drive/folders/{REAL_ID}?resourcekey={secret}") == REAL_ID
        assert parse_drive_folder_reference(f"https://evil.example/?u={ROOT}/drive/folders/{REAL_ID}") is None
        assert parse_drive_folder_reference(REAL_ID) == REAL_ID

    assert caplog.records == []
    assert secret not in caplog.text
