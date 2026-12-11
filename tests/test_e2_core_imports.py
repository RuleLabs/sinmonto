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


_OFFLINE_SCRIPT = r'''
import sys
sys.path.insert(0, sys.argv[1])

FORBIDDEN = ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn",
             "os.posix_spawn", "urllib.", "http.", "ftplib.", "smtplib.", "webbrowser.")
armed = [False]
seen = []

def hook(event, args):
    if event.startswith(FORBIDDEN):
        seen.append(event)
        raise RuntimeError("forbidden event: " + event)
    if armed[0] and event == "open":
        path, mode = args[0], args[1]
        if mode is not None and any(c in str(mode) for c in "wax+"):
            seen.append("open for writing: %r" % (path,))
            raise RuntimeError("forbidden write: %r" % (path,))

sys.addaudithook(hook)

import uuid
from decimal import Decimal
from sinmonto import (DecisionEngine, Effect, Fact, FactSchema, Field, Rule,
                      Signal, codec)
import sinmonto
assert sinmonto.__file__.startswith(sys.argv[1]), sinmonto.__file__

armed[0] = True
engine = DecisionEngine(schemas=[FactSchema("t", required={"x": "number"})])
engine.add_rule(Rule("r", on="t", condition=Field("x") > 1,
                     action=lambda c, f: [Effect("E", {"x": f.payload["x"]}, "r"),
                                          {"n": c.get("n", 0) + 1}]))
engine.compile()
fact = Fact(uuid.UUID(int=1), "e", "t", {"x": 5}, Decimal(0))
decision = engine.evaluate(Signal(uuid.UUID(int=2), fact, "t", Decimal(0)))
assert [e.effect_type for e in decision.effects] == ["E"]
assert codec.decode(codec.encode(decision.effects[0].payload)) == {"x": 5}
engine.analysis()
assert not seen, seen
print("offline ok")
'''


def test_e2_core_runs_without_network_processes_or_file_writes() -> None:
    """Contrôle dynamique (0.2) : un hook d'audit refuse toute ouverture de
    socket, tout processus et toute écriture de fichier ; le cœur importe,
    compile, évalue et encode sans en déclencher aucun."""
    import subprocess as sp

    completed = sp.run(
        [sys.executable, "-I", "-B", "-c", _OFFLINE_SCRIPT, str(_ROOT)],
        cwd=_ROOT, capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert completed.stdout.strip() == "offline ok"
