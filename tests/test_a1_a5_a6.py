"""Tests A1, A5 et A6 du Release Gate 0.1.0."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path

from sinmonto._core import Effect, Fact, Signal
from sinmonto._dsl import CompositeCondition, Field, Rule
from sinmonto._engine import DecisionEngine
from sinmonto._exceptions import InvalidConditionError

_ROOT = Path(__file__).resolve().parents[1]


def _assert_invalid_not(children) -> None:
    try:
        CompositeCondition("not", children)
    except InvalidConditionError:
        return
    raise AssertionError("NOT doit exiger exactement un enfant")


def test_a1_not_requires_exactly_one_child() -> None:
    _assert_invalid_not(())
    _assert_invalid_not((Field("a") == 1, Field("b") == 2))

    condition = CompositeCondition("not", (Field("missing") == 1,))
    trace = condition.evaluate(None)
    assert trace.result is True
    assert len(trace.children) == 1


def _signal(payload: dict) -> Signal:
    fact = Fact(
        fact_id=uuid.UUID(int=101),
        entity_id="a5-entity",
        fact_type="event",
        _payload=payload,
        timestamp=Decimal("1"),
    )
    return Signal(
        signal_id=uuid.UUID(int=102),
        fact=fact,
        signal_type="event",
        timestamp=Decimal("1"),
    )


def _decision_for_kind(kind: str, payload: dict):
    condition = CompositeCondition(kind, (Field("a") == 1,))
    engine = DecisionEngine()
    engine.add_rule(
        Rule(
            "a5-rule",
            condition=condition,
            action=lambda ctx, fact: Effect(
                "matched", {"seen": True}, "a5-rule"
            ),
        )
    )
    engine.compile()
    decision = engine.evaluate(_signal(payload))
    return decision, condition


def test_a5_kind_is_normalized_and_indexed_consistently() -> None:
    for payload in ({"a": 1}, {}):
        lower, lower_condition = _decision_for_kind("not", payload)
        upper, upper_condition = _decision_for_kind("NOT", payload)
        assert upper_condition.kind == "not"
        assert lower.effects == upper.effects
        assert lower.trace.evaluation_order == upper.trace.evaluation_order
        lower_trees = [t.condition_tree for t in lower.trace.rule_traces]
        upper_trees = [t.condition_tree for t in upper.trace.rule_traces]
        assert lower_trees == upper_trees
        assert lower_condition.evaluate(_signal(payload).fact).result == (
            upper_condition.evaluate(_signal(payload).fact).result
        )


def _descriptions_for_seeds(code: str) -> list[str]:
    descriptions = []
    for seed in ("0", "1", "12345"):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=_ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        descriptions.append(result.stdout.strip())
    return descriptions


def test_a6_set_in_values_description_is_hash_seed_independent() -> None:
    code = (
        "from sinmonto import Field; "
        "print(Field('tag').in_({'amber', 'blue', 'cyan', 'gold', "
        "'indigo', 'violet'}).evaluate(None).description)"
    )
    descriptions = _descriptions_for_seeds(code)
    assert len(set(descriptions)) == 1, descriptions


def test_a6_opaque_reference_has_no_memory_address() -> None:
    code = (
        "from sinmonto import Field; "
        "Opaque = type('Opaque', (), {}); "
        "print((Field('value') == Opaque()).evaluate(None).description)"
    )
    descriptions = _descriptions_for_seeds(code)
    assert len(set(descriptions)) == 1, descriptions
    assert "0x" not in descriptions[0]
    assert "Opaque" in descriptions[0]


def test_a6_set_equality_description_is_hash_seed_independent() -> None:
    code = (
        "from sinmonto import Field; "
        "print((Field('tags') == {'amber', 'blue', 'cyan', 'gold', "
        "'indigo', 'violet'}).evaluate(None).description)"
    )
    descriptions = _descriptions_for_seeds(code)
    assert len(set(descriptions)) == 1, descriptions


def test_a6_nested_set_in_in_tuple_is_hash_seed_independent() -> None:
    code = (
        "from sinmonto import Field; "
        "print(Field('tags').in_(({'amber', 'blue', 'cyan', 'gold', "
        "'indigo', 'violet'},)).evaluate(None).description)"
    )
    descriptions = _descriptions_for_seeds(code)
    assert len(set(descriptions)) == 1, descriptions
