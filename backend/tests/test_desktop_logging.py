import logging
import os
from pathlib import Path
import subprocess
import sys

from trymypost_ai.__main__ import _DesktopLogPrivacyFilter


def test_desktop_log_filter_removes_message_arguments_and_tracebacks() -> None:
    record = logging.LogRecord(
        name="trymypost_ai.application.rag",
        level=logging.ERROR,
        pathname="service.py",
        lineno=42,
        msg="provider token=%s for resume %s",
        args=("private-token", "personal-resume"),
        exc_info=(RuntimeError, RuntimeError("private provider response"), None),
    )
    record.stack_info = "private stack frame"

    assert _DesktopLogPrivacyFilter().filter(record)
    rendered = record.getMessage()

    assert rendered == "trymypost_ai.application.rag.<module>"
    assert "private-token" not in rendered
    assert "personal-resume" not in rendered
    assert "private provider response" not in rendered
    assert record.exc_info is None
    assert record.stack_info is None


def test_desktop_runtime_writes_only_safe_metadata_to_os_log_directory(
    tmp_path: Path,
) -> None:
    service_root = Path(__file__).resolve().parents[1]
    cache_dir = tmp_path / "cache"
    log_dir = tmp_path / "logs"
    environment = os.environ.copy()
    environment["TRYMYPOST_CACHE_DIR"] = str(cache_dir)
    environment["TRYMYPOST_LOG_DIR"] = str(log_dir)
    environment["PYTHONPATH"] = str(service_root / "src")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import logging; from trymypost_ai.__main__ import "
            "_configure_desktop_runtime_directories; "
            "_configure_desktop_runtime_directories(); "
            "logging.getLogger('test.private').error('api_key=private-secret')",
        ],
        cwd=service_root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    log_text = (log_dir / "ai-engine.log").read_text("utf-8")
    assert cache_dir.is_dir()
    assert "test.private.<module>" in log_text
    assert "private-secret" not in log_text
    assert "api_key" not in log_text
