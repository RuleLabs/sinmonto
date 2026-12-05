# Using sinmonto from an application

This guide is for application code that uses Sinmonto, not for modifying the
Core. It describes the `0.1.0` contract. Before depending on a specific
installed version, check `sinmonto.__version__`.

Use imports from the package root only. `sinmonto.__all__` is the public API
surface; internal modules such as `sinmonto._engine` are not a stable contract.

## 1. Minimal decision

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
    attempts = ctx.get("destructive_attempts", 0)
    return [
        Effect("REQUIRE_APPROVAL", {"command": fact.payload["command"]},
               "approve_destructive_commands"),
        {"destructive_attempts": attempts + 1},
    ]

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

for effect in decision.effects:
    print(effect.effect_type, dict(effect.payload))

for trace in decision.trace.rule_traces:
    print(trace.rule_id, trace.matched, trace.condition_tree.description)
```

The engine must be compiled before `evaluate()`. After compilation, adding a
rule raises `EngineAlreadyCompiledError`. The `destructive_attempts` delta is
kept in the context of `agent_7` for its next evaluation.

### Rules from other domains

The engine does not depend on a domain: a rule is a condition on the fields of
a fact and an action that describes the result. One engine can hold rules from
several domains; a fact that lacks a rule's fields simply does not match it.

```python
from decimal import Decimal
from uuid import uuid4

from sinmonto import DecisionEngine, Effect, Fact, Field, Rule, Signal

engine = DecisionEngine()

# AI agents: a destructive shell command waits for a human.
engine.add_rule(Rule(
    "approve_destructive_commands",
    condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
    action=lambda ctx, fact: Effect("REQUIRE_APPROVAL", {}, "approve_destructive_commands"),
))
# Operations and IoT: a sensor reading above its threshold raises an alert.
engine.add_rule(Rule(
    "overheating",
    condition=Field("temperature_c") > 80,
    action=lambda ctx, fact: Effect("ALERT", {}, "overheating"),
))
# Security: an account is locked after too many failed logins.
engine.add_rule(Rule(
    "too_many_failed_logins",
    condition=Field("failed_logins") >= 5,
    action=lambda ctx, fact: Effect("LOCK_ACCOUNT", {}, "too_many_failed_logins"),
))
# Payments: a large amount on a standard account is reviewed.
engine.add_rule(Rule(
    "high_amount_review",
    condition=(Field("amount") > 1000) & (Field("vip") == False),
    action=lambda ctx, fact: Effect("REVIEW_TRANSACTION", {}, "high_amount_review"),
))
engine.compile()

events = [
    ("agent_7", {"tool": "shell", "command": "rm -rf ./build", "risk": "destructive"}),
    ("pump_3", {"temperature_c": 92}),
    ("user_42", {"failed_logins": 6}),
    ("order_981", {"amount": 2500, "vip": False}),
]
for entity_id, payload in events:
    fact = Fact(uuid4(), entity_id, "event", payload, Decimal("0"))
    decision = engine.evaluate(Signal(uuid4(), fact, "event", Decimal("0")))
    print(entity_id, [effect.effect_type for effect in decision.effects])
```

It prints:

```text
agent_7 ['REQUIRE_APPROVAL']
pump_3 ['ALERT']
user_42 ['LOCK_ACCOUNT']
order_981 ['REVIEW_TRANSACTION']
```

Applying the effects stays with the application: it asks a human, sends the
alert, locks the account or queues the review.

## 2. Facts, signals and conditions

A `Fact` describes information; a `Signal` starts an evaluation. The payload
of a `Fact` or an `Effect` is a mapping (a `dict` in practice); any other type
raises `TypeError` at construction. A signal may carry a fact. If it does, `Signal.entity_id` can be derived from
`fact.entity_id`; otherwise the entity identifier must be supplied explicitly.
The context is scoped to the entity, not to the Python object instance.

Conditions are built from `Field` expressions:

```python
from sinmonto import Field

Field("amount") > 1000
Field("amount") >= 1000
Field("status") == "open"
Field("status") != "closed"
Field("country").in_(("BJ", "TG", "CI"))
(Field("amount") > 1000) & (Field("vip") == False)
(Field("amount") > 5000) | (Field("risk") == "high")
~(Field("test") == True)
```

Use `&`, `|` and `~` to build compound expressions; Python's `and`, `or` and
`not` are not substitutes for those operators. A `CompositeCondition` of kind
`"and"` or `"or"` with no children is valid: the empty `"and"` is true, the
empty `"or"` is false. `"not"` requires exactly one child; constructing it
with zero or several children raises `InvalidConditionError`. The composite `kind` is normalized to
lower case, so `"NOT"` behaves exactly like `"not"`. Condition descriptions in
the trace are deterministic: sets are rendered in a canonical order and an
object without a custom `__repr__` is described by its class name.

A missing field, or a `fact` value of `None`, evaluates as a non-match rather
than as an exception. Consult [`core-spec.md`](core-spec.md) for exact
condition and trace semantics.

## 3. Rule action return values

An action has the shape `action(ctx, fact)`. Return data describing the
result; do not execute side effects inside the rule.

| Return value | Meaning |
| --- | --- |
| `Effect(...)` | One effect to be handled by the caller |
| `Signal(...)` | A derived signal, handled by the cascade |
| `dict` | A context delta |
| `list` or `tuple` | A combination of supported effects, signals and dictionaries |
| `None` | A match without an effect or context delta |

Returning an unsupported value, or returning an `EvaluationResult` directly,
makes the rule raise `InvalidEffectError`. The engine handles it like any
failing rule: with the default policy the rule gets a `RuleTrace` whose
condition tree has kind `"error"`, and `Decision.has_errors` is true. The same applies to a rule that puts in the
context a value the Core cannot freeze: a structure that contains itself, an
object `copy.deepcopy` refuses (a lock, a generator), or a value nested more
than 99 levels deep (the context dictionary itself counts as one level; see
section 5). Direct calls such as `requests.post(...)` or `db.save(...)`
belong in an executor controlled by the application.

Prefer returning a dictionary for context updates:

```python
def count_strikes(ctx, fact):
    return {"strike_count": ctx.get("strike_count", 0) + 1}
```

Calling `ctx.set()` directly also changes the hop context, and the engine
commits that change at the end of the hop, like a returned delta. The
difference is visibility: a returned dictionary becomes the
`EvaluationResult.context_delta` that `Rule.evaluate()` returns, while a direct
`ctx.set()` does not appear there. The `Decision` shows neither; it carries
the resulting `context_version`. If a rule raises, every context change it
made, direct or returned, is rolled back.

## 4. Decisions, traces and cascades

`Decision` contains the effects, trace, error state and context version. The
trace contains condition evaluations and rule evaluation order, including
non-matching conditions. `Decision.context_version` denotes the final version
of the root entity's context after the cascade completes.

An action may return a `Signal` to start another cascade hop. The engine
processes derived signals in FIFO order and enforces `max_derived_depth`.
A cycle is therefore bounded by that configured depth; it is not a guarantee
of a transaction spanning every hop. Effects already described in a decision
are data for the caller, not automatically applied side effects.

`RuleTrace.duration_ms` is always `Decimal("0")`; it is not a timing
measurement. Chained `&` and `|` conditions remain nested in the trace rather
than flattened. Those limitations do not change the condition result or
short-circuit behavior. To detect a cascade, the recipe
`any(t.hop > 0 for t in decision.trace.rule_traces)` sees derived hops that
evaluated at least one rule; it misses a derived signal that triggered no
rule. See [`core-spec.md`](core-spec.md) section 8 for every known limitation.

## 5. Context immutability and serialization

The default context is in-memory. It carries state between evaluations for
the same entity while the process and store remain available; it is not durable
storage. `InMemoryContextStore` has no size limit or eviction;
`InMemoryFactStore` keeps at most `max_facts` facts (100,000 by default). See
[`production.md`](production.md) for concurrency, stale-version handling and
storage responsibilities.

`Fact.payload` and `Effect.payload` (from construction), `FrozenContext.values`
(after commit) and `ConditionTrace.actual_value` are deep-copied and frozen.
The dictionary you pass in stays yours and remains mutable. What you read back
is frozen:

- mutating a read value (`payload["items"].append(...)`, `values["k"] = ...`)
  raises `TypeError`; copy it first with `dict(...)` or `list(...)`;
- a `set` reads back as a `frozenset`; rules still receive a `set` from the
  context on the next evaluation;
- a structure that contains itself is rejected with `ValueError`;
- a payload or a context may hold at most 100 levels of nested containers
  (`dict`, `list`, `tuple`, `set`, `frozenset`), the top-level mapping
  included; deeper values are rejected with `ValueError`. An already frozen
  value placed in a new container counts with its own depth. The bound is
  fixed: it does not depend on the caller's stack.

Opaque mutable leaf objects (your own classes) are copied but not made
immutable by the Core. Avoid mutating such objects after placing them in a
payload.

`dataclasses.asdict()`, `copy.deepcopy()` and `pickle` work on `Fact`,
`Effect`, `FrozenContext` and `Decision`. The JSON encoder does not serialize
`set` and `frozenset` values, and a tuple becomes a JSON list; choose or write
an explicit serialization format for those values.

## 6. Concurrency and errors

Concurrent evaluations that try to save from the same stale context version
may raise `StaleContextError`. An application should either serialize
operations per entity or handle the stale result by retrying the operation
according to its own idempotency policy. The engine does not make external
side effects transactional and does not decide whether replaying an action is
safe. `StaleContextError` is not suppressed by `rule_error_policy`.

A cascade is not one transaction: each hop commits its context, so retrying a
signal after a failure in a derived hop replays hop 0 on top of the context
already saved.

`InMemoryFactStore` is outside the concurrency guarantee: a `query()` that runs
while another thread appends may raise `RuntimeError` or `KeyError`. Review
[`production.md`](production.md) before using the in-memory stores in a
concurrent service.

## 7. Inject time

For repeatable tests, pass a `ManualClock` and set its time explicitly with
`ManualClock.set(Decimal(...))`. Production code should inject a clock
appropriate to the application: any object with a `now()` method returning a
`Decimal`. The Core does not call `time.time()` directly. Before it saves a
context, `evaluate()` checks the injected clock: `now()` must return a finite
`Decimal` that does not go back in time for that entity (the same instant is
allowed). Otherwise it raises `ClockError` whatever `rule_error_policy` is, and
nothing is saved for that hop. To replay a history with a `ManualClock` set
back in time, use a fresh context store.

## 8. Public API and next steps

The stable import surface is the 39-name `sinmonto.__all__`; import public
objects from `sinmonto`, not from underscored modules. See
[`core-spec.md`](core-spec.md) for the full public contract and
[`production.md`](production.md) for deployment considerations.
