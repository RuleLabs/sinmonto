"""End-to-end integration example: schema -> DSL -> Engine -> Decision & Trace.

Scenario: a policy for the tool calls of an AI agent. The rules decide;
the application that runs the agent applies the effects, and treats a
decision that has errors or unknown conditions as a refusal (fail closed).

Runs directly from anywhere in the cloned repository:
    python3 examples/end_to_end.py
"""

import sys
from pathlib import Path

# Lets you run this file directly (python3 examples/end_to_end.py)
# without installing the package: adds the repository root to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decimal import Decimal
from uuid import UUID

# Imports from the official public surface (__init__.py): it is the only
# guaranteed import path (see docs/core-spec.md).
from sinmonto import (
    DecisionEngine,
    Effect,
    Fact,
    FactSchema,
    Field,
    ManualClock,
    Signal,
    Truth,
    codec,
    rule,
)

TOOL_CALL = FactSchema(
    "tool_call",
    required={"tool": "text", "command": "text"},
    optional={"risk": "text"},
)


def build_engine(clock):
    engine = DecisionEngine(clock=clock, schemas=[TOOL_CALL])

    # Rule 1: a destructive shell command needs a human approval (high priority).
    # on= limits the rule to tool_call facts; emits= and writes= declare what
    # it may produce, and the engine checks it.
    @rule(
        name="approve_destructive_commands",
        priority=100,
        condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
        engine=engine,
        on="tool_call",
        emits="REQUIRE_APPROVAL",
        writes="pending_approvals",
    )
    def require_approval(ctx, fact):
        return [
            Effect("REQUIRE_APPROVAL", {"reason": "destructive_shell_command"},
                   "approve_destructive_commands"),
            {"pending_approvals": ctx.get("pending_approvals", 0) + 1},
        ]

    # Rule 2: read-only calls go through without asking (medium priority).
    @rule(name="allow_read_only", priority=50, condition=Field("risk") == "read_only",
          engine=engine, on="tool_call", emits="ALLOW", writes=())
    def allow_read_only(ctx, fact):
        return Effect("ALLOW", {}, "allow_read_only")

    # Rule 3: a failing rule, to show error isolation (rule_error_policy="continue").
    @rule(name="buggy_rule", priority=10, condition=Field("tool") == "shell",
          engine=engine, on="tool_call")
    def crash_action(ctx, fact):
        raise RuntimeError("Unexpected bug in the policy logic")

    engine.compile()
    return engine


def tool_call(n, clock, payload):
    fact = Fact(fact_id=UUID(int=n), entity_id="agent_7", fact_type="tool_call",
                _payload=payload, timestamp=clock.now())
    return Signal(signal_id=UUID(int=1000 + n), fact=fact,
                  signal_type="tool_call_requested", timestamp=clock.now())


def run_full_integration_test():
    clock = ManualClock(Decimal("1700000000.0"))
    engine = build_engine(clock)

    # Every condition of every rule is known at compile time to be able to be
    # true and false; "risk" is optional, so the conditions on it may also be
    # unknown (the field can be missing).
    analysis = engine.analysis()
    assert analysis["approve_destructive_commands"] == {Truth.TRUE, Truth.FALSE, Truth.UNKNOWN}

    # --- 1. A destructive command --------------------------------------------
    decision = engine.evaluate(tool_call(1, clock, {
        "tool": "shell", "command": "rm -rf ./build", "risk": "destructive"}))

    # A. The overall decision reports that an isolated error occurred
    assert decision.has_errors is True, "has_errors must be True after buggy_rule crashes"
    assert decision.has_unknowns is False

    # B. The effects produced by the valid rule are present
    assert [e.effect_type for e in decision.effects] == ["REQUIRE_APPROVAL"]
    assert decision.effects[0].payload["reason"] == "destructive_shell_command"

    # C. Audit the decision trace (evaluation order follows the priorities)
    trace = decision.trace
    assert trace.evaluation_order == (
        "approve_destructive_commands", "allow_read_only", "buggy_rule")
    outcomes = {t.rule_id: t.outcome for t in trace.rule_traces}
    assert outcomes == {"approve_destructive_commands": "matched",
                        "allow_read_only": "not_matched", "buggy_rule": "error"}

    # D. Explainability: the condition tree of approve_destructive_commands
    rule1 = trace.rule_traces[0]
    assert rule1.condition_tree.kind == "and"
    assert [c.actual_value for c in rule1.condition_tree.children] == ["shell", "destructive"]

    # E. The failing rule is traced with its error
    assert trace.rule_traces[2].error == "RuntimeError: Unexpected bug in the policy logic"

    # --- 2. A call without "risk": the conditions on it are unknown ------------
    decision = engine.evaluate(tool_call(2, clock, {"tool": "shell", "command": "ls"}))
    assert decision.effects == ()
    assert decision.has_unknowns is True
    assert [t.rule_id for t in decision.unknown_rules] == [
        "approve_destructive_commands", "allow_read_only"]
    assert decision.unknown_rules[0].condition_tree.children[1].detail == (
        "field 'risk' is missing")
    # The application fails closed: errors or unknowns mean "refuse".
    refused = decision.has_errors or decision.has_unknowns
    assert refused

    # --- 3. Same inputs, same engine: same decision, same trace_id ------------
    replay = build_engine(ManualClock(Decimal("1700000000.0")))
    first = replay.evaluate(tool_call(1, clock, {
        "tool": "shell", "command": "rm -rf ./build", "risk": "destructive"}))
    assert first.trace.trace_id == build_engine(ManualClock(Decimal("1700000000.0"))).evaluate(
        tool_call(1, clock, {"tool": "shell", "command": "rm -rf ./build",
                             "risk": "destructive"})).trace.trace_id

    # --- 4. Export: the canonical encoding round-trips exactly -----------------
    text = codec.encode(first.effects[0].payload)
    assert codec.decode(text) == {"reason": "destructive_shell_command"}


if __name__ == "__main__":
    print("Running the end-to-end integration test...")
    run_full_integration_test()
    print("  ok: full cycle schema -> DSL -> Engine -> Decision & Trace")
