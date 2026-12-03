import importlib
import sys

from trymypost_ai import __main__ as entrypoint


def test_frozen_self_check_loads_prompts_and_native_dependencies(
    monkeypatch,
    tmp_path,
) -> None:
    for key_name in (
        "GOOGLE_API_KEY",
        "TAVILY_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(key_name, raising=False)

    imported: list[str] = []
    import_module = importlib.import_module

    def recording_import(name: str, package: str | None = None):
        imported.append(name)
        return import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", recording_import)

    entrypoint.main(["--self-check", "--data-dir", str(tmp_path)])

    expected = {
        "aiosqlite",
        "langchain_google_genai",
        "langchain_openai",
        "langchain_anthropic",
        "tavily",
        "chromadb",
        "onnxruntime",
    }
    assert expected.issubset(imported)
    if sys.platform == "win32":
        assert "keyring.backends.Windows" in imported

    from trymypost_ai.application.prompts import PROMPT_FILES, PROMPT_TEMPLATES

    assert len(PROMPT_FILES) == 25
    assert 'resume_analysis' in PROMPT_FILES
    assert 'autofill_suggestions' in PROMPT_FILES
    assert 'resume_improvements' in PROMPT_FILES
    assert set(PROMPT_TEMPLATES) == set(PROMPT_FILES)
    assert (tmp_path / "chroma" / "chroma.sqlite3").is_file()
