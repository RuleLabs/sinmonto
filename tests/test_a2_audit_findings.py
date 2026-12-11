"""Findings de l'audit A2 (2026-12-05) hors A7 (tests/test_a7_unfreezable_context.py).

A8, A9, C6 et E3 sont corrigés ; ces tests montrent le comportement corrigé.
Mis à jour pour 0.2 : univers de valeurs fermé (un objet opaque est refusé),
export par sinmonto.codec, configuration par EngineConfig.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sinmonto import (
    ClockError,
    DecisionEngine,
    Effect,
    EngineAlreadyCompiledError,
    EngineConfig,
    EngineRuntimeError,
    Fact,
    Field,
    InMemoryContextStore,
    ManualClock,
    Rule,
    Signal,
    codec,
)

TS = Decimal("1")


def _nest(depth: int) -> list:
    root: list = []
    current = root
    for _ in range(depth):
        nxt: list = []
        current.append(nxt)
        current = nxt
    return root


def test_a8_fact_and_effect_payload_must_be_a_mapping() -> None:
    for bad in ([1, 2], (("a", 1),), "abc", 42, None):
        for build in (lambda v: Fact(uuid.uuid4(), "e1", "t", v, TS),
                      lambda v: Effect("E", v, "r")):
            try:
                build(bad)
            except TypeError as exc:
                assert "mapping" in str(exc)
            else:
                raise AssertionError(f"payload {bad!r} accepté")


def test_a8_any_mapping_is_still_accepted() -> None:
    from types import MappingProxyType
    source = Fact(uuid.uuid4(), "e1", "t", {"a": 1}, TS)
    for good in ({"a": 1}, MappingProxyType({"a": 1}), source.payload):
        assert dict(Fact(uuid.uuid4(), "e1", "t", good, TS).payload) == {"a": 1}
        assert dict(Effect("E", good, "r").payload) == {"a": 1}


def test_a9_second_compile_message_names_compile() -> None:
    engine = DecisionEngine()
    engine.compile()
    try:
        engine.compile()
    except EngineAlreadyCompiledError as exc:
        assert "compile()" in str(exc) and "add a rule" not in str(exc)
    else:
        raise AssertionError("EngineAlreadyCompiledError attendue")
    try:
        engine.add_rule(Rule("late"))
    except EngineAlreadyCompiledError as exc:
        assert "add a rule" in str(exc)
    else:
        raise AssertionError("EngineAlreadyCompiledError attendue")


def _levels(n: int) -> dict:
    """Payload d'exactement n niveaux de conteneurs, le dict du haut compris."""
    value: object = 1
    for _ in range(n - 1):
        value = [value]
    return {"v": value}


def _raises_too_deep(build) -> None:
    try:
        build()
    except ValueError as exc:
        assert "at most 100 levels" in str(exc), exc
    else:
        raise AssertionError("ValueError attendue au-delà de 100 niveaux")


def _at_stack_depth(frames: int, fn):
    if frames:
        return _at_stack_depth(frames - 1, fn)
    return fn()


def test_c6_payload_deeper_than_100_levels_raises_value_error() -> None:
    # Avant : RecursionError, à un seuil qui dépendait de la pile de
    # l'appelant. Après : borne fixe de 100 niveaux, ValueError.
    for stack in (0, 600):
        fact = _at_stack_depth(
            stack, lambda: Fact(uuid.uuid4(), "e1", "t", _levels(100), TS)
        )
        assert _at_stack_depth(stack, lambda: Effect("e", _levels(100), "r")).payload
        for n in (101, 5000):
            _raises_too_deep(lambda: _at_stack_depth(
                stack, lambda: Fact(uuid.uuid4(), "e1", "t", _levels(n), TS)))
            _raises_too_deep(lambda: _at_stack_depth(
                stack, lambda: Effect("e", _levels(n), "r")))
    # Une valeur acceptée s'encode et se relit sans erreur.
    assert codec.decode(codec.encode(fact.payload)) == _levels(100)


def test_c6_depth_counts_already_frozen_values() -> None:
    # Une valeur déjà gelée n'est pas reparcourue, mais sa hauteur compte :
    # on ne contourne pas la borne en imbriquant des payloads gelés.
    inner = Fact(uuid.uuid4(), "e1", "t", _levels(99), TS).payload
    Effect("e", {"x": inner}, "r")  # 1 + 99 = 100 niveaux
    _raises_too_deep(lambda: Effect("e", {"x": [inner]}, "r"))  # 101
    payload = Effect("e", {"x": 1}, "r").payload
    for _ in range(98):
        payload = Effect("e", {"x": payload}, "r").payload
    _raises_too_deep(lambda: Effect("e", {"x": [payload]}, "r"))


def test_c6_too_deep_context_is_a_traced_rule_error() -> None:
    # Les valeurs du contexte sont un dict : il compte pour un niveau.
    # _levels(n)["v"] a n - 1 niveaux : 1 + 99 = 100 passe, 1 + 100 non.
    store = InMemoryContextStore()
    engine = DecisionEngine(clock=ManualClock(TS), context_store=store)
    engine.add_rule(Rule("ok", action=lambda c, f: {"deep": _levels(100)["v"]}))
    engine.add_rule(Rule("too_deep", action=lambda c, f: {"x": _levels(101)["v"]}))
    engine.compile()
    decision = engine.evaluate(
        Signal(uuid.uuid4(), Fact(uuid.uuid4(), "e1", "t", {}, TS), "t", TS)
    )
    errors = [t.rule_id for t in decision.trace.rule_traces
              if t.outcome == "error"]
    assert errors == ["too_deep"], errors
    values = store.get_latest("e1").values
    assert "deep" in values and "x" not in values


def test_c6_opaque_leaf_is_refused_whatever_its_depth() -> None:
    # 0.1 copiait les objets opaques (et levait ValueError s'ils étaient trop
    # profonds pour être copiés). 0.2 : univers fermé, refus immédiat, sans
    # parcourir l'objet.
    class Node:
        def __init__(self, child=None):
            self.child = child

    chain = None
    for _ in range(5000):
        chain = Node(chain)
    for leaf in (Node(), chain):
        try:
            Fact(uuid.uuid4(), "e1", "t", {"chain": leaf}, TS)
        except TypeError as exc:
            assert "is not supported" in str(exc), exc
            assert "Fact.payload['chain']" in str(exc), exc
        else:
            raise AssertionError("TypeError attendue pour une feuille opaque")


class _FixedClock:
    def __init__(self, value):
        self.value = value

    def now(self):
        return self.value


def _engine(clock, store, policy="continue"):
    engine = DecisionEngine(clock=clock, context_store=store,
                            config=EngineConfig(rule_error_policy=policy))
    engine.add_rule(Rule("r", condition=Field("a") == 1, action=lambda c, f: {"x": 1}))
    engine.compile()
    return engine


def _signal(entity_id="e1"):
    return Signal(uuid.uuid4(), Fact(uuid.uuid4(), entity_id, "t", {"a": 1}, TS), "t", TS)


def test_e3_clock_must_return_a_finite_decimal() -> None:
    # Avant : la valeur de now() était recopiée telle quelle et ClockError
    # n'était jamais levée. Après : Decimal fini exigé, rien n'est enregistré.
    for bad in (1.5, 2, None, "1", True, Decimal("NaN"), Decimal("Infinity")):
        store = InMemoryContextStore()
        engine = _engine(_FixedClock(bad), store)
        try:
            engine.evaluate(_signal())
        except ClockError as exc:
            assert isinstance(exc, EngineRuntimeError)
            assert "finite Decimal" in str(exc), exc
        else:
            raise AssertionError(f"ClockError attendue pour now() = {bad!r}")
        assert store.get_latest("e1") is None


def test_e3_clock_going_backwards_raises_clock_error_and_saves_nothing() -> None:
    clock = ManualClock(Decimal("10"))
    store = InMemoryContextStore()
    engine = _engine(clock, store)
    engine.evaluate(_signal())
    engine.evaluate(_signal())  # même instant : permis
    assert store.get_latest("e1").version == 2
    clock.set(Decimal("5"))
    try:
        engine.evaluate(_signal())
    except ClockError as exc:
        assert "non-monotonic" in str(exc) and "'e1'" in str(exc), exc
    else:
        raise AssertionError("ClockError attendue quand l'horloge recule")
    latest = store.get_latest("e1")
    assert (latest.version, latest.timestamp) == (2, Decimal("10"))
    # La monotonie est par entité : une entité sans contexte part de zéro.
    engine.evaluate(_signal("e2"))
    assert store.get_latest("e2").timestamp == Decimal("5")
    clock.set(Decimal("11"))
    engine.evaluate(_signal())
    assert store.get_latest("e1").version == 3


def test_e3_clock_error_ignores_rule_error_policy() -> None:
    for policy in ("continue", "fail_fast", "fail_loud"):
        engine = _engine(_FixedClock(1.5), InMemoryContextStore(), policy)
        try:
            engine.evaluate(_signal())
        except ClockError:
            pass
        else:
            raise AssertionError(f"ClockError attendue avec {policy}")
