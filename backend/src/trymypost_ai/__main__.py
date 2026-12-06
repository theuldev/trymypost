from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import uvicorn

# What ``--reload`` must ignore: the virtual environment the server runs from. Uvicorn always watches the folder
# it is started from (``backend/``), and that folder also holds ``.venv``: a change there (``uv sync``, another
# checkout sharing uv's hard-linked cache) restarted the API, even before it had finished starting. Listing
# ``reload_dirs`` does not help, uvicorn adds the current folder anyway; an excluded folder is skipped.
VIRTUAL_ENV_DIR = Path(sys.prefix).resolve()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the TryMyPost API.")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--reload", action="store_true", help="development auto-reload")
    args = parser.parse_args(argv)

    options: dict[str, Any] = {"host": args.host, "port": args.port, "reload": args.reload}
    if args.reload:
        options["reload_excludes"] = [str(VIRTUAL_ENV_DIR)]
    uvicorn.run("trymypost_ai.transport.http.app:app", **options)


if __name__ == "__main__":
    main()
