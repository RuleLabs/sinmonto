"""Tests nominaux pour sinmonto._engine : cycle d'évaluation du moteur (0.2).

Portée des règles (on=, on_signal=), valeurs inconnues, déclarations
d'effets, schémas de faits, cascade atomique, identifiant de trace
déterministe."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sinmonto import (
    ClockError,
    DuplicateRuleError,
    EngineAlreadyCompiledError,
    EngineConfigurationError,
    EngineNotCompiledError,
    EvaluationResult,
    FactSchema,
    FactSchemaError,
    InMemoryContextStore,
    InMemoryFactStore,
    InvalidConditionError,
    ManualClock,
    StaleContextError,
    Truth,
)
from sinmonto._core import Effect, Fact, Signal
from sinmonto._dsl import Field, Rule
from sinmonto._engine import DecisionEngine, EngineConfig
from sinmonto._exceptions import MaxDerivedDepthExceededError, RuleEvaluationError

TS = Decimal("0")


def make_signal(payload: dict, entity_id: str = "e1", fact_type: str = "transaction") -> Signal:
    fact = Fact(
        fact_id=uuid.uuid4(), entity_id=entity_id, fact_type=fact_type,
        _payload=payload, timestamp=TS,
    )
    return Signal(signal_id=uuid.uuid4(), fact=fact, signal_type=fact_type, timestamp=TS)


def derived(entity_id: str, fact_type: str, payload: dict | None = None) -> Signal:
    fact = Fact(uuid.uuid4(), entity_id, fact_type, payload or {}, TS)
    return Signal(uuid.uuid4(), fact, "derived", TS)


def _raises(exc_type, fn):
    try:
        fn()
    except exc_type as exc:
        return exc
    raise AssertionError(f"{exc_type.__name__} attendue")


def _engine(*rules, **kwargs) -> DecisionEngine:
    engine = DecisionEngine(**kwargs)
    for r in rules:
        engine.add_rule(r)
    engine.compile()
    return engine


def test_match_and_no_match() -> None:
    engine = _engine(
        Rule("rule1", priority=10, condition=Field("amount") > 100,
             action=lambda ctx, fact: Effect("alert", {"msg": "high"}, "rule1")),
        Rule("rule2", priority=5, condition=Field("amount") <= 100,
             action=lambda ctx, fact: Effect("log", {"msg": "low"}, "rule2")),
    )
    decision = engine.evaluate(make_signal({"amount": 150}))
    assert [e.effect_type for e in decision.effects] == ["alert"]
    assert decision.has_errors is False and decision.has_unknowns is False
    outcomes = {t.rule_id: t.outcome for t in decision.trace.rule_traces}
    assert outcomes == {"rule1": "matched", "rule2": "not_matched"}
    rule1_trace = decision.trace.rule_traces[0]
    assert rule1_trace.condition_tree.actual_value == 150
    assert rule1_trace.entity_id == "e1" and rule1_trace.hop == 0


def test_unknown_condition_is_reported_and_never_fires() -> None:
    engine = _engine(
        Rule("big", condition=Field("amount") > 100,
             action=lambda ctx, fact: Effect("alert", {}, "big")),
        Rule("small", condition=Field("amount") <= 100,
             action=lambda ctx, fact: Effect("log", {}, "small")),
    )
    for payload in ({"amount": "5000"}, {"amount": None}, {}, {"amount": float("nan")}):
        decision = engine.evaluate(make_signal(payload))
        assert decision.effects == (), payload
        assert decision.has_unknowns is True, payload
        assert [t.rule_id for t in decision.unknown_rules] == ["big", "small"], payload
        assert all(t.outcome == "unknown" for t in decision.unknown_rules)


def test_priority_then_registration_order() -> None:
    order = []
    rules = [Rule(f"r{i}", priority=p, action=lambda c, f, i=i: order.append(i))
             for i, p in enumerate([0, 5, 5, -(2**63), 2**63 - 1, 0])]
    engine = _engine(*rules)
    decision = engine.evaluate(make_signal({}))
    assert list(decision.trace.evaluation_order) == ["r4", "r1", "r2", "r0", "r5", "r3"]
    assert order == [4, 1, 2, 0, 5, 3]


def test_invalid_priorities_are_refused_at_registration() -> None:
    class Custom:
        rule_id = "c"
        condition = None

        def __init__(self, priority):
            self.priority = priority

        def evaluate(self, ctx, fact):
            return EvaluationResult(Truth.TRUE, (), (), {}, None)

    for bad in (float("nan"), 1.5, "10", True, None, 2**63, Decimal(1)):
        engine = DecisionEngine()
        _raises(EngineConfigurationError, lambda: engine.add_rule(Custom(bad)))
    engine = DecisionEngine()
    engine.add_rule(Custom(3))
    _raises(EngineConfigurationError, lambda: engine.add_rule(object()))


def test_rule_crash_continue() -> None:
    def crash(ctx, fact):
        raise ValueError("boom")

    engine = _engine(
        Rule("rule1", priority=10, condition=Field("amount") > 100,
             action=lambda ctx, fact: Effect("alert", {}, "rule1")),
        Rule("rule_crash", priority=1, condition=None, action=crash),
    )
    decision = engine.evaluate(make_signal({"amount": 150}))
    assert decision.has_errors is True
    assert [e.effect_type for e in decision.effects] == ["alert"]
    crash_trace = [t for t in decision.trace.rule_traces if t.rule_id == "rule_crash"][0]
    assert crash_trace.outcome == "error"
    assert crash_trace.condition_tree is None
    assert crash_trace.error == "ValueError: boom"


def test_fail_fast_stops_remaining_rules() -> None:
    def crash(ctx, fact):
        raise ValueError("boom")

    engine = _engine(
        Rule("rule_crash", priority=10, condition=None, action=crash),
        Rule("rule2", priority=5, condition=Field("amount") <= 100,
             action=lambda ctx, fact: Effect("log", {}, "rule2")),
        config=EngineConfig(rule_error_policy="fail_fast"),
    )
    decision = engine.evaluate(make_signal({"amount": 50}))
    assert decision.has_errors is True
    assert [t.rule_id for t in decision.trace.rule_traces] == ["rule_crash"]


def test_fail_loud_propagates_and_saves_nothing() -> None:
    def crash(ctx, fact):
        raise ValueError("boom")

    store = InMemoryContextStore()
    engine = _engine(
        Rule("first", priority=9, action=lambda c, f: {"x": 1}),
        Rule("rule_crash", priority=1, condition=None, action=crash),
        config=EngineConfig(rule_error_policy="fail_loud"), context_store=store,
    )
    exc = _raises(RuleEvaluationError, lambda: engine.evaluate(make_signal({"amount": 1})))
    assert exc.rule_id == "rule_crash" and isinstance(exc.__cause__, ValueError)
    assert store.get_latest("e1") is None


def test_engine_config_is_validated() -> None:
    for kwargs in (dict(rule_error_policy="ignore"), dict(max_derived_depth=-1),
                   dict(max_derived_depth=1.0), dict(max_derived_depth=True)):
        _raises(EngineConfigurationError, lambda: EngineConfig(**kwargs))
    _raises(EngineConfigurationError, lambda: DecisionEngine(config={"max_derived_depth": 1}))
    assert DecisionEngine().config == EngineConfig("continue", 3)


def test_add_rule_rejects_duplicates_and_post_compile() -> None:
    engine = DecisionEngine()
    engine.add_rule(Rule("r1", condition=None, action=lambda ctx, fact: None))
    _raises(DuplicateRuleError,
            lambda: engine.add_rule(Rule("r1", condition=None, action=lambda ctx, fact: None)))
    engine.compile()
    exc = _raises(EngineAlreadyCompiledError,
                  lambda: engine.add_rule(Rule("r2", action=lambda ctx, fact: None)))
    assert str(exc) == "Cannot add a rule after compile()."
    exc = _raises(EngineAlreadyCompiledError, engine.compile)
    assert str(exc) == "compile() has already been called on this engine."
    assert list(engine.rules) == ["r1"]

    def mutate() -> None:
        engine.rules["x"] = 1  # type: ignore[index]

    _raises(TypeError, mutate)


def test_evaluate_before_compile_raises() -> None:
    engine = DecisionEngine()
    exc = _raises(EngineNotCompiledError, lambda: engine.evaluate(make_signal({"amount": 1})))
    assert str(exc) == "evaluate() called before compile()."
    _raises(EngineNotCompiledError, engine.analysis)
    _raises(EngineNotCompiledError, lambda: engine.fingerprint)


def test_context_persists_across_two_signals() -> None:
    engine = _engine(Rule("count_visits", priority=10, condition=None,
                          action=lambda ctx, fact: [{"visits": ctx.get("visits", 0) + 1}]))
    d1 = engine.evaluate(make_signal({"page": "home"}, entity_id="visitor_1"))
    assert d1.context_version == 1
    stored1 = engine._context_store.get_latest("visitor_1")
    assert stored1.values.get("visits") == 1
    d2 = engine.evaluate(make_signal({"page": "about"}, entity_id="visitor_1"))
    assert d2.context_version == 2
    assert engine._context_store.get_latest("visitor_1").values.get("visits") == 2
    engine.evaluate(make_signal({"page": "home"}, entity_id="visitor_2"))
    assert engine._context_store.get_latest("visitor_2").values.get("visits") == 1


# --- portée ------------------------------------------------------------------

def test_scope_on_fact_type_and_signal_type() -> None:
    engine = _engine(
        Rule("orders", condition=Field("amount") > 100, on="order",
             action=lambda c, f: Effect("big", {}, "orders")),
        Rule("refunds", condition=Field("amount") > 100, on=("refund", "chargeback"),
             action=lambda c, f: Effect("big_refund", {}, "refunds")),
        Rule("timer", on_signal="tick", action=lambda c, f: Effect("tick", {}, "timer")),
        Rule("unscoped", condition=Field("note").exists(),
             action=lambda c, f: Effect("note", {}, "unscoped")),
    )
    decision = engine.evaluate(make_signal({"amount": 500}, fact_type="order"))
    assert [e.effect_type for e in decision.effects] == ["big"]
    # unscoped vaut FALSE sans le champ "note" : l'index ne la propose pas
    assert [t.rule_id for t in decision.trace.rule_traces] == ["orders"]
    decision = engine.evaluate(make_signal({"amount": 1, "note": "x"}, fact_type="order"))
    assert [e.effect_type for e in decision.effects] == ["note"]
    decision = engine.evaluate(make_signal({}, fact_type="chargeback"))
    assert [t.rule_id for t in decision.unknown_rules] == ["refunds"]
    timer = Signal(uuid.uuid4(), None, "tick", TS, entity_id="e1")
    decision = engine.evaluate(timer)
    assert [e.effect_type for e in decision.effects] == ["tick"]
    assert [t.rule_id for t in decision.trace.rule_traces] == ["timer"]
    # une règle portée par on= n'est jamais candidate pour un signal sans fait
    other = Signal(uuid.uuid4(), None, "other", TS, entity_id="e1")
    assert engine.evaluate(other).trace.rule_traces == ()


# --- cascade -----------------------------------------------------------------

def test_derived_signal_cascades_in_one_decision() -> None:
    def raise_flag(ctx, fact):
        return [Effect("flag_raised", {}, "detect_high_amount"),
                derived(fact.entity_id, "audit_trigger", {"reason": "high_amount"})]

    engine = _engine(
        Rule("detect_high_amount", priority=10, condition=Field("amount") > 100,
             on="transaction", action=raise_flag),
        Rule("audit_on_derived", priority=5, condition=Field("reason") == "high_amount",
             on="audit_trigger",
             action=lambda ctx, fact: Effect("audit_logged", {}, "audit_on_derived")),
    )
    decision = engine.evaluate(make_signal({"amount": 150}))
    assert [e.effect_type for e in decision.effects] == ["flag_raised", "audit_logged"]
    assert decision.has_errors is False and decision.has_unknowns is False
    hops_seen = {t.hop for t in decision.trace.rule_traces if t.rule_id == "audit_on_derived"}
    assert hops_seen == {1}
    assert [h.depth for h in decision.trace.hops] == [0, 1]
    assert decision.trace.hops[1].parent_signal_id == decision.signal_id


def test_unscoped_rule_on_a_fact_without_its_field_is_unknown() -> None:
    # Sans on=, une règle s'applique à tous les faits : un champ manquant
    # est une donnée manquante (I), d'où l'intérêt de la portée.
    engine = _engine(Rule("audit", condition=Field("reason") == "high_amount",
                          action=lambda c, f: Effect("audit", {}, "audit")))
    decision = engine.evaluate(make_signal({"amount": 150}))
    assert decision.has_unknowns is True
    assert decision.unknown_rules[0].condition_tree.detail == "field 'reason' is missing"


def test_cascade_context_visible_between_hops_and_one_version_per_entity() -> None:
    captured: dict = {}

    def hop0(ctx, fact):
        return [{"risk_score": 10}, derived(fact.entity_id, "step2", {"stage": "audit"})]

    def hop1(ctx, fact):
        captured["risk_score_seen"] = ctx.get("risk_score", 0)
        captured["base_version"] = ctx.base_version
        return {"audited": True}

    engine = _engine(
        Rule("hop0_rule", priority=10, condition=Field("amount") > 0, on="transaction",
             action=hop0),
        Rule("hop1_rule", priority=5, condition=Field("stage") == "audit", on="step2",
             action=hop1),
    )
    decision = engine.evaluate(make_signal({"amount": 50}))
    assert captured == {"risk_score_seen": 10, "base_version": 0}
    assert decision.context_version == 1
    stored = engine._context_store.get_latest("e1")
    assert dict(stored.values) == {"risk_score": 10, "audited": True}
    assert stored.version == 1


def test_cascade_causality_chains_through_hops() -> None:
    ids: dict = {}

    def spawn_child(ctx, fact):
        if fact.fact_type != "transaction":
            return None
        ids["root_fact_id"] = fact.fact_id
        child = derived(fact.entity_id, "child")
        ids["child_fact_id"] = child.fact.fact_id
        return child

    engine = _engine(Rule("spawn", priority=10, condition=None, action=spawn_child))
    engine.evaluate(make_signal({"amount": 1}, entity_id="e_causal"))
    final_ctx = engine._context_store.get_latest("e_causal")
    assert ids["child_fact_id"] in final_ctx.causality
    assert ids["root_fact_id"] in final_ctx.causality
    assert final_ctx.causality.index(ids["child_fact_id"]) < \
        final_ctx.causality.index(ids["root_fact_id"])


def test_cascade_causality_correct_across_different_entities() -> None:
    def touch_other_entity(ctx, fact):
        if fact.fact_type != "transaction":
            return None
        return derived("entity_B", "linked")

    engine = _engine(Rule("cross_link", priority=10, condition=None, action=touch_other_entity))
    root_signal = make_signal({"amount": 1}, entity_id="entity_A")
    decision = engine.evaluate(root_signal)
    frozen_b = engine._context_store.get_latest("entity_B")
    assert root_signal.fact.fact_id in frozen_b.causality
    assert dict(decision.context_versions) == {"entity_A": 1, "entity_B": 1}


def test_max_derived_depth_continue_traces_and_keeps_effects() -> None:
    def always_spawn(ctx, fact):
        return [Effect("hop_effect", {}, "spawner"), derived(fact.entity_id, "chain", {"amount": 1})]

    engine = _engine(
        Rule("spawner", priority=10, condition=Field("amount") > 0, action=always_spawn),
        config=EngineConfig(max_derived_depth=1),
    )
    decision = engine.evaluate(make_signal({"amount": 1}))
    assert decision.has_errors is True
    assert len(decision.effects) == 2
    assert [(h.depth, h.status) for h in decision.trace.hops] == [
        (0, "evaluated"), (1, "evaluated"), (2, "dropped")]


def test_max_derived_depth_fail_loud_raises() -> None:
    engine = _engine(
        Rule("spawner", priority=10, condition=None,
             action=lambda c, f: derived(f.entity_id, "chain")),
        config=EngineConfig(max_derived_depth=0, rule_error_policy="fail_loud"),
    )
    exc = _raises(MaxDerivedDepthExceededError, lambda: engine.evaluate(make_signal({"amount": 1})))
    assert exc.depth == 1 and exc.max_depth == 0
    assert engine._context_store.get_latest("e1") is None


class _ScriptedClock:
    def __init__(self, *values):
        self.values = list(values)

    def now(self):
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


def test_clock_error_in_the_middle_of_a_cascade_saves_nothing() -> None:
    store = InMemoryContextStore()
    engine = _engine(
        Rule("spawn", condition=None, on="transaction",
             action=lambda c, f: [{"x": 1}, derived(f.entity_id, "child")]),
        clock=_ScriptedClock(Decimal(10), Decimal(5)), context_store=store,
    )
    exc = _raises(ClockError, lambda: engine.evaluate(make_signal({})))
    assert "non-monotonic" in str(exc)
    assert store.get_latest("e1") is None


def test_stale_context_at_the_end_saves_nothing() -> None:
    store = InMemoryContextStore()

    def concurrent_write(ctx, fact):
        # un autre écrivain enregistre B après que la cascade l'a lue
        from sinmonto import FrozenContext
        store.save(FrozenContext("B", 1, {"other": True}, (), TS))
        return {"b": 1}

    engine = _engine(Rule("w", on="transaction",
                          action=lambda c, f: [{"a": 1}, derived("B", "child")]),
                     Rule("b", on="child", action=concurrent_write),
                     context_store=store)
    _raises(StaleContextError, lambda: engine.evaluate(make_signal({}, entity_id="A")))
    assert store.get_latest("A") is None
    assert dict(store.get_latest("B").values) == {"other": True}


def test_a_store_returning_a_wrong_context_is_a_corruption() -> None:
    """get_latest() doit rendre None ou un FrozenContext de l'entité demandée.
    Avant : un objet quelconque levait une AttributeError brute, et le
    contexte d'une autre entité était accepté en silence (l'entité évaluée
    repartait des valeurs de l'autre)."""
    from sinmonto import ContextCorruptionError, ContextStore, FrozenContext

    class Broken(ContextStore):
        def __init__(self, returned):
            self.returned, self.saved = returned, []

        def get_latest(self, entity_id):
            return self.returned

        def save_all(self, contexts):
            self.saved.extend(contexts)

    for returned in ("not a context", {"version": 1},
                     FrozenContext("other", 3, {"secret": 1}, (), TS)):
        for policy in ("continue", "fail_fast", "fail_loud"):
            store = Broken(returned)
            engine = _engine(Rule("r", action=lambda c, f: {"k": 1}),
                             context_store=store, config=EngineConfig(rule_error_policy=policy))
            exc = _raises(ContextCorruptionError, lambda: engine.evaluate(make_signal({})))
            assert "get_latest('e1')" in str(exc) and store.saved == []


# --- déclarations --------------------------------------------------------------

def test_declarations_are_enforced() -> None:
    cases = [
        (dict(emits="ALLOW"), lambda c, f: Effect("DENY", {}, "r"), "outside its declaration emits"),
        (dict(emits=()), lambda c, f: Effect("ALLOW", {}, "r"), "outside its declaration emits"),
        (dict(writes="a"), lambda c, f: {"b": 1}, "wrote context key(s) ['b']"),
        (dict(writes=()), lambda c, f: c.set("a", 1), "wrote context key(s) ['a']"),
        (dict(derives=False), lambda c, f: derived("e1", "x"), "declares derives=False"),
    ]
    for decl, action, message in cases:
        engine = _engine(Rule("r", action=action, **decl))
        decision = engine.evaluate(make_signal({}))
        (trace,) = decision.trace.rule_traces
        assert trace.outcome == "error", decl
        assert "InvalidEffectError" in trace.error and message in trace.error, trace.error
        assert decision.effects == () and decision.has_errors
        assert dict(engine._context_store.get_latest("e1").values) == {}


def test_declared_rule_within_its_declaration() -> None:
    def action(ctx, fact):
        ctx.set("a", 1)
        return [Effect("ALLOW", {}, "r"), {"b": 2}]

    engine = _engine(Rule("r", action=action, emits=("ALLOW", "DENY"), writes=("a", "b"),
                          derives=False))
    decision = engine.evaluate(make_signal({}))
    assert decision.has_errors is False
    assert dict(engine._context_store.get_latest("e1").values) == {"a": 1, "b": 2}
    # réécrire une valeur identique n'est pas une écriture
    engine2 = _engine(
        Rule("seed", priority=1, action=lambda c, f: {"k": [1, 2]}),
        Rule("same", action=lambda c, f: {"k": [1, 2]}, writes=()),
    )
    assert engine2.evaluate(make_signal({})).has_errors is False


def test_custom_evaluable_contract_is_checked() -> None:
    class Bad:
        rule_id = "bad"
        priority = 0
        condition = None

        def __init__(self, result):
            self.result = result

        def evaluate(self, ctx, fact):
            return self.result

    effect = Effect("E", {}, "bad")
    for result in (None, True, EvaluationResult(True, (), (), {}, None),
                   EvaluationResult(Truth.FALSE, (effect,), (), {}, None),
                   EvaluationResult(Truth.TRUE, ("x",), (), {}, None),
                   EvaluationResult(Truth.TRUE, (), ("x",), {}, None),
                   EvaluationResult(Truth.TRUE, (), (), [("a", 1)], None)):
        engine = _engine(Bad(result))
        (trace,) = engine.evaluate(make_signal({})).trace.rule_traces
        assert trace.outcome == "error" and "InvalidEffectError" in trace.error, (result, trace)


# --- schémas -------------------------------------------------------------------

ORDER = FactSchema("order", required={"amount": "number", "currency": "text"},
                   optional={"vip": "bool"})


def test_root_fact_is_checked_against_its_schema() -> None:
    facts = InMemoryFactStore()
    store = InMemoryContextStore()
    engine = _engine(Rule("r", on="order", condition=Field("amount") > 1),
                     schemas=[ORDER], fact_store=facts, context_store=store)
    for payload, message in [
        ({"currency": "EUR"}, "field 'amount' of fact type 'order': required field is missing"),
        ({"amount": "10", "currency": "EUR"}, "expected number; got text"),
        ({"amount": float("nan"), "currency": "EUR"}, "expected number; got NaN"),
        ({"amount": 1, "currency": "EUR", "vip": 1}, "expected bool; got number"),
        ({"amount": 1, "currency": "EUR", "extra": 1}, "field is not declared in the schema"),
    ]:
        signal = make_signal(payload, fact_type="order")
        exc = _raises(FactSchemaError, lambda: engine.evaluate(signal))
        assert message in str(exc), str(exc)
        assert facts.get(signal.fact.fact_id) is None
    assert store.get_latest("e1") is None
    ok = engine.evaluate(make_signal({"amount": 5, "currency": "EUR"}, fact_type="order"))
    assert ok.trace.rule_traces[0].outcome == "matched"
    # un fait d'un type sans schéma n'est pas vérifié
    engine.evaluate(make_signal({"anything": object.__name__}, fact_type="other"))


def test_compile_checks_conditions_against_schemas() -> None:
    cases = [
        (Field("amout") > 1, "field 'amout' is not declared in the schema of fact type "
                             "'order' (did you mean 'amount'?)"),
        (Field("amount") == "10", "can never be true"),
        (Field("currency") > 3, "can never be true"),
        (Field("amount").exists(), "can never be false"),
    ]
    for condition, message in cases:
        engine = DecisionEngine(schemas=[ORDER])
        engine.add_rule(Rule("r", on="order", condition=condition))
        exc = _raises(InvalidConditionError, engine.compile)
        assert message in str(exc), str(exc)
    # hors portée couverte (pas de on=, ou un type sans schéma) : pas de contrôle
    for kwargs in ({}, {"on": ("order", "other")}):
        engine = DecisionEngine(schemas=[ORDER])
        engine.add_rule(Rule("r", condition=Field("amout") > 1, **kwargs))
        engine.compile()


def test_analysis_reports_the_possible_truth_values() -> None:
    engine = _engine(
        Rule("typed", on="order", condition=Field("amount") > 100),
        Rule("optional", on="order", condition=Field("vip") == True),  # noqa: E712
        Rule("guarded", on="order",
             condition=Field("vip").exists() & (Field("vip") == True)),  # noqa: E712
        Rule("untyped", condition=Field("amount") > 100),
        Rule("always"),
        schemas=[ORDER],
    )
    analysis = {k: {t.value for t in v} for k, v in engine.analysis().items()}
    assert analysis == {
        "typed": {"true", "false"},
        "optional": {"true", "false", "unknown"},
        "guarded": {"true", "false"},
        "untyped": {"true", "false", "unknown"},
        "always": {"true"},
    }


def test_schema_definition_is_validated() -> None:
    for kwargs in (dict(fact_type=""), dict(fact_type="t", required={"a": "float"}),
                   dict(fact_type="t", required={"a": ()}), dict(fact_type="t", extra="ignore"),
                   dict(fact_type="t", required={"a": "text"}, optional={"a": "text"}),
                   dict(fact_type="t", required=[("a", "text")])):
        _raises(EngineConfigurationError, lambda: FactSchema(**kwargs))
    _raises(EngineConfigurationError, lambda: DecisionEngine(schemas=[ORDER, ORDER]))
    _raises(EngineConfigurationError, lambda: DecisionEngine(schemas=[{"fact_type": "x"}]))


def test_derived_fact_violating_its_schema_is_an_error_of_its_rule() -> None:
    engine = _engine(
        Rule("spawn", on="transaction",
             action=lambda c, f: [{"x": 1}, derived(f.entity_id, "order", {"amount": "1"})]),
        schemas=[ORDER],
    )
    decision = engine.evaluate(make_signal({}))
    (trace,) = decision.trace.rule_traces
    assert trace.outcome == "error" and "FactSchemaError" in trace.error
    assert len(decision.trace.hops) == 1
    assert dict(engine._context_store.get_latest("e1").values) == {}


# --- identifiant de trace et empreinte -----------------------------------------

def _build(extra_rule: bool = False) -> DecisionEngine:
    rules = [Rule("r", condition=Field("a") == 1, action=lambda c, f: {"seen": True})]
    if extra_rule:
        rules.append(Rule("r2", condition=Field("b") == 1))
    return _engine(*rules, clock=ManualClock(Decimal(7)))


def test_trace_id_is_deterministic() -> None:
    signal = make_signal({"a": 1})
    first = _build().evaluate(signal).trace.trace_id
    again = _build().evaluate(signal).trace.trace_id
    assert first == again and first.version == 5
    other_engine = _build(extra_rule=True).evaluate(signal).trace.trace_id
    assert other_engine != first
    engine = _build()
    engine.evaluate(signal)
    second_evaluation = engine.evaluate(signal).trace.trace_id  # version 2
    assert second_evaluation != first


def test_trace_id_is_uuid5_of_the_canonical_text() -> None:
    """trace_id = uuid5(espace de noms, encodage format 1 de [empreinte,
    signal_id, [[entité, version], ...]] trié) ; le moteur hache le préfixe
    constant une fois, le résultat doit rester exactement celui-ci, y compris
    pour des noms d'entité à échapper."""
    from sinmonto import codec
    from sinmonto._engine import _TRACE_NAMESPACE

    names = ["e1", 'quote"d', "back\\slash", "z\u00e9\u2028\x7f", "\U0001f600", "a b"]
    engine = _engine(Rule("r", on="transaction",
                          action=lambda c, f: [derived(n, "child") for n in names[1:]]),
                     Rule("c", on="child"), config=EngineConfig(max_derived_depth=1))
    signal = make_signal({}, entity_id=names[0])
    decision = engine.evaluate(signal)
    versions = dict(decision.context_versions)
    assert sorted(versions) == sorted(names)
    text = codec.encode([engine.fingerprint, str(signal.signal_id),
                         [[n, versions[n]] for n in sorted(versions)]])
    assert decision.trace.trace_id == uuid.uuid5(_TRACE_NAMESPACE, text)


def test_fingerprint_depends_on_the_declarative_part_only() -> None:
    a = _build().fingerprint
    assert a == _build().fingerprint and len(a) == 64
    assert a != _build(extra_rule=True).fingerprint
    e1 = _engine(Rule("r", action=lambda c, f: None))
    e2 = _engine(Rule("r", action=lambda c, f: {"other": 1}))
    assert e1.fingerprint == e2.fingerprint  # l'action est du code, identifiée par rule_id
    e3 = _engine(Rule("r", action=lambda c, f: None), config=EngineConfig(max_derived_depth=4))
    assert e3.fingerprint != e1.fingerprint
