"""Test G9 : les textes que le paquet montre à l'utilisateur sont en anglais.

Messages d'exception, libellés de trace produits par le moteur et docstrings
des noms publics (décision de Clarel, 2026-12-05 : produit international).
Les commentaires et docstrings internes ne sont pas visés.
"""

from __future__ import annotations

import ast
import inspect
import re
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import sinmonto
from sinmonto import (
    DecisionEngine,
    EngineAlreadyCompiledError,
    EngineNotCompiledError,
    Fact,
    FieldCondition,
    InvalidConditionError,
    ManualClock,
    Rule,
    Signal,
)

_FRENCH = re.compile(r"[éèêëàâùûçôîïœ]")
_PACKAGE = Path(sinmonto.__file__).resolve().parent


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def test_g9_runtime_strings_have_no_french() -> None:
    """Aucune chaîne exécutée (hors docstrings et commentaires) n'est en français."""
    problems: list[str] = []
    for source in sorted(_PACKAGE.glob("*.py")):
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        docs = _docstring_ids(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in docs and _FRENCH.search(node.value)):
                problems.append(f"{source.name}:{node.lineno}: {node.value[:60]!r}")
    assert not problems, problems


def test_g9_public_docstrings_have_no_french() -> None:
    from sinmonto import _values, codec

    objects = [sinmonto] + [getattr(sinmonto, name) for name in sinmonto.__all__]
    objects += [_values._FrozenMap, _values._FrozenList, _values._FrozenSet]
    objects += [getattr(codec, name) for name in codec.__all__]
    problems: list[str] = []
    for obj in objects:
        if not (inspect.ismodule(obj) or inspect.isclass(obj) or inspect.isfunction(obj)):
            continue
        own = obj.__dict__.get("__doc__") if inspect.isclass(obj) else obj.__doc__
        if own and _FRENCH.search(own):
            problems.append(getattr(obj, "__name__", repr(obj)))
        if inspect.isclass(obj):
            for name, member in vars(obj).items():
                if name.startswith("_") and name not in ("__init__", "__call__"):
                    continue
                func = member.fget if isinstance(member, property) else getattr(member, "__func__", member)
                doc = getattr(func, "__doc__", None) if callable(func) or isinstance(member, property) else None
                if doc and getattr(func, "__module__", "").startswith("sinmonto") and _FRENCH.search(doc):
                    problems.append(f"{obj.__name__}.{name}")
    assert not problems, problems


def test_g9_messages_and_trace_labels_are_english() -> None:
    fact = Fact(fact_id=uuid4(), entity_id="e", fact_type="t",
                _payload={"x": 1}, timestamp=Decimal("1"))

    def signal() -> Signal:
        return Signal(signal_id=uuid4(), fact=fact, signal_type="s",
                      timestamp=Decimal("1"))

    engine = DecisionEngine(clock=ManualClock(Decimal("1")))
    engine.add_rule(Rule("always"))
    try:
        engine.evaluate(signal())
    except EngineNotCompiledError as exc:
        assert str(exc) == "evaluate() called before compile().", exc
    else:
        raise AssertionError("EngineNotCompiledError expected")
    engine.compile()
    decision = engine.evaluate(signal())
    labels = [t.condition_tree.description for t in decision.trace.rule_traces]
    assert labels == ["(no condition: always true)"], labels
    try:
        engine.add_rule(Rule("late"))
    except EngineAlreadyCompiledError as exc:
        assert str(exc) == "Cannot add a rule after compile().", exc
    else:
        raise AssertionError("EngineAlreadyCompiledError expected")
    try:
        FieldCondition("x", "gtt", 1)
    except InvalidConditionError as exc:
        assert str(exc).startswith("Unknown FieldCondition operator: 'gtt'"), exc
    else:
        raise AssertionError("InvalidConditionError expected")
