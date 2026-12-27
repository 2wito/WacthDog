import ast
from pathlib import Path

import pytest

APP = Path(__file__).parents[2] / "app"
FRAMEWORKS = {"fastapi", "pydantic", "pydantic_settings", "sqlite3", "starlette"}
CORE_FILES = sorted(
    path
    for path in APP.glob("modules/*/*.py")
    if path.name in {"domain.py", "ports.py", "service.py"}
)


def test_core_files_were_found():
    assert len(CORE_FILES) >= 9


@pytest.mark.parametrize("path", CORE_FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_core_does_not_depend_on_frameworks_or_adapters(path):
    imported = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")

    assert not {name.split(".")[0] for name in imported} & FRAMEWORKS
    assert not [name for name in imported if ".adapters" in name]
