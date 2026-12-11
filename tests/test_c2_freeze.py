"""Tests C2 à C5 du Release Gate 0.1.0 : gel profond et sérialisation.

Un test par chemin de mutation (gate v4, C2 à C4) : toute mutation à travers
`FrozenContext.values`, `Fact.payload`, `Effect.payload` ou
`ConditionTrace.actual_value` lève TypeError, et la valeur stockée reste
intacte. Voir release-gates/0.1.0.md (C2, C3, C4, C5).

0.2 : univers de valeurs fermé (un objet opaque est refusé au lieu d'être
copié) ; l'export passe par sinmonto.codec, format canonique et fidèle.
"""

from __future__ import annotations

import copy
import dataclasses
import pickle
import uuid
from decimal import Decimal

from sinmonto import DecisionEngine, Effect, Fact, Field, ManualClock, Rule, Signal, codec
from sinmonto._context import FrozenContext

TS = Decimal("1")
_n = [0]


def _nid() -> uuid.UUID:
    _n[0] += 1
    return uuid.UUID(int=_n[0])


def _raises_type_error(fn) -> bool:
    try:
        fn()
    except TypeError:
        return True
    return False


def _engine_with(action, condition=None) -> DecisionEngine:
    engine = DecisionEngine(clock=ManualClock(TS))
    engine.add_rule(Rule("r", condition=condition or Field("k") != None, action=action))  # noqa: E711
    engine.compile()
    return engine


def _signal(payload: dict, entity: str = "e1") -> Signal:
    fact = Fact(_nid(), entity, "t", payload, TS)
    return Signal(_nid(), fact, "t", TS)


# --- C2 : FrozenContext.values -------------------------------------------

def test_c2_values_nested_mutation_raises() -> None:
    engine = _engine_with(lambda ctx, f: {"liste": [1, 2], "d": {"a": [1]}})
    engine.evaluate(_signal({"k": 1}))
    values = engine._context_store.get_latest("e1").values
    assert _raises_type_error(lambda: values["liste"].append(9))
    assert _raises_type_error(lambda: values["d"]["a"].append(9))

    def write_top_level() -> None:
        values["x"] = 1

    assert _raises_type_error(write_top_level)
    assert list(values["liste"]) == [1, 2] and list(values["d"]["a"]) == [1]
    assert "x" not in values


def test_c2_manual_frozencontext_is_isolated() -> None:
    caller_dict = {"a": [1]}
    frozen = FrozenContext("e", 1, caller_dict, (), TS)
    caller_dict["a"].append(2)
    caller_dict["z"] = 1
    assert list(frozen.values["a"]) == [1] and "z" not in frozen.values
    assert _raises_type_error(lambda: frozen.values["a"].append(3))


def test_c2_types_and_equality_preserved() -> None:
    engine = _engine_with(lambda ctx, f: {"liste": [1, 2], "d": {"a": [1]}, "t": (1, 2)})
    engine.evaluate(_signal({"k": 1}))
    values = engine._context_store.get_latest("e1").values
    assert isinstance(values["liste"], list) and values["liste"] == [1, 2]
    assert isinstance(values["d"], dict) and values["d"] == {"a": [1]}
    assert values["t"] == (1, 2)


def test_c2_thaw_restores_types_across_hops() -> None:
    seen: dict = {}

    def seed(ctx, f):
        return {"liste": [1, 2], "t": (1, [2, 3]), "s": {1, 2}, "fs": frozenset({3}),
                "d": {"a": [1]}}

    def grab(ctx, f):
        seen["types"] = {k: type(ctx.get(k)).__name__ for k in ("liste", "t", "s", "fs", "d")}
        seen["in_tuple"] = type(ctx.get("t")[1]).__name__
        ctx.get("liste").append(3)
        ctx.get("d")["a"].append(2)
        return {"liste": ctx.get("liste")}

    engine = DecisionEngine(clock=ManualClock(TS))
    engine.add_rule(Rule("seed", priority=10, condition=Field("go") == 1, action=seed))
    engine.add_rule(Rule("grab", priority=5, condition=Field("go") == 2, action=grab))
    engine.compile()
    engine.evaluate(_signal({"go": 1}, "u"))
    before = engine._context_store.get_latest("u")
    engine.evaluate(_signal({"go": 2}, "u"))
    after = engine._context_store.get_latest("u")
    assert seen["types"] == {"liste": "list", "t": "tuple", "s": "set",
                             "fs": "frozenset", "d": "dict"}
    assert seen["in_tuple"] == "list"
    assert list(after.values["liste"]) == [1, 2, 3] and dict(after.values["d"]) == {"a": [1, 2]}
    # le contexte précédent n'a pas été touché par la mutation du hop suivant
    assert list(before.values["liste"]) == [1, 2] and dict(before.values["d"]) == {"a": [1]}


# --- C3 : Fact.payload, Effect.payload -----------------------------------

def test_c3_fact_payload_nested_mutation_raises() -> None:
    fact = Fact(_nid(), "e", "t", {"k": [1, 2], "d": {"x": [1]}}, TS)
    assert _raises_type_error(lambda: fact.payload["k"].append(9))
    assert _raises_type_error(lambda: fact.payload["d"]["x"].append(9))

    def write_top_level() -> None:
        fact.payload["z"] = 1

    assert _raises_type_error(write_top_level)
    assert fact.payload["k"] == [1, 2] and fact.payload["d"] == {"x": [1]}
    assert "z" not in fact.payload


def test_c3_effect_payload_nested_mutation_raises() -> None:
    effect = Effect("t", {"k": [1]}, "r")
    assert _raises_type_error(lambda: effect.payload["k"].append(7))
    assert effect.payload["k"] == [1]


def test_c3_input_payload_stays_a_free_dict() -> None:
    # décision 9 : le payload de l'appelant reste un dict libre, copié à la
    # construction ; le Fact ne partage rien avec lui.
    source = {"k": [1, 2]}
    fact = Fact(_nid(), "e", "t", source, TS)
    source["k"].append(3)
    source["autre"] = True
    assert fact.payload["k"] == [1, 2] and "autre" not in fact.payload
    assert source["k"] == [1, 2, 3]


def test_c2_opaque_leaf_is_refused() -> None:
    class Opaque:
        def __init__(self) -> None:
            self.v = [1]

    try:
        Fact(_nid(), "e", "t", {"o": Opaque()}, TS)
    except TypeError as exc:
        assert "is not supported" in str(exc)
    else:
        raise AssertionError("un objet opaque doit être refusé (univers fermé)")


def test_c2_cyclic_structure_error() -> None:
    cyc: list = []
    cyc.append(cyc)
    try:
        Fact(_nid(), "e", "t", {"c": cyc}, TS)
    except ValueError:
        return
    raise AssertionError("une structure cyclique doit lever ValueError")


# --- C4 : ConditionTrace.actual_value ------------------------------------

def test_c4_actual_value_mutation_raises() -> None:
    engine = _engine_with(lambda ctx, f: [])
    signal = _signal({"k": [1, 2]})
    decision = engine.evaluate(signal)
    actual = decision.trace.rule_traces[0].condition_tree.actual_value
    assert _raises_type_error(lambda: actual.append(555))
    assert engine._fact_store.get(signal.fact.fact_id).payload["k"] == [1, 2]


# --- C2/C5 : copie, pickle, sérialisation --------------------------------

def test_c2_pickle_roundtrip() -> None:
    effect = Effect("t", {"a": [1, {"b": [2]}]}, "r")
    fact = Fact(_nid(), "e", "t", {"a": [1, {"b": [2]}]}, TS)
    assert pickle.loads(pickle.dumps(effect)) == effect
    assert copy.deepcopy(effect) == effect
    assert pickle.loads(pickle.dumps(fact)).payload == fact.payload


def test_c5_codec_roundtrip_of_payloads_and_contexts() -> None:
    payload = {"a": [1, {"b": [2, Decimal("1.5")]}], "u": uuid.UUID(int=7)}
    engine = _engine_with(lambda ctx, f: [Effect("hit", payload, "r"), {"n": [1, 2]}])
    decision = engine.evaluate(_signal({"k": 1}))
    context = engine._context_store.get_latest("e1")
    effect = decision.effects[0]
    for value in (effect.payload, context.values, context.causality, payload):
        text = codec.encode(value)
        assert codec.encode(codec.decode(text)) == text
        assert codec.decode(text) == value
    text = codec.encode(effect.payload)
    assert '{"t":"decimal","v":"1.5"}' in text
    assert '{"t":"uuid","v":"00000000-0000-0000-0000-000000000007"}' in text
    # asdict reste utilisable : les conteneurs gelés se reconstruisent.
    assert dataclasses.asdict(effect)["payload"] == payload


# --- Ensemble gelé réutilisé comme clé ou élément (trouvé pendant la 0.2) -----
#
# Un ensemble d'un payload est gelé en ensemble immuable, donc hachable : une
# règle peut s'en servir comme clé de mapping ou comme élément d'un ensemble.
# Avant la correction, il gardait sa nature d'ensemble à cette place : le
# dégel du contexte, à l'évaluation suivante, levait un TypeError brut
# (« unhashable type: 'set' ») et decode() refusait son encodage. L'entité
# restait bloquée. Il devient désormais un frozenset (seul ensemble hachable).

_REUSES = {
    "mapping key": lambda s: {s: 1},
    "set element": lambda s: {s},
    "frozenset element": lambda s: frozenset({s}),
    "inside a tuple in a set": lambda s: {(1, s)},
    "inside a tuple used as a key": lambda s: {(1, s): 2},
}


def test_frozen_set_reused_as_key_or_element_becomes_a_frozenset() -> None:
    frozen = Fact(_nid(), "e", "t", {"s": {1, 2}}, TS).payload["s"]
    assert isinstance(frozen, frozenset) and type(frozen) is not frozenset
    for name, make in _REUSES.items():
        value = make(frozen)
        text = codec.encode(value)
        assert '"t":"set","v":[1,2]' not in text, name
        assert '{"t":"frozenset","v":[1,2]}' in text, name
        back = codec.decode(text)
        assert codec.encode(back) == text, name
        assert back == value, name


def test_frozen_set_reused_as_key_or_element_survives_the_next_evaluation() -> None:
    for name, make in _REUSES.items():
        engine = _engine_with(lambda ctx, f, make=make: {"v": make(f.payload["k"])})
        for i in (1, 2, 3):
            decision = engine.evaluate(_signal({"k": {"a", "b"}}))
            assert not decision.has_errors, (name, i)
            assert decision.context_version == i, (name, i)
        context = engine._context_store.get_latest("e1")
        assert codec.decode(codec.encode(context.values)) == context.values, name


def test_a_set_where_a_hashable_value_is_required_is_still_refused() -> None:
    # Un set Python ordinaire, même rendu hachable par une sous-classe, reste
    # refusé comme clé ou élément : seul un ensemble gelé devient frozenset.
    class HashableSet(set):
        __hash__ = object.__hash__

    try:
        codec.encode({HashableSet({1}): 1})
    except TypeError as exc:
        assert "used as a set element or a key" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a set used as a key must be refused")

    # Un mapping ou une liste gelés comme clé (un Mapping quelconque peut en
    # produire) : refusés, avec un message qui ne nomme aucun type privé.
    from collections.abc import Mapping

    class Pairs(Mapping):
        def __init__(self, key):
            self._key = key

        def __getitem__(self, key):
            return 1

        def __iter__(self):
            return iter([self._key])

        def __len__(self):
            return 1

    frozen = Fact(_nid(), "e", "t", {"m": {"a": 1}, "l": [1]}, TS).payload
    for key, kind in ((frozen["m"], "mapping"), (frozen["l"], "list")):
        try:
            codec.encode(Pairs(key))
        except TypeError as exc:
            assert f"unhashable {kind} used as a set element or a key" in str(exc), exc
            assert "_Frozen" not in str(exc)
        else:  # pragma: no cover
            raise AssertionError("an unhashable key must be refused")
