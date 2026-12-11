"""Tests nominaux pour sinmonto._trace : explicabilité native (0.2)."""

from __future__ import annotations

import uuid

from sinmonto._trace import OUTCOMES, ConditionTrace, DecisionTrace, HopTrace, RuleTrace
from sinmonto._truth import Truth


def test_condition_trace_tree_construction() -> None:
    leaf_true = ConditionTrace("field", "amount gt 1000", Truth.TRUE, actual_value=1500)
    leaf_unknown = ConditionTrace("field", "currency eq 'EUR'", Truth.UNKNOWN,
                                  detail="field 'currency' is missing")
    node = ConditionTrace("and", "AND", Truth.UNKNOWN, children=(leaf_true, leaf_unknown))
    assert node.truth is Truth.UNKNOWN
    assert len(node.children) == 2
    assert node.children[1].detail == "field 'currency' is missing"
    assert node.children[1].actual_value is None


def test_decision_trace_records_evaluation_order_and_hops() -> None:
    root = uuid.uuid4()
    rt = RuleTrace(
        rule_id="high_risk",
        outcome="matched",
        condition_tree=ConditionTrace("field", "score gt 80", Truth.TRUE, actual_value=85),
        hop=0,
        entity_id="user:1",
        trigger_signal_id=root,
    )
    hop = HopTrace(root, "user:1", 0, None, "evaluated", 1)
    dt = DecisionTrace(
        trace_id=uuid.uuid4(),
        signal_id=root,
        entity_id="user:1",
        rule_traces=(rt,),
        hops=(hop,),
        context_version=1,
        evaluation_order=("high_risk",),
    )
    assert dt.evaluation_order == ("high_risk",)
    assert dt.rule_traces[0].outcome == "matched"
    assert dt.rule_traces[0].error is None
    assert dt.hops[0].context_version == 1


def test_outcomes_are_the_four_documented_values() -> None:
    assert OUTCOMES == ("matched", "not_matched", "unknown", "error")
    error = RuleTrace("r1", "error", None, 0, "e", uuid.uuid4(), "RuntimeError: boom")
    assert error.condition_tree is None and error.error == "RuntimeError: boom"
