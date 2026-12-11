"""Tests nominaux pour sinmonto._dsl : conditions en logique de Kleene forte
(0.2), Rule et décorateur @rule."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sinmonto import EngineConfigurationError, InvalidConditionError, Truth
from sinmonto._core import Fact
from sinmonto._dsl import CompositeCondition, Field, FieldCondition, Rule, rule

T, F, U = Truth.TRUE, Truth.FALSE, Truth.UNKNOWN


def make_fact(payload: dict) -> Fact:
    return Fact(
        fact_id=uuid.uuid4(), entity_id="user_123", fact_type="user_event",
        _payload=payload, timestamp=Decimal("1700000000.0"),
    )


def truth(cond, payload) -> Truth:
    return cond.evaluate(None if payload is None else make_fact(payload)).truth


def _raises(exc_type, fn) -> None:
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"{exc_type.__name__} attendue")


def test_field_condition_evaluation() -> None:
    cond = Field("age") >= 18
    trace_valid = cond.evaluate(make_fact({"age": 20}))
    assert trace_valid.truth is T
    assert trace_valid.actual_value == 20
    assert trace_valid.detail is None

    trace_missing = cond.evaluate(make_fact({"name": "Bob"}))
    assert trace_missing.truth is U
    assert trace_missing.actual_value is None
    assert trace_missing.detail == "field 'age' is missing"

    assert cond.evaluate(None).truth is U
    assert truth(cond, {"age": 17}) is F


def test_unknown_comes_from_missing_fields_sort_mismatch_and_nan() -> None:
    cond = Field("amount") > 100
    assert truth(cond, {"amount": "5000"}) is U  # texte contre nombre : pas d'ordre
    assert truth(cond, {"amount": None}) is U
    assert truth(cond, {"amount": float("nan")}) is U
    assert truth(cond, {"amount": Decimal("NaN")}) is U
    assert truth(cond, {"amount": [1]}) is U
    trace = cond.evaluate(make_fact({"amount": "5000"}))
    assert trace.detail == "a text value cannot be ordered with a number reference"
    assert cond.evaluate(make_fact({"amount": float("nan")})).detail == "NaN has no order"
    # l'égalité entre sortes différentes est fausse, pas inconnue
    assert truth(Field("amount") == 100, {"amount": "100"}) is F
    assert truth(Field("amount") == 100, {"amount": float("nan")}) is U
    assert truth(Field("amount") == [1], {"amount": [float("nan")]}) is U


def test_numbers_compare_exactly_and_bool_is_not_a_number() -> None:
    assert truth(Field("x") == 1, {"x": 1.0}) is T
    assert truth(Field("x") == 1, {"x": Decimal("1.000")}) is T
    assert truth(Field("x") == Decimal("0.1"), {"x": 0.1}) is F  # 0.1 binaire != 1/10
    assert truth(Field("x") < Decimal("0.1"), {"x": 0.1}) is F
    assert truth(Field("x") > Decimal("0.1"), {"x": 0.1}) is T
    assert truth(Field("x") == 1, {"x": True}) is F
    assert truth(Field("x") == True, {"x": 1}) is F  # noqa: E712
    assert truth(Field("x") > 0, {"x": True}) is U
    assert truth(Field("x") > 10**30, {"x": Decimal("1E+31")}) is T
    assert truth(Field("x") < Decimal("1E+999999"), {"x": 10**600}) is T
    assert truth(Field("x") > float("-inf"), {"x": -10**600}) is T


def test_sequences_sets_and_mappings() -> None:
    assert truth(Field("x") == [1, 2], {"x": (1, 2)}) is T  # liste et tuple : séquences
    assert truth(Field("x") == {1, 2}, {"x": frozenset({2, 1})}) is T
    assert truth(Field("x") == {"a": 1}, {"x": {"a": 1.0}}) is T
    assert truth(Field("x") == {"a": 1}, {"x": {"a": True}}) is F
    assert truth(Field("x") == {1}, {"x": {True}}) is F
    assert truth(Field("x") == [1, 2], {"x": [2, 1]}) is F


def test_dates_and_instants() -> None:
    paris = timezone(timedelta(hours=1))
    noon_utc = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    assert truth(Field("t") == noon_utc,
                 {"t": datetime(2026, 12, 11, 13, tzinfo=paris)}) is T
    assert truth(Field("t") > noon_utc,
                 {"t": datetime(2026, 12, 11, 12, 30, tzinfo=paris)}) is F
    assert truth(Field("d") >= date(2026, 1, 1), {"d": date(2026, 12, 11)}) is T
    assert truth(Field("d") == date(2026, 12, 11), {"d": noon_utc}) is F
    assert truth(Field("d") < date(2027, 1, 1), {"d": noon_utc}) is U  # jour contre instant
    _raises(ValueError, lambda: make_fact({"t": datetime(2026, 1, 1)}))  # sans fuseau


def test_exists_ne_and_in() -> None:
    assert truth(Field("vip").exists(), {"vip": None}) is T
    assert truth(Field("vip").exists(), {}) is F
    assert truth(Field("vip").exists(), None) is F
    assert truth(Field("x") != 1, {"x": 2}) is T
    assert truth(Field("x") != 1, {}) is U  # != est NOT(==)
    assert truth(Field("x") != 1, {"x": "1"}) is T
    assert truth(Field("c").in_(["FR", "BE"]), {"c": "BE"}) is T
    assert truth(Field("c").in_(["FR", "BE"]), {"c": "DE"}) is F
    assert truth(Field("c").in_(["FR", "BE"]), {}) is U
    assert truth(Field("c").in_([1, [2]]), {"c": [float("nan")]}) is U
    assert truth(Field("c").in_([1, [float("inf")]]), {"c": 1.0}) is T
    assert truth(Field("c").in_([]), {"c": 1}) is F
    for bad in ("shell", b"ab", {"a": 1}, 3, None):
        _raises(InvalidConditionError, lambda: Field("c").in_(bad))
    _raises(InvalidConditionError, lambda: Field("c").in_([float("nan")]))


def test_order_references_must_be_orderable() -> None:
    for bad in (None, True, [1], {"a": 1}, {1}, uuid.UUID(int=1)):
        _raises(InvalidConditionError, lambda: Field("x") > bad)
    for good in (1, 1.5, Decimal(2), "a", b"a", date(2026, 1, 1),
                 datetime(2026, 1, 1, tzinfo=timezone.utc)):
        Field("x") > good
    _raises(InvalidConditionError, lambda: Field("x") == float("nan"))
    _raises(InvalidConditionError, lambda: FieldCondition("x", "exists", 1))
    _raises(InvalidConditionError, lambda: FieldCondition("x", "gtt", 1))
    _raises(InvalidConditionError, lambda: Field(""))
    _raises(InvalidConditionError, lambda: Field(3))
    assert FieldCondition("x", "neq", 1).operator == "ne"
    assert FieldCondition("x", "lte", 1).operator == "le"


def test_composite_and_short_circuit() -> None:
    cond = (Field("age") >= 18) & (Field("score") > 50) & (Field("vip") == True)  # noqa: E712
    trace_1 = cond.evaluate(make_fact({"age": 16, "score": 90, "vip": True}))
    assert trace_1.truth is F
    assert len(trace_1.children) == 1

    trace_3 = cond.evaluate(make_fact({"age": 25, "score": 80, "vip": True}))
    assert trace_3.truth is T
    # 0.2 : (A & B) & C est mis à plat en un AND à trois enfants
    assert len(trace_3.children) == 3
    assert cond == (Field("age") >= 18) & ((Field("score") > 50) & (Field("vip") == True))  # noqa: E712

    # UNKNOWN n'arrête pas un AND : un FALSE plus loin décide
    trace_u = cond.evaluate(make_fact({"score": 10, "vip": True}))
    assert trace_u.truth is F
    assert [c.truth for c in trace_u.children] == [U, F]
    assert truth(cond, {"age": 30, "score": 80}) is U


def test_kleene_or_not_and_empty_composites() -> None:
    a, b = Field("a") == 1, Field("b") == 1
    assert truth(a | b, {"b": 1}) is T  # UNKNOWN | TRUE
    assert truth(a | b, {"b": 2}) is U  # UNKNOWN | FALSE
    assert truth(a | b, {"a": 2, "b": 2}) is F
    trace = (a | b).evaluate(make_fact({"a": 1, "b": 1}))
    assert len(trace.children) == 1  # OR s'arrête au premier TRUE
    assert truth(~a, {}) is U
    assert truth(~a, {"a": 2}) is T
    assert truth(~~a, {"a": 1}) is T
    assert truth(CompositeCondition("and", ()), {}) is T
    assert truth(CompositeCondition("or", ()), {}) is F
    _raises(InvalidConditionError, lambda: CompositeCondition("xor", (a,)))
    _raises(InvalidConditionError, lambda: CompositeCondition("and", (a, "b")))
    _raises(InvalidConditionError, lambda: CompositeCondition("and", "ab"))


def test_truth_is_not_a_bool() -> None:
    for value in (T, F, U):
        _raises(TypeError, lambda: bool(value))
        _raises(TypeError, lambda: value and 1)
    assert (T & U) is U and (F & U) is F and (T | U) is T and (F | U) is U
    assert ~U is U and ~T is F
    assert Truth.of(True) is T and Truth.of(False) is F
    _raises(TypeError, lambda: Truth.of(1))
    _raises(TypeError, lambda: Truth.of(None))


def test_rule_decorator_and_condition_trace() -> None:
    class DummyEngine:
        def __init__(self) -> None:
            self.rules: list = []

        def add_rule(self, r) -> None:
            self.rules.append(r)

    engine = DummyEngine()

    @rule(name="rule_check_vip", priority=100, condition=Field("vip") == True, engine=engine)  # noqa: E712
    def handle_vip(ctx, fact):
        return {"effect_type": "GRANT_DISCOUNT", "payload": {"rate": 0.2}, "rule_id": "rule_check_vip"}

    assert isinstance(handle_vip, Rule)
    assert len(engine.rules) == 1

    res_vip = handle_vip.evaluate(ctx=None, fact=make_fact({"vip": True}))
    assert res_vip.truth is T
    assert len(res_vip.effects) == 0  # dict -> context_delta, pas un Effect
    assert res_vip.condition_trace.truth is T
    res_unknown = handle_vip.evaluate(ctx=None, fact=make_fact({}))
    assert res_unknown.truth is U and res_unknown.context_delta == {}


def test_rule_fields_are_validated() -> None:
    for kwargs in (dict(priority=1.5), dict(priority=True), dict(priority=float("nan")),
                   dict(priority="10"), dict(priority=2**63), dict(on=""), dict(on=[]),
                   dict(on=["a", 1]), dict(emits=b"x"), dict(writes={"a": 1}),
                   dict(derives=1), dict(action=3)):
        _raises(EngineConfigurationError, lambda: Rule("r", **kwargs))
    _raises(EngineConfigurationError, lambda: Rule(""))
    _raises(InvalidConditionError, lambda: Rule("r", condition="a == 1"))
    r = Rule("r", priority=-(2**63), on="order", emits=[], writes=("a", "a"))
    assert r.on == frozenset({"order"}) and r.emits == frozenset()
    assert r.writes == frozenset({"a"})


def test_condition_depth_is_bounded_and_deep_references_compile() -> None:
    """Une condition imbriquée sur plus de 100 niveaux est refusée à la
    construction (InvalidConditionError) ; jusqu'à 100 niveaux, et avec une
    référence elle-même profonde de 99 conteneurs, compile() et evaluate()
    fonctionnent. Avant la borne, compile() levait une ValueError brute dès
    une cinquantaine de niveaux (encodage de l'empreinte), puis
    RecursionError vers un millier."""
    import copy
    import pickle

    from sinmonto import DecisionEngine, Signal

    cond = Field("a") == 1  # profondeur 1
    for i in range(99):  # NOT, AND et OR alternés : rien n'est mis à plat
        cond = ~cond if i % 3 == 0 else (cond & (Field("b") == 2) if i % 3 == 1
                                         else cond | (Field("b") == 2))
    _raises(InvalidConditionError, lambda: ~cond)
    _raises(InvalidConditionError, lambda: CompositeCondition("and", (cond, ~cond)))
    # une copie (sans le cache de profondeur) est mesurée de nouveau
    for clone in (copy.deepcopy(cond), pickle.loads(pickle.dumps(cond))):
        assert clone == cond
        _raises(InvalidConditionError, lambda: ~clone)
    # mettre à plat ne compte pas : un AND de 1000 feuilles a la profondeur 2
    wide = Field("x0") == 0
    for i in range(1, 1000):
        wide = wide & (Field(f"x{i}") == i)
    assert len(wide.children) == 1000

    deep_ref: list = [0]
    for _ in range(98):
        deep_ref = [deep_ref]  # 99 conteneurs imbriqués
    engine = DecisionEngine()
    engine.add_rule(Rule("deep", condition=cond))
    engine.add_rule(Rule("wide", condition=wide))
    engine.add_rule(Rule("ref", condition=Field("v") == deep_ref))
    engine.compile()
    assert len(engine.fingerprint) == 64
    fact = Fact(uuid.uuid4(), "e", "t", {"a": 1, "b": 2, "v": deep_ref}, Decimal(0))
    decision = engine.evaluate(Signal(uuid.uuid4(), fact, "t", Decimal(0)))
    outcomes = {t.rule_id: t.outcome for t in decision.trace.rule_traces}
    assert outcomes["ref"] == "matched" and outcomes["deep"] in ("matched", "not_matched")
    assert outcomes["wide"] == "unknown"  # x0..x999 absents du fait
    assert not decision.has_errors
