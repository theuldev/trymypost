"""Turn text the user pasted into a Google Drive folder id, without touching the network.

This is a pure function: no I/O, no logging, nothing is ever requested. It only *extracts* an
id from the text; whether that id is a folder the connected account can open is decided
later by asking the Drive API for it (``DriveClient.get_folder``).

Accepted (anything else is ``None``):

* a bare Drive id (``[A-Za-z0-9_-]{10,200}``), and
* an ``https://drive.google.com`` link of one of these shapes, with any query string or
  fragment (``?hl=pt-br``, ``?usp=sharing``, ``resourcekey=...`` are ignored, never used or
  kept):

  - ``/drive/folders/<id>``
  - ``/drive/u/<n>/folders/<id>`` and ``/drive/mobile/folders/<id>``
  - ``/folders/<id>``
  - ``/open?id=<id>``

The host must be exactly ``drive.google.com`` (no port, no user info, no look-alike), the
scheme must be ``https``, and the text must hold exactly one reference: whitespace or control
characters anywhere (so two links, or a link plus words), non-ASCII text, and an ``id`` that
is repeated or that contradicts the path are all rejected. File links (``/file/d/...``), docs,
``javascript:``/``data:``/``file:`` and plain ``http`` are rejected too.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit

MAX_REFERENCE_LENGTH = 2048
DRIVE_HOST = "drive.google.com"

_ID = r"[A-Za-z0-9_-]{10,200}"
_BARE_ID = re.compile(_ID)
_FOLDER_PATH = re.compile(rf"/(?:drive/(?:u/\d{{1,3}}/)?(?:mobile/)?)?folders/(?P<id>{_ID})/?")
_OPEN_PATH = "/open"
_MAX_QUERY_FIELDS = 100


def parse_drive_folder_reference(text: str) -> str | None:
    """The Drive id named by ``text`` (a folder link or a bare id), or ``None``."""
    if not isinstance(text, str):
        return None
    # Unicode spaces around a pasted link (a non-breaking space from rich text) are trimmed too; the same
    # characters *inside* the text are caught by the ASCII check below.
    candidate = text.strip()
    if not candidate or len(candidate) > MAX_REFERENCE_LENGTH:
        return None
    # Space, control characters and anything non-ASCII: several references, or text that URL
    # parsers would silently clean up (they drop tabs/newlines) and so read differently.
    if any(ord(char) <= 0x20 or ord(char) >= 0x7F for char in candidate):
        return None
    if _BARE_ID.fullmatch(candidate):
        return candidate
    return _id_from_link(candidate)


def _id_from_link(link: str) -> str | None:
    try:
        parts = urlsplit(link)
        fields = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=_MAX_QUERY_FIELDS)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.netloc.lower() != DRIVE_HOST:
        return None  # also excludes user info ("@"), ports, trailing dots and look-alike hosts
    ids_in_query = [value for key, value in fields if key == "id"]

    folder = _FOLDER_PATH.fullmatch(parts.path)
    if folder is not None:
        # A folder path that also carries an ``id`` parameter is ambiguous: refuse to pick one.
        return None if ids_in_query else folder.group("id")
    if parts.path.rstrip("/") == _OPEN_PATH and len(ids_in_query) == 1:
        return ids_in_query[0] if _BARE_ID.fullmatch(ids_in_query[0]) else None
    return None
