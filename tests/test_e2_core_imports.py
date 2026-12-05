"""Test E2 : imports statiques du Core limités à la stdlib et au package."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PACKAGE = _ROOT / "sinmonto"
_NETWORK_ROOTS = {
    "socket", "ssl", "http", "urllib", "ftplib", "smtplib", "telnetlib",
}


def test_e2_core_has_only_stdlib_or_internal_static_imports() -> None:
    """Contrôle les imports AST, sans prétendre détecter les imports dynamiques."""
    problems: list[str] = []

    for source in sorted(_PACKAGE.glob("*.py")):
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".", 1)[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                # Un import relatif reste dans le package Sinmonto.
                if node.level:
                    continue
                if node.module is None:
                    continue
                roots = [node.module.split(".", 1)[0]]
            else:
                continue

            for root in roots:
                if root in _NETWORK_ROOTS:
                    problems.append(f"{source.name}:{node.lineno}: import réseau {root}")
                elif root != "sinmonto" and root not in sys.stdlib_module_names:
                    problems.append(f"{source.name}:{node.lineno}: import non-stdlib {root}")

    assert not problems, "\n".join(problems)
