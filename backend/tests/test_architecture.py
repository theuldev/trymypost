import ast
from pathlib import Path


APPLICATION_ROOT = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "trymypost_ai"
    / "application"
)
REQUIRED_MODULES = (
    "services/pipeline_service.py",
    "tasks/local_task_runner.py",
    "rag/service.py",
    "posts/worker.py",
)


def test_application_modules_do_not_import_fastapi() -> None:
    missing = [
        relative
        for relative in REQUIRED_MODULES
        if not (APPLICATION_ROOT / relative).is_file()
    ]
    assert not missing, f"application modules are missing: {missing}"

    violations: list[str] = []
    for path in sorted(APPLICATION_ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imported_modules = [node.module or ""]
            else:
                continue

            if any(
                module == "fastapi"
                or module.startswith("fastapi.")
                or module == "starlette"
                or module.startswith("starlette.")
                for module in imported_modules
            ):
                violations.append(f"{path}: {imported_modules}")

    assert not violations, "\n".join(violations)
