from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


SERVICE_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PACKAGE_ROOT = SERVICE_ROOT / "src" / "trymypost_ai"


def test_package_import_resolves_from_service_source_tree() -> None:
    with tempfile.TemporaryDirectory(prefix="trymypost-import-") as temporary_directory:
        environment = os.environ.copy()
        environment.pop("PYTHONPATH", None)
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                "import trymypost_ai; print(trymypost_ai.__file__)",
            ],
            cwd=temporary_directory,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        )

    imported_path = Path(completed.stdout.strip()).resolve()
    assert imported_path == (EXPECTED_PACKAGE_ROOT / "__init__.py").resolve()
    assert EXPECTED_PACKAGE_ROOT in imported_path.parents
