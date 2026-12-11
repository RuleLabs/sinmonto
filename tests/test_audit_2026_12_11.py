"""Audit mathématique du 2026-12-11 : les sondes P1 à P12 du cœur, rejouées
sur 0.2. Chaque test reprend le cas de la sonde (sinmonto-internal,
research/audit-math-2026-12-11/sondes/probe_core.py) et vérifie la
résolution ; la sonde d'algèbre (commutativité) est couverte par les tests
de propriétés (test_p1_logic_properties.py)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from sinmonto import (
    CompositeCondition,
    DecisionEngine,
    Effect,
    EngineConfigurationError,
    Fact,
    Field,
    InMemoryFactStore,
    InvalidConditionError,
    Rule,
    Signal,
    Truth,
)

T, F, U = Truth.TRUE, Truth.FALSE, Truth.UNKNOWN


def fact(payload, eid="e"):
    return Fact(fact_id=uuid4(), entity_id=eid, fact_type="t", _payload=payload,
                timestamp=Decimal(0))


def ev(condition, payload):
    return condition.evaluate(fact(payload)).truth


def signal(payload):
    return Signal(signal_id=uuid4(), fact=fact(payload), signal_type="s", timestamp=Decimal(0))


def _raises(exc_type, fn):
    try:
        fn()
    except exc_type as exc:
        return exc
    raise AssertionError(f"{exc_type.__name__} attendue")


def test_p1_operators_are_dual_and_ne_is_not_eq() -> None:
    # 0.1 : x > 100 et x <= 100 étaient tous deux faux ; x != 5 et ~(x == 5)
    # différaient sur un champ absent.
    for payload in ({}, {"x": "5000"}, {"x": float("nan")}, {"x": None}):
        gt, le = ev(Field("x") > 100, payload), ev(Field("x") <= 100, payload)
        assert gt is U and le is U, payload
        assert ev(~(Field("x") > 100), payload) is U
        assert ev(Field("x") != 5, payload) is ev(~(Field("x") == 5), payload)
    for value in (5, 6, -1, Decimal("100"), 100.5):
        payload = {"x": value}
        assert ev(Field("x") > 100, payload) is ~ev(Field("x") <= 100, payload)
        assert ev(Field("x") != 5, payload) is ~ev(Field("x") == 5, payload)


def test_p2_decimal_nan_is_unknown_like_float_nan() -> None:
    # 0.1 : decimal.InvalidOperation sortait de la condition (erreur de règle)
    # pour un NaN décimal, alors que le NaN float donnait faux.
    for nan in (Decimal("NaN"), Decimal("sNaN"), float("nan")):
        for cond in (Field("x") > 1, Field("x") <= Decimal(2), Field("x") == 1,
                     Field("x") >= float("inf")):
            trace = (cond).evaluate(fact({"x": nan}))
            assert trace.truth is U, (nan, cond)


def test_p3_cross_type_equalities_are_defined() -> None:
    assert ev(Field("x") == 1, {"x": True}) is F
    assert ev(Field("x").in_([1]), {"x": True}) is F
    assert ev(Field("x") == 0.1, {"x": Decimal("0.1")}) is F
    assert ev(Field("x") > 1.1, {"x": Decimal("1.1")}) is F
    assert ev(Field("x") < 1.1, {"x": Decimal("1.1")}) is T  # le float 1.1 dépasse 11/10


def test_p4_in_refuses_a_string() -> None:
    exc = _raises(InvalidConditionError, lambda: Field("tool").in_("shell"))
    assert "list, tuple, set or frozenset" in str(exc)
    assert ev(Field("tool").in_(["shell"]), {"tool": "shell"}) is T
    assert ev(Field("tool").in_(["shell"]), {"tool": "h"}) is F


def test_p5_empty_and_under_or_is_always_a_candidate() -> None:
    engine = DecisionEngine()
    cond = (Field("a") == 1) | CompositeCondition("and", ())
    assert ev(cond, {}) is T
    engine.add_rule(Rule("r", condition=cond, action=lambda c, f: Effect("HIT", {}, "r")))
    engine.compile()
    decision = engine.evaluate(signal({"b": 1}))
    assert [e.effect_type for e in decision.effects] == ["HIT"]
    assert decision.trace.evaluation_order == ("r",)


def test_p6_priorities_are_exact_ints() -> None:
    for bad in ("2", float("nan"), True, 1.0, None):
        engine = DecisionEngine()
        engine.add_rule(Rule("ok", priority=1))
        _raises(EngineConfigurationError, lambda: Rule("bad", priority=bad))
    for prios, expected in (((1, 3, 2), ("p3", "p2", "p1")), ((2, 3, 1), ("p3", "p2", "p1"))):
        engine = DecisionEngine()
        for p in prios:
            engine.add_rule(Rule(f"p{p}", priority=p))
        engine.compile()
        assert engine.evaluate(signal({})).trace.evaluation_order == expected


def test_p7_hostile_objects_cannot_enter_the_universe() -> None:
    class Weird:
        def __eq__(self, other):
            raise RuntimeError("boom")

        def __hash__(self):
            return 0

    class NoBool:
        def __eq__(self, other):
            return self

        def __bool__(self):
            raise ValueError("no bool")

    for value in (Weird(), NoBool()):
        _raises(TypeError, lambda: fact({"x": value}))
        _raises(InvalidConditionError, lambda: Field("x") == value)


def test_p8_unknown_is_visible_in_the_decision() -> None:
    engine = DecisionEngine()
    engine.add_rule(Rule("g", condition=Field("x") > 1, action=lambda c, f: Effect("DENY", {}, "g")))
    engine.compile()
    for value in (Decimal("NaN"), "abc", float("nan")):
        decision = engine.evaluate(signal({"x": value}))
        assert decision.effects == () and decision.has_errors is False
        assert decision.has_unknowns is True
        assert decision.unknown_rules[0].rule_id == "g"


def test_p9_not_rule_on_a_timer_signal_is_unknown() -> None:
    engine = DecisionEngine()
    engine.add_rule(Rule("n", condition=~(Field("vip") == True),  # noqa: E712
                         action=lambda c, f: Effect("HIT", {}, "n")))
    engine.compile()
    decision = engine.evaluate(Signal(signal_id=uuid4(), fact=None, signal_type="timer",
                                      timestamp=Decimal(0), entity_id="e"))
    assert decision.effects == ()
    assert [t.rule_id for t in decision.unknown_rules] == ["n"]


def test_p10_fact_timestamps_are_finite_decimals() -> None:
    for bad in (Decimal("NaN"), Decimal("Infinity"), 1.5, 1, "0"):
        _raises((TypeError, ValueError), lambda: Fact(uuid4(), "e", "t", {}, bad))
    store = InMemoryFactStore()
    store.append(fact({}))
    assert len(store.query("e", since=Decimal(0))) == 1


def test_p11_negative_zero_is_equal_and_kept_exactly() -> None:
    trace = (Field("x") == -0.0).evaluate(fact({"x": 0.0}))
    assert trace.truth is T and trace.description == "x eq -0.0"
    assert Field("x").in_({-0.0}).reference == (-0.0,)
    assert str(Field("x").in_({-0.0}).reference[0]) == "-0.0"
    # un ensemble mixte est rangé dans l'ordre canonique du codec
    mixed = Field("x").in_({1, "a", Decimal("2"), b"z"})
    assert mixed.description == "x in ('a', 1, b'z', Decimal('2'))"


def test_p12_immutability_holds_through_the_normal_api() -> None:
    # Frontière de confiance (core-spec, « Trust boundaries ») : l'interface
    # des conteneurs gelés refuse toute mutation ; un code du même processus
    # peut toujours la contourner (dict.__setitem__), c'est pourquoi les
    # actions de règles sont du code de confiance.
    f = fact({"k": 1, "l": [1]})
    for mutate in (lambda: f.payload.__setitem__("k", 2), lambda: f.payload.update(k=2),
                   lambda: f.payload.pop("k"), lambda: f.payload["l"].append(2),
                   lambda: f.payload.setdefault("z", 1), lambda: f.payload.clear()):
        _raises(TypeError, mutate)
    assert dict(f.payload) == {"k": 1, "l": [1]}
