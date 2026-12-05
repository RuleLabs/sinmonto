"""Limites connues de 0.1.0 (G5) : chaque limite qui touche au contrat est
montrée par un test. B1 (DEC-2 c), B3 (DEC-4 b), C5, E1 (DEC-7 a), exclusion
de InMemoryFactStore de la garantie C1, normalisation A6 d'un __repr__
utilisateur. Ces tests figent le comportement documenté dans
docs/core-spec.md (section 8) et docs/production.md ; ils ne corrigent rien.
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from decimal import Decimal

from sinmonto import (
    DecisionEngine,
    Effect,
    Fact,
    Field,
    FrozenContext,
    InMemoryContextStore,
    InMemoryFactStore,
    Rule,
    RuleTrace,
    Signal,
)
from sinmonto._core import _EngineJSONEncoder

TS = Decimal("1")


def _nid() -> uuid.UUID:
    return uuid.uuid4()


def _signal(payload: dict, entity: str = "e1") -> Signal:
    return Signal(_nid(), Fact(_nid(), entity, "t", payload, TS), "t", TS)


def _derived(payload: dict, entity: str):
    def action(ctx, fact):
        return Signal(_nid(), Fact(_nid(), entity, "t", payload, TS), "t", TS)
    return action


def _recipe(decision) -> bool:
    return any(t.hop > 0 for t in decision.trace.rule_traces)


def test_b1_engine_duration_ms_is_always_zero() -> None:
    engine = DecisionEngine()
    engine.add_rule(Rule("hit", condition=Field("k") == 1, action=_derived({"k": 2}, "e1")))
    engine.add_rule(Rule("crash", condition=Field("k") == 2,
                         action=lambda ctx, f: 1 / 0))
    engine.compile()
    decision = engine.evaluate(_signal({"k": 1}))
    assert {t.hop for t in decision.trace.rule_traces} == {0, 1}
    assert decision.has_errors  # trace d'erreur comprise
    assert all(t.duration_ms == Decimal("0") for t in decision.trace.rule_traces)


def test_b3_cascade_recipe_with_and_without_cascade() -> None:
    store = InMemoryContextStore()
    engine = DecisionEngine(context_store=store)
    engine.add_rule(Rule("to_rule", condition=Field("go") == "rule",
                         action=_derived({"step": 1}, "e2")))
    engine.add_rule(Rule("to_nothing", condition=Field("go") == "nothing",
                         action=_derived({"unmatched": 1}, "e3")))
    engine.add_rule(Rule("step", condition=Field("step") == 1))
    engine.compile()

    # Cascade qui déclenche une règle à un hop > 0 : la recette la voit.
    assert _recipe(engine.evaluate(_signal({"go": "rule"}))) is True
    # Pas de cascade : la recette est fausse.
    assert _recipe(engine.evaluate(_signal({"go": "none"}))) is False
    # Signal dérivé qui ne déclenche aucune règle : la cascade a bien eu lieu
    # (contexte de e3 committé), mais la recette ne la voit pas.
    decision = engine.evaluate(_signal({"go": "nothing"}))
    assert _recipe(decision) is False
    assert store.get_latest("e3") is not None and store.get_latest("e3").version == 1
    # RuleTrace ne porte pas d'entity_id par hop.
    assert "entity_id" not in {f.name for f in dataclasses.fields(RuleTrace)}


def test_b3_context_version_is_final_root_version_after_cascade() -> None:
    engine = DecisionEngine()
    engine.add_rule(Rule("back", condition=Field("go") == 1, action=_derived({"go": 2}, "e1")))
    engine.compile()
    decision = engine.evaluate(_signal({"go": 1}))
    # Hop 0 puis hop 1 sur la même entité racine : deux commits.
    assert decision.context_version == 2
    assert decision.trace.context_version == 2


def test_c5_sets_are_not_json_serializable_and_tuples_become_lists() -> None:
    effect = Effect("x", {"t": (1, 2)}, "r")
    data = json.loads(json.dumps(dataclasses.asdict(effect), cls=_EngineJSONEncoder))
    assert data["payload"]["t"] == [1, 2]
    for value in ({1, 2}, frozenset({1})):
        try:
            json.dumps(dataclasses.asdict(Effect("x", {"s": value}, "r")),
                       cls=_EngineJSONEncoder)
        except TypeError:
            continue
        raise AssertionError(f"{type(value).__name__} ne devrait pas être sérialisé")


def test_e1_context_store_keeps_every_entity_without_eviction() -> None:
    store = InMemoryContextStore()
    for i in range(2000):
        store.save(FrozenContext(f"e{i}", 1, {"i": i}, (), TS))
    assert all(store.get_latest(f"e{i}").values["i"] == i for i in range(2000))


def test_e1_fact_store_evicts_oldest_at_max_facts() -> None:
    store = InMemoryFactStore(max_facts=2)
    ids = [_nid() for _ in range(3)]
    for fid in ids:
        store.append(Fact(fid, "e1", "t", {}, TS))
    assert store.get(ids[0]) is None
    assert [f.fact_id for f in store.query("e1")] == ids[1:]
    assert InMemoryFactStore()._order.maxlen == 100_000


def test_c1_fact_store_query_is_not_isolated_from_append() -> None:
    # Exclusion documentée de InMemoryFactStore de la garantie C1 : query()
    # ne prend aucun verrou partagé avec append(). Rendu déterministe ici par
    # un append() déclenché pendant l'itération de query().
    store = InMemoryFactStore()
    for _ in range(3):
        store.append(Fact(_nid(), "e1", "t", {}, TS))

    class AppendDuringQuery:
        def __gt__(self, other):  # appelé par `fact.timestamp < since`
            store.append(Fact(_nid(), "e1", "t", {}, TS))
            return False

    try:
        store.query("e1", since=AppendDuringQuery())
    except RuntimeError as exc:
        assert "mutated during iteration" in str(exc)
    else:
        raise AssertionError("query() devrait échouer si append() survient pendant l'itération")


def test_a6_custom_repr_address_pattern_is_normalized() -> None:
    class Custom:
        def __repr__(self) -> str:
            return f"<Custom object at {hex(id(self))}>"

    description = (Field("x") == Custom()).evaluate(None).description
    assert description == "x eq <Custom object at <adresse>>"
