"""Tests D1 : cascades multi-entité, isolation des contextes et bornage."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sinmonto._core import Effect, Fact, Signal
from sinmonto._dsl import Field, Rule
from sinmonto._engine import DecisionEngine


def _fact(entity_id: str, fact_type: str, payload: dict | None = None) -> Fact:
    return Fact(
        fact_id=uuid.uuid4(),
        entity_id=entity_id,
        fact_type=fact_type,
        _payload=payload or {},
        timestamp=Decimal("0"),
    )


def _signal(entity_id: str, fact_type: str, payload: dict | None = None) -> Signal:
    return Signal(
        signal_id=uuid.uuid4(),
        fact=_fact(entity_id, fact_type, payload),
        signal_type=fact_type,
        timestamp=Decimal("0"),
    )


def test_d1_chain_crosses_three_entities_in_three_hops() -> None:
    """Une chaîne A→B→C conserve les contextes et la causalité de chaque hop."""
    child_ids: dict[str, uuid.UUID] = {}

    def make_child(entity_id: str, fact_type: str) -> Signal:
        child = _fact(entity_id, fact_type)
        child_ids[entity_id] = child.fact_id
        return Signal(
            signal_id=uuid.uuid4(), fact=child, signal_type="derived",
            timestamp=Decimal("0"),
        )

    def chain(ctx, fact):
        if fact.fact_type == "root":
            return [{"a_only": True, "visits": ctx.get("visits", 0) + 1},
                    make_child("B", "middle")]
        if fact.fact_type == "middle":
            return [{"b_only": True, "visits": ctx.get("visits", 0) + 1},
                    make_child("C", "leaf")]
        if fact.fact_type == "leaf":
            return {"c_only": True, "visits": ctx.get("visits", 0) + 1}
        return None

    engine = DecisionEngine()
    engine.add_rule(Rule("entity_chain", condition=None, action=chain))
    engine.compile()
    root = _signal("A", "root")
    decision = engine.evaluate(root)

    assert decision.has_errors is False
    hops = [t.hop for t in decision.trace.rule_traces
            if t.rule_id == "entity_chain" and t.matched]
    assert hops == [0, 1, 2], hops

    frozen_a = engine._context_store.get_latest("A")
    frozen_b = engine._context_store.get_latest("B")
    frozen_c = engine._context_store.get_latest("C")
    assert frozen_a is not None and frozen_b is not None and frozen_c is not None
    assert frozen_a.values.get("a_only") is True
    assert "b_only" not in frozen_a.values and "c_only" not in frozen_a.values
    assert frozen_b.values.get("b_only") is True
    assert "a_only" not in frozen_b.values and "c_only" not in frozen_b.values
    assert frozen_c.values.get("c_only") is True
    assert "a_only" not in frozen_c.values and "b_only" not in frozen_c.values
    assert [frozen_a.values["visits"], frozen_b.values["visits"],
            frozen_c.values["visits"]] == [1, 1, 1]
    assert root.fact.fact_id in frozen_c.causality
    assert child_ids["B"] in frozen_c.causality


def test_d1_alternating_entities_do_not_leak_context() -> None:
    """A, B, A, B conserve chacun leur compteur sans partager de clés."""
    def count_for_entity(ctx, fact):
        marker = f"only_{fact.entity_id}"
        return {
            "count": ctx.get("count", 0) + 1,
            marker: fact.entity_id,
        }

    engine = DecisionEngine()
    engine.add_rule(Rule("per_entity_count", condition=None, action=count_for_entity))
    engine.compile()

    for entity_id in ("A", "B", "A", "B"):
        decision = engine.evaluate(_signal(entity_id, "tick"))
        assert decision.has_errors is False

    a = engine._context_store.get_latest("A")
    b = engine._context_store.get_latest("B")
    assert a is not None and b is not None
    assert a.values.get("count") == 2
    assert b.values.get("count") == 2
    assert a.values.get("only_A") == "A" and "only_B" not in a.values
    assert b.values.get("only_B") == "B" and "only_A" not in b.values


def test_d1_cross_entity_cycle_stops_at_max_depth_with_trace() -> None:
    """Une boucle A↔B respecte max_derived_depth et expose l'erreur dans la trace."""
    def cycle(ctx, fact):
        target = "B" if fact.entity_id == "A" else "A"
        child = _fact(target, "cycle", {"cycle": True})
        derived = Signal(
            signal_id=uuid.uuid4(), fact=child, signal_type="derived",
            timestamp=Decimal("0"),
        )
        return [Effect("visited", {"entity": fact.entity_id}, "cycle"), derived]

    engine = DecisionEngine()
    engine._config["max_derived_depth"] = 2
    engine.add_rule(Rule("cycle", condition=Field("cycle") == True, action=cycle))
    engine.compile()

    decision = engine.evaluate(_signal("A", "cycle", {"cycle": True}))

    assert decision.has_errors is True
    assert len(decision.effects) == 3
    cycle_hops = [t.hop for t in decision.trace.rule_traces if t.rule_id == "cycle"]
    assert cycle_hops == [0, 1, 2], cycle_hops
    limit_traces = [t for t in decision.trace.rule_traces
                    if t.rule_id == "__max_derived_depth__"]
    assert len(limit_traces) == 1
    assert limit_traces[0].hop == 2
    assert limit_traces[0].matched is False
    assert "max_derived_depth (2)" in limit_traces[0].condition_tree.description
