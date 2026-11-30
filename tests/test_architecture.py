"""Enforce the dependency direction across the application packages."""

import ast
from pathlib import Path


def test_application_layers_import_in_one_direction():
    root = Path(__file__).resolve().parents[1]
    allowed = {
        "api": set(),
        "repo": set(),
        "ui": {"api"},
        "investigate": {"api"},
        "trade": {"api"},
    }
    storage_callers = {"api/live/collection.py", "api/indicators/engine.py", "api/history/workflow.py"}
    for layer, dependencies in allowed.items():
        for path in (root / layer).rglob("*.py"):
            modules = set()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    modules.update(name.name for name in node.names)
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    modules.add(node.module)
            imports = {module.split(".")[0] for module in modules}
            relative = path.relative_to(root).as_posix()
            permitted = dependencies | {layer}
            if relative in storage_callers:
                permitted.add("repo")
            assert imports.intersection(allowed) <= permitted, relative
            if layer == "ui":
                assert {module for module in modules if module.split(".")[0] == "api"} <= {"api.indicators"}, relative
            if layer != "api":
                assert not imports.intersection({"httpx", "websockets"}), relative
            if layer != "repo":
                assert "duckdb" not in imports, relative
