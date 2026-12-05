# sinmonto

*[Version française](./docs/fr/README.md)*

[![tests](https://github.com/RuleLabs/sinmonto/actions/workflows/tests.yml/badge.svg)](https://github.com/RuleLabs/sinmonto/actions/workflows/tests.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](pyproject.toml)

Explainable, deterministic event-driven decision engine, in pure Python —
zero runtime dependencies.

The name comes from Fon *Sɛ́n mɔto* (“rule engine”). Each decision carries
an explanation of rule matching, evaluation order and the values observed at
evaluation time.

Typical uses include guardrails for the tool calls of AI agents, security
and access policies, operations and IoT alerting, and e-commerce or payment
rules.

**License:** open source under the [Apache License 2.0](./LICENSE); see
[License](#license).

## Why

- **Zero runtime dependencies:** no runtime dependency tree to review.
- **Native explainability:** a decision includes a trace tree rather than a
  log added after the fact.
- **Effects as data:** rules describe `Effect` values; they do not perform
  network calls or database writes. An application-owned executor applies
  effects.
- **Context per entity:** the context store carries an entity's state from
  one evaluation to the next. The default stores are in-memory and are not
  durable.
- **Deterministic evaluation:** with the same inputs and rule-registration
  order, rule matches, effects, evaluation order and context state are
  deterministic. `DecisionTrace.trace_id` is a newly generated UUID and is
  excluded from this guarantee.

## Installation

From PyPI:

```bash
python -m pip install sinmonto
```

Or from a clone of the repository:

```bash
git clone https://github.com/RuleLabs/sinmonto.git
cd sinmonto
python -m pip install .
```

## Example

```python
from decimal import Decimal
from uuid import uuid4

from sinmonto import DecisionEngine, Effect, Fact, Field, Signal, rule

engine = DecisionEngine()

@rule(
    name="approve_destructive_commands",
    priority=100,
    condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
    engine=engine,
)
def require_approval(ctx, fact):
    return Effect(
        "REQUIRE_APPROVAL",
        {"command": fact.payload["command"]},
        "approve_destructive_commands",
    )

engine.compile()

fact = Fact(
    fact_id=uuid4(),
    entity_id="agent_7",
    fact_type="tool_call",
    _payload={"tool": "shell", "command": "rm -rf ./build", "risk": "destructive"},
    timestamp=Decimal("0"),
)
signal = Signal(
    signal_id=uuid4(),
    fact=fact,
    signal_type="tool_call_requested",
    timestamp=Decimal("0"),
)

decision = engine.evaluate(signal)

print(decision.effects)
# (Effect(effect_type='REQUIRE_APPROVAL', payload={'command': 'rm -rf ./build'}, rule_id='approve_destructive_commands'),)

trace = decision.trace.rule_traces[0]
print(trace.condition_tree.description, "->", trace.condition_tree.result)
# AND -> True
```

The `DecisionEngine` must be compiled before evaluation. A second signal for
`agent_7` reuses that entity's context. The rule only describes the decision:
the application that runs the agent applies `REQUIRE_APPROVAL`, for example
by asking a human before running the command. See
[`examples/end_to_end.py`](./examples/end_to_end.py) for a larger scenario and
[`docs/usage.md`](./docs/usage.md) for rules from other domains.

## Known limitations

- `RuleTrace.duration_ms` is always `Decimal("0")`; execution time
  is not measured.
- Chained `AND`/`OR` conditions remain nested in the trace; evaluation and
  short-circuiting still work.
- The default stores are not persistent: `InMemoryContextStore` has no size
  limit or eviction, and `InMemoryFactStore` keeps at most `max_facts` facts
  (100,000 by default). They are not suitable as durable storage for
  long-running production workloads without an application-managed adapter.
- A cascade is not one transaction: each hop commits its own context.
- There are no time windows, state transitions, or `engine.replay()` in this
  release.
- Opaque mutable objects nested inside a frozen value are copied but are not
  recursively frozen by Sinmonto; callers should avoid mutating them.
- The JSON encoder does not serialize `set` or `frozenset` values.
- The static-import check for offline Core imports is an AST test, not a proof
  against all dynamic imports or runtime network access.

The full list, each with the test that shows the behavior, is in section 8
of [`docs/core-spec.md`](./docs/core-spec.md).

See [`docs/core-spec.md`](./docs/core-spec.md) for the Core contract,
[`docs/production.md`](./docs/production.md) for integration guarantees and
responsibilities, and [`docs/benchmarks/latest.md`](./docs/benchmarks/latest.md)
for measured performance.

## Using sinmonto

Start with [`docs/usage.md`](./docs/usage.md) if you are using the library in
an application. To report a bug or follow core development, read
[`CONTRIBUTING.md`](./CONTRIBUTING.md) and [`AGENTS.md`](./AGENTS.md).

## License

`sinmonto` is open source under the [Apache License 2.0](./LICENSE). You may
use it, including in production and for commercial work, modify it and
redistribute it, at no cost. If you redistribute it, keep the license and the
copyright notice, and mark the files you changed. It comes without warranty.
Copyright 2026 Clarel Gnimadi.

The project does not accept code contributions: report bugs through issues
(see [`CONTRIBUTING.md`](./CONTRIBUTING.md)) and security vulnerabilities
privately (see [`SECURITY.md`](./SECURITY.md)). Use of the name is described
in [`TRADEMARK.md`](./TRADEMARK.md).
