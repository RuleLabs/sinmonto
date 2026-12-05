"""End-to-end integration example: DSL -> Engine -> Decision & Trace.

Scenario: a policy for the tool calls of an AI agent. The rules decide;
the application that runs the agent applies the effects.

Runs directly from anywhere in the cloned repository:
    python3 examples/end_to_end.py
"""

import sys
from pathlib import Path

# Lets you run this file directly (python3 examples/end_to_end.py)
# without installing the package: adds the repository root to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decimal import Decimal
from uuid import uuid4

# Imports from the official public surface (__init__.py): it is the only
# guaranteed import path (see docs/core-spec.md). This example therefore
# uses plain `assert` statements rather than an internal import. Found in
# review (Qwen), 2026-08.
from sinmonto import (
    DecisionEngine,
    Effect,
    Fact,
    Field,
    ManualClock,
    Signal,
    rule,
)


def run_full_integration_test():
    # 1. Set up the clock and the engine
    clock = ManualClock(Decimal("1700000000.0"))
    engine = DecisionEngine(clock=clock)

    # 2. Define the rules with the DSL and the @rule decorator
    # Rule 1: a destructive shell command needs a human approval (high priority)
    @rule(
        name="approve_destructive_commands",
        priority=100,
        condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
        engine=engine,
    )
    def require_approval(ctx, fact):
        # Action: produces an effect and stores a variable in the context
        return [
            Effect("REQUIRE_APPROVAL", {"reason": "destructive_shell_command"},
                   "approve_destructive_commands"),
            {"pending_approvals": 1},
        ]

    # Rule 2: read-only calls go through without asking (medium priority)
    @rule(
        name="allow_read_only",
        priority=50,
        condition=Field("risk") == "read_only",
        engine=engine,
    )
    def allow_read_only(ctx, fact):
        return Effect("ALLOW", {}, "allow_read_only")

    # Rule 3: a failing rule to test error isolation (rule_error_policy="continue")
    @rule(
        name="buggy_rule",
        priority=10,
        condition=Field("tool") == "shell",
        engine=engine,
    )
    def crash_action(ctx, fact):
        raise RuntimeError("Unexpected bug in the policy logic")

    # 3. Lock / compile the configuration
    engine.compile()

    # 4. Prepare the input Fact and Signal
    fact_data = Fact(
        fact_id=uuid4(),
        entity_id="agent_7",
        fact_type="tool_call",
        _payload={"tool": "shell", "command": "rm -rf ./build", "risk": "destructive"},
        timestamp=clock.now(),
    )
    signal = Signal(
        signal_id=uuid4(),
        fact=fact_data,
        signal_type="tool_call_requested",
        timestamp=clock.now(),
    )

    # 5. The engine evaluates the Signal
    decision = engine.evaluate(signal)

    # -----------------------------------------------------------------------
    # Checks and assertions
    # -----------------------------------------------------------------------

    # A. The overall decision reports that an isolated error occurred
    assert decision.has_errors is True, "has_errors must be True after buggy_rule crashes"

    # B. The effects produced by the valid rule are present
    assert len(decision.effects) == 1, "Exactly one valid effect must be kept"
    assert decision.effects[0].effect_type == "REQUIRE_APPROVAL"
    assert decision.effects[0].payload["reason"] == "destructive_shell_command"

    # C. Audit the decision trace (evaluation order follows the priorities)
    trace = decision.trace
    assert trace.evaluation_order == ("approve_destructive_commands", "allow_read_only", "buggy_rule")

    # D. Explainability: check the condition tree of approve_destructive_commands
    rule1_trace = [t for t in trace.rule_traces if t.rule_id == "approve_destructive_commands"][0]
    assert rule1_trace.matched is True
    assert rule1_trace.condition_tree.kind == "and"
    assert rule1_trace.condition_tree.children[0].actual_value == "shell"
    assert rule1_trace.condition_tree.children[1].actual_value == "destructive"

    # E. Explainability: check the failed condition on allow_read_only
    rule2_trace = [t for t in trace.rule_traces if t.rule_id == "allow_read_only"][0]
    assert rule2_trace.matched is False
    assert rule2_trace.condition_tree.actual_value == "destructive"


if __name__ == "__main__":
    print("Running the end-to-end integration test...")
    run_full_integration_test()
    print("  ok: full cycle DSL -> Engine -> Decision & Trace")
