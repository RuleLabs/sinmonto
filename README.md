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
- **Native explainability:** a decision includes a trace tree, with the
  values observed, rather than a log added after the fact.
- **Honest logic:** a question without an answer (a missing field, a NaN,
  values that cannot be compared) is `UNKNOWN`, never silently false. A rule
  fires only when its condition is `TRUE`, and the decision says when a rule
  could not be decided.
- **Effects as data:** rules describe `Effect` values; they do not perform
  network calls or database writes. An application-owned executor applies
  effects.
- **Context per entity, saved atomically:** the context store carries an
  entity's state from one evaluation to the next; an evaluation saves one new
  version per entity it touched, all at once or not at all. The default
  stores are in-memory and are not durable.
- **Deterministic evaluation:** with the same inputs and rule-registration
  order, matches, effects, evaluation order, contexts, traces and
  `trace_id` are identical, whatever the hash seed or the platform.
- **Exact values:** a closed set of value types, compared exactly, with a
  canonical text encoding (`sinmonto.codec`).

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
    on="tool_call",
    condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
    emits=["REQUIRE_APPROVAL"],
    engine=engine,
)
def require_approval(ctx, fact):
    return Effect(
        "REQUIRE_APPROVAL",
        {"command": fact.payload["command"]},
        "approve_destructive_commands",
    )

engine.compile()

def tool_call(payload):
    fact = Fact(
        fact_id=uuid4(),
        entity_id="agent_7",
        fact_type="tool_call",
        _payload=payload,
        timestamp=Decimal("0"),
    )
    return Signal(
        signal_id=uuid4(),
        fact=fact,
        signal_type="tool_call_requested",
        timestamp=Decimal("0"),
    )

decision = engine.evaluate(
    tool_call({"tool": "shell", "command": "rm -rf ./build", "risk": "destructive"})
)
print([effect.effect_type for effect in decision.effects])
# ['REQUIRE_APPROVAL']

trace = decision.trace.rule_traces[0]
print(trace.outcome, "|", trace.condition_tree.description, "->", trace.condition_tree.truth.value)
# matched | AND -> true

decision = engine.evaluate(tool_call({"tool": "shell", "command": "ls"}))
print(decision.effects, decision.has_unknowns)
# () True
print(decision.unknown_rules[0].condition_tree.children[1].detail)
# field 'risk' is missing
```

The `DecisionEngine` must be compiled before evaluation. A second signal for
`agent_7` reuses that entity's context. The rule only describes the decision:
the application that runs the agent applies `REQUIRE_APPROVAL`, for example
by asking a human before running the command.

The second call carries no `risk` field: the rule cannot be decided, so it
does not fire, and the decision reports it. A guardrail that must fail closed
treats `decision.has_errors or decision.has_unknowns` as a refusal. See
[`examples/end_to_end.py`](./examples/end_to_end.py) for a larger scenario
and [`docs/usage.md`](./docs/usage.md) for rules from other domains.

## Definitions and trust boundaries

- Rule actions are trusted code, run in the engine's process: the Core does
  not sandbox them. Process isolation, as in `sinmonto-mcp`, is the boundary
  against hostile code.
- The default stores are not persistent: `InMemoryContextStore` never evicts
  a context (evicting one would restart its entity at version 1), and
  `InMemoryFactStore` keeps at most `max_facts` facts (100,000 by default).
  Durable storage belongs to adapters such as `sinmonto-sqlite`.
- The fact store is the log of the facts evaluated; it is not part of the
  atomic save of contexts.
- Time windows, state machines and `engine.replay()` are not part of this
  release.

Section 9 of [`docs/core-spec.md`](./docs/core-spec.md) gives the details.
See [`docs/core-spec.md`](./docs/core-spec.md) for the Core contract,
[`docs/production.md`](./docs/production.md) for integration guarantees and
responsibilities, [`docs/benchmarks/latest.md`](./docs/benchmarks/latest.md)
for measured performance, and
[`docs/migration-0.2.md`](./docs/migration-0.2.md) to upgrade from 0.1.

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
