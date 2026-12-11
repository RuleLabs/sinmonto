"""Limites connues de 0.1.0 (G5) et leur résolution en 0.2.

En 0.1.0, chaque limite qui touchait au contrat était montrée par un test :
B1 (DEC-2 c), B3 (DEC-4 b), C5, E1 (DEC-7 a), exclusion de InMemoryFactStore
de la garantie C1, normalisation A6 d'un __repr__ utilisateur. En 0.2, aucune
limite n'est laissée documentée : chacune est résolue, et ces tests montrent
la résolution. Les deux comportements de E1 (rétention) ne sont pas des
limites mais des définitions, et restent figés ici.
"""

from __future__ import annotations

import dataclasses
import threading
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
    InvalidConditionError,
    Rule,
    RuleTrace,
    Signal,
    codec,
)

TS = Decimal("1")


def _nid() -> uuid.UUID:
    return uuid.uuid4()


def _signal(payload: dict, entity: str = "e1") -> Signal:
    return Signal(_nid(), Fact(_nid(), entity, "t", payload, TS), "t", TS)


def _derived(payload: dict, entity: str):
    def action(ctx, fact):
        return Signal(_nid(), Fact(_nid(), entity, "t", payload, TS), "t", TS)
    return action


def test_b1_rule_trace_has_no_duration_field() -> None:
    # 0.1 : duration_ms valait toujours 0. 0.2 : le champ est retiré (une
    # durée mesurée casserait le déterminisme des traces).
    assert "duration_ms" not in {f.name for f in dataclasses.fields(RuleTrace)}


def test_b3_every_signal_of_the_cascade_is_in_the_hops() -> None:
    store = InMemoryContextStore()
    engine = DecisionEngine(context_store=store)
    engine.add_rule(Rule("to_nothing", condition=Field("go") == "nothing",
                         action=_derived({"unmatched": 1}, "e3")))
    engine.compile()
    decision = engine.evaluate(_signal({"go": "nothing"}))
    # Le signal dérivé ne déclenche aucune règle, mais il figure dans hops.
    assert [(h.entity_id, h.depth, h.status) for h in decision.trace.hops] == [
        ("e1", 0, "evaluated"), ("e3", 1, "evaluated")]
    assert store.get_latest("e3").version == 1
    assert decision.trace.hops[1].context_version == 1
    assert "entity_id" in {f.name for f in dataclasses.fields(RuleTrace)}


def test_b3_one_new_version_per_entity_per_evaluation() -> None:
    engine = DecisionEngine()
    engine.add_rule(Rule("back", condition=Field("go") == 1, action=_derived({"go": 2}, "e1")))
    engine.compile()
    decision = engine.evaluate(_signal({"go": 1}))
    # Hop 0 puis hop 1 sur la même entité racine : une seule nouvelle version.
    assert decision.context_version == 1
    assert decision.trace.context_version == 1
    assert [h.context_version for h in decision.trace.hops] == [1, 1]


def test_c5_sets_and_tuples_survive_encoding() -> None:
    effect = Effect("x", {"t": (1, 2), "s": {1, 2}, "f": frozenset({1}), "l": [1]}, "r")
    back = codec.decode(codec.encode(effect.payload))
    assert back == {"t": (1, 2), "s": {1, 2}, "f": frozenset({1}), "l": [1]}
    assert [type(back[k]).__name__ for k in "tsfl"] == ["tuple", "set", "frozenset", "list"]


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


def test_c1_fact_store_query_is_isolated_from_append() -> None:
    # 0.1 : query() ne prenait aucun verrou ; un append() pendant l'itération
    # faisait échouer query(). 0.2 : toutes les opérations prennent le verrou
    # du store, et les bornes sont des nombres exacts (plus d'objet arbitraire
    # appelé pendant l'itération).
    store = InMemoryFactStore(max_facts=500)
    errors: list = []
    stop = threading.Event()

    def writer() -> None:
        while not stop.is_set():
            store.append(Fact(_nid(), "e1", "t", {}, TS))

    def reader() -> None:
        try:
            for _ in range(300):
                facts = store.query("e1", since=0)
                assert all(f.entity_id == "e1" for f in facts)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
    for t in threads:
        t.start()
    threads[1].join(timeout=30)
    stop.set()
    threads[0].join(timeout=30)
    assert errors == []

    class NotANumber:
        def __gt__(self, other):
            raise AssertionError("jamais appelé")

    try:
        store.query("e1", since=NotANumber())
    except TypeError:
        pass
    else:
        raise AssertionError("une borne non numérique doit être refusée")


def test_a6_custom_object_reference_is_refused() -> None:
    # 0.1 normalisait l'adresse d'un __repr__ utilisateur. 0.2 : un objet hors
    # de l'univers des valeurs est refusé, sa description n'existe pas.
    class Custom:
        def __repr__(self) -> str:
            return f"<Custom object at {hex(id(self))}>"

    try:
        Field("x") == Custom()
    except InvalidConditionError:
        pass
    else:
        raise AssertionError("une référence hors univers doit être refusée")
