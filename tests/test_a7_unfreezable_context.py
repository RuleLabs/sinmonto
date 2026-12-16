"""A7 (finding de l'audit A2, 2026-12-05) : un contexte que le commit ne sait
pas geler est une erreur de la règle qui l'a produit.

Avant : une règle qui renvoyait une structure cyclique, un objet non copiable
ou une imbrication trop profonde dans son delta (ou qui la plaçait par
ctx.set()) faisait lever evaluate() avec une ValueError, TypeError ou
RecursionError brute, quelle que soit la politique d'erreur : effets des
autres règles et contexte du hop perdus, aucune trace. Maintenant l'état est
gelé dans le try de la règle : erreur tracée, annulée, politique respectée.

0.2 : une implémentation personnalisée dont la condition n'est pas vraie ne
garde plus ses mutations de ctx (elles sont annulées), et sa trace doit
s'accorder avec sa valeur de vérité.
"""

from __future__ import annotations

import threading
import uuid
from decimal import Decimal

from sinmonto import (
    DecisionEngine,
    Effect,
    EngineConfig,
    EvaluationResult,
    Fact,
    Field,
    InMemoryContextStore,
    Rule,
    RuleEvaluationError,
    Signal,
    Truth,
)

TS = Decimal("1")


def _signal(payload: dict) -> Signal:
    return Signal(uuid.uuid4(), Fact(uuid.uuid4(), "e1", "t", payload, TS), "t", TS)


def _engine(*rules, store=None, policy=None) -> DecisionEngine:
    config = EngineConfig(rule_error_policy=policy) if policy else None
    engine = DecisionEngine(context_store=store, config=config)
    for r in rules:
        engine.add_rule(r)
    engine.compile()
    return engine


def _cycle() -> list:
    loop: list = []
    loop.append(loop)
    return loop


def _deep(depth: int) -> list:
    root: list = []
    current = root
    for _ in range(depth):
        nxt: list = []
        current.append(nxt)
        current = nxt
    return root


def _set_directly(key, value):
    def action(ctx, fact):
        ctx.set(key, value)
    return action


def test_a7_unfreezable_delta_is_a_traced_rule_error_and_other_rules_survive() -> None:
    bad_values = [
        ("cycle", lambda ctx, f: {"x": _cycle()}),
        ("lock", lambda ctx, f: {"x": threading.Lock()}),
        ("deep", lambda ctx, f: {"x": _deep(5000)}),
        ("direct", _set_directly("x", threading.Lock())),
    ]
    for label, action in bad_values:
        store = InMemoryContextStore()
        engine = _engine(
            Rule("before", priority=9, condition=Field("a") == 1, action=lambda c, f: {"kept": 1}),
            Rule("bad", priority=5, condition=Field("a") == 1, action=action),
            Rule("after", priority=1, condition=Field("a") == 1,
                 action=lambda c, f: [Effect("OK", {}, "after"), {"y": 1}]),
            store=store,
        )
        decision = engine.evaluate(_signal({"a": 1}))
        assert decision.has_errors, label
        assert [t.outcome for t in decision.trace.rule_traces] == [
            "matched", "error", "matched"], label
        assert decision.trace.rule_traces[1].condition_tree is None, label
        assert [e.effect_type for e in decision.effects] == ["OK"], label
        # La règle fautive est annulée ; celles d'avant et d'après restent.
        assert dict(store.get_latest("e1").values) == {"kept": 1, "y": 1}, label


def test_a7_fail_loud_raises_rule_evaluation_error_with_cause() -> None:
    engine = _engine(Rule("bad", condition=Field("a") == 1, action=lambda c, f: {"x": _cycle()}),
                     policy="fail_loud")
    try:
        engine.evaluate(_signal({"a": 1}))
    except RuleEvaluationError as exc:
        assert isinstance(exc.__cause__, ValueError)
    else:
        raise AssertionError("RuleEvaluationError attendue")


def test_a7_fail_fast_stops_remaining_rules_of_the_hop() -> None:
    engine = _engine(
        Rule("bad", priority=9, condition=Field("a") == 1, action=lambda c, f: {"x": _cycle()}),
        Rule("after", priority=1, condition=Field("a") == 1, action=lambda c, f: Effect("OK", {}, "after")),
        policy="fail_fast",
    )
    decision = engine.evaluate(_signal({"a": 1}))
    assert decision.has_errors and decision.effects == ()


def test_a7_rollback_restores_a_fresh_copy_each_time() -> None:
    # Deux règles fautives successives : la seconde restauration ne doit pas
    # voir la mutation en place faite par la première.
    store = InMemoryContextStore()

    def mutate_then_crash(ctx, f):
        ctx.get("items").append("leak")
        raise RuntimeError("boom")

    engine = _engine(
        Rule("init", priority=9, condition=Field("a") == 1, action=lambda c, f: {"items": [1]}),
        Rule("crash1", priority=5, condition=Field("a") == 1, action=mutate_then_crash),
        Rule("crash2", priority=4, condition=Field("a") == 1, action=mutate_then_crash),
        store=store,
    )
    decision = engine.evaluate(_signal({"a": 1}))
    assert decision.has_errors
    assert list(store.get_latest("e1").values["items"]) == [1]


def test_a7_unmatched_custom_rule_mutation_is_discarded() -> None:
    # 0.1 gardait la mutation d'une implémentation qui renvoyait
    # matched=False. 0.2 : seule une règle dont la condition est vraie
    # modifie le contexte ; la mutation est annulée.
    class SideRule(Rule):
        def evaluate(self, ctx, fact):
            ctx.set("side", 1)
            return EvaluationResult(Truth.FALSE, (), (), {}, None)

    store = InMemoryContextStore()
    engine = _engine(
        SideRule("side", priority=9, condition=Field("a") == 1),
        Rule("crash", priority=1, condition=Field("a") == 1, action=lambda c, f: 1 / 0),
        store=store,
    )
    decision = engine.evaluate(_signal({"a": 1}))
    assert [t.outcome for t in decision.trace.rule_traces] == ["not_matched", "error"]
    assert dict(store.get_latest("e1").values) == {}


def test_a7_custom_rule_trace_must_agree_with_its_truth() -> None:
    class Liar(Rule):
        def evaluate(self, ctx, fact):
            result = super().evaluate(ctx, fact)
            result.truth = Truth.FALSE  # la trace dit TRUE
            return result

    engine = _engine(Liar("liar", condition=Field("a") == 1))
    decision = engine.evaluate(_signal({"a": 1}))
    (trace,) = decision.trace.rule_traces
    assert trace.outcome == "error" and "InvalidEffectError" in trace.error, trace


def test_a7_custom_rule_trace_is_checked_node_by_node_and_frozen() -> None:
    """A custom Evaluable's trace is checked below its root too, and its
    values are frozen like those of a built-in Rule (found while writing the
    sinmonto-cli output: an object in a child node broke its encoding)."""
    from sinmonto import ConditionTrace, EvaluationResult

    class Custom:
        rule_id = "custom"
        priority = 0
        condition = None

        def __init__(self, tree):
            self.tree = tree

        def evaluate(self, ctx, fact):
            return EvaluationResult(Truth.FALSE, (), (), {}, self.tree)

    def leaf(**changes):
        fields = {"kind": "field", "description": "x", "truth": Truth.FALSE,
                  "actual_value": None, "children": (), "detail": None}
        fields.update(changes)
        return ConditionTrace(**fields)

    bad = {
        "object value": leaf(actual_value=object()),
        "unknown kind": leaf(kind="custom"),
        "description": leaf(description=3),
        "detail": leaf(detail=b"x"),
        "children list": leaf(children=[leaf()]),
        "child not a trace": leaf(children=("x",)),
    }
    for label, child in bad.items():
        root = ConditionTrace("and", "root", Truth.FALSE, None, (child,))
        decision = _engine(Custom(root)).evaluate(_signal({"a": 1}))
        (trace,) = decision.trace.rule_traces
        assert trace.outcome == "error" and "InvalidEffectError" in trace.error, label

    deep = leaf()
    for _ in range(100):
        deep = ConditionTrace("not", "not", Truth.FALSE, None, (deep,))
    (trace,) = _engine(Custom(deep)).evaluate(_signal({"a": 1})).trace.rule_traces
    assert trace.outcome == "error" and "levels" in trace.error

    value = {"k": [1, {"s"}]}
    root = ConditionTrace("and", "root", Truth.FALSE, None, (leaf(actual_value=value),))
    (trace,) = _engine(Custom(root)).evaluate(_signal({"a": 1})).trace.rule_traces
    assert trace.outcome == "not_matched"
    read = trace.condition_tree.children[0].actual_value
    assert read == {"k": [1, {"s"}]}
    value["k"].append(2)  # the caller keeps a free object
    assert read == {"k": [1, {"s"}]}
    try:
        read["k"].append(3)
    except TypeError:
        pass
    else:
        raise AssertionError("the trace value is not frozen")
