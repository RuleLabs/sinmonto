# Using sinmonto from an application

This guide is for application code that uses Sinmonto, not for modifying the
Core. It describes the `0.2.0` contract; to upgrade from 0.1, read
[`migration-0.2.md`](migration-0.2.md). Before depending on a specific
installed version, check `sinmonto.__version__`.

Use imports from the package root only (`from sinmonto import ...`, which
includes the module `codec`). `sinmonto.__all__` is the public API surface;
internal modules such as `sinmonto._engine` are not a stable contract.

## 1. Minimal decision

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
    writes=["destructive_attempts"],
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
    print(trace.rule_id, trace.outcome, trace.condition_tree.description)

print(decision.context_version)
```

It prints:

```text
REQUIRE_APPROVAL {'command': 'rm -rf ./build'}
approve_destructive_commands matched AND
1
```

The engine must be compiled before `evaluate()`. After compilation, adding a
rule raises `EngineAlreadyCompiledError`. `on="tool_call"` restricts the rule
to facts of that type; `emits` and `writes` declare what it may produce, and
the engine checks them each time it fires. The `destructive_attempts` delta is
kept in the context of `agent_7` for its next evaluation, which starts from
version 1.

### Rules from other domains

The engine does not depend on a domain: a rule is a condition on the fields of
a fact and an action that describes the result. One engine can hold rules from
several domains. Give each rule the fact types it is about with `on=`: a fact
is then evaluated against the rules of its own type only.

```python
from decimal import Decimal
from uuid import uuid4

from sinmonto import DecisionEngine, Effect, Fact, Field, Rule, Signal

engine = DecisionEngine()

# AI agents: a destructive shell command waits for a human.
engine.add_rule(Rule(
    "approve_destructive_commands", on="tool_call",
    condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
    action=lambda ctx, fact: Effect("REQUIRE_APPROVAL", {}, "approve_destructive_commands"),
))
# Operations and IoT: a sensor reading above its threshold raises an alert.
engine.add_rule(Rule(
    "overheating", on="sensor_reading",
    condition=Field("temperature_c") > 80,
    action=lambda ctx, fact: Effect("ALERT", {}, "overheating"),
))
# Security: an account is locked after too many failed logins.
engine.add_rule(Rule(
    "too_many_failed_logins", on="login_report",
    condition=Field("failed_logins") >= 5,
    action=lambda ctx, fact: Effect("LOCK_ACCOUNT", {}, "too_many_failed_logins"),
))
# Payments: a large amount on a standard account is reviewed.
engine.add_rule(Rule(
    "high_amount_review", on="payment",
    condition=(Field("amount") > 1000) & (Field("vip") == False),
    action=lambda ctx, fact: Effect("REVIEW_TRANSACTION", {}, "high_amount_review"),
))
engine.compile()

events = [
    ("agent_7", "tool_call", {"tool": "shell", "command": "rm -rf ./build", "risk": "destructive"}),
    ("pump_3", "sensor_reading", {"temperature_c": 92}),
    ("user_42", "login_report", {"failed_logins": 6}),
    ("order_981", "payment", {"amount": 2500, "vip": False}),
]
for entity_id, fact_type, payload in events:
    fact = Fact(uuid4(), entity_id, fact_type, payload, Decimal("0"))
    decision = engine.evaluate(Signal(uuid4(), fact, fact_type, Decimal("0")))
    print(entity_id, [effect.effect_type for effect in decision.effects], decision.has_unknowns)
```

It prints:

```text
agent_7 ['REQUIRE_APPROVAL'] False
pump_3 ['ALERT'] False
user_42 ['LOCK_ACCOUNT'] False
order_981 ['REVIEW_TRANSACTION'] False
```

Without `on=`, each fact would also be evaluated against the three other
rules, whose fields it lacks: those conditions are `UNKNOWN` (section 2), and
every decision would report unknowns. Applying the effects stays with the
application: it asks a human, sends the alert, locks the account or queues
the review.

## 2. Facts, signals and conditions

A `Fact` describes information; a `Signal` starts an evaluation. The payload
of a `Fact` or an `Effect` is a mapping of values of the value universe
(section 3). Every field is checked at construction: identifiers are
`uuid.UUID`, names are non-empty strings, timestamps are finite `Decimal`
values; a wrong type raises `TypeError`, a wrong value `ValueError`. A signal
may carry a fact; its `entity_id` is then taken from the fact. A signal
without a fact (a timer) needs an explicit `entity_id`. The context is scoped
to the entity, not to the Python object.

Conditions are built from `Field` expressions:

```python
from sinmonto import Field

Field("amount") > 1000
Field("amount") >= 1000
Field("status") == "open"
Field("status") != "closed"
Field("country").in_(("BJ", "TG", "CI"))
Field("coupon").exists()
(Field("amount") > 1000) & (Field("vip") == False)
(Field("amount") > 5000) | (Field("risk") == "high")
~(Field("test") == True)
```

Use `&`, `|` and `~`; Python's `and`, `or` and `not` are not substitutes for
those operators. A condition evaluates to a `Truth`: `TRUE`, `FALSE` or
`UNKNOWN`. `UNKNOWN` means the question has no answer on this fact: the field
is missing, the values cannot be compared (a text against a number), or a NaN
is involved. A rule fires only when its condition is `TRUE`. `AND`, `OR` and
`NOT` follow the strong Kleene tables: `FALSE AND UNKNOWN` is `FALSE`,
`TRUE OR UNKNOWN` is `TRUE`, `NOT UNKNOWN` is `UNKNOWN`. `exists()` is never
`UNKNOWN`.

Say what a missing field means:

```python
from decimal import Decimal
from uuid import uuid4

from sinmonto import Fact, Field

fact = Fact(uuid4(), "order_981", "payment", {"amount": 2500}, Decimal("0"))
for condition in (
    Field("amount") > 1000,
    Field("vip") == False,
    Field("vip").exists() & (Field("vip") == False),
    ~Field("vip").exists() | (Field("vip") != True),
):
    trace = condition.evaluate(fact)
    print(trace.description, "->", trace.truth.value)
```

It prints:

```text
amount gt 1000 -> true
vip eq False -> unknown
AND -> false
OR -> true
```

The third condition reads "present and false", the fourth "missing or not
true". A `Truth` is not a bool: `if trace.truth:` raises `TypeError`; compare
with `Truth.TRUE`.

Equality and order are the engine's, not Python's: values of different sorts
are different (`True == 1` is `FALSE`); numbers compare by exact value across
`int`, `float` and `Decimal` (`Decimal("0.1") == 0.1` is `FALSE`, because the
float is a binary fraction); an order comparison is defined within numbers,
texts, bytes, dates and instants, and is `UNKNOWN` between different sorts.

A reference is a value of the universe without NaN, checked and frozen at
construction (`InvalidConditionError` otherwise). `in_()` takes a list, a
tuple, a set or a frozenset; a string is refused. An order comparison needs a
reference that has an order. `AND` inside `AND` and `OR` inside `OR` are
flattened: `a & b & c` is one `AND` with three children. A condition is at
most 100 levels deep. The empty `AND` is `TRUE`, the empty `OR` is `FALSE`;
`NOT` takes exactly one condition. See [`core-spec.md`](core-spec.md) for the
exact tables.

## 3. Values and serialization

Payloads, contexts and references hold values of a closed universe:
`None`, `bool`, `int` (at most 2000 bits), `float`, `Decimal`, `str`,
`bytes`, `uuid.UUID`, `datetime.date`, `datetime.datetime` with a time zone,
and any mapping, `list`, `tuple`, `set` or `frozenset` of these, at most 100
containers deep. Types are exact: a subclass (an `IntEnum` member, a `str`
subclass) is refused. A value outside the universe raises `TypeError` with
its path; a naive datetime, a cyclic or too deep structure, a NaN set element
or key raise `ValueError`. An aware datetime keeps its UTC offset, not its
zone name.

What you pass in stays yours and remains mutable. What you read back from a
`Fact`, an `Effect`, a `FrozenContext` or a trace is frozen: mutating it
raises `TypeError` (copy it first with `dict(...)` or `list(...)`), and a
`set` reads back as a `frozenset`. A rule receives the context as fresh
mutable `dict`, `list` and `set` values.

`sinmonto.codec` encodes any value of the universe as canonical JSON text and
reads it back exactly:

```python
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sinmonto import codec

value = {"amount": Decimal("12.50"), "tags": {"vip", "new"}, "day": date(2026, 12, 11),
         "at": datetime(2026, 12, 11, 9, 30, tzinfo=timezone.utc), "id": UUID(int=1)}
text = codec.encode(value)
print(text)
assert codec.decode(text) == value
```

It prints (on one line):

```text
{"t":"dict","v":[["amount",{"t":"decimal","v":"12.50"}],["tags",{"t":"set","v":["new","vip"]}],["day",{"t":"date","v":"2026-12-11"}],["at",{"t":"datetime","v":"2026-12-11T09:30:00.000000+00:00"}],["id",{"t":"uuid","v":"00000000-0000-0000-0000-000000000001"}]]}
```

The encoding is unique: equal values give the same text, and `decode()`
refuses text that `encode()` would not write (`codec.CodecError`). The
format is specified, with test vectors, in
[`codec-format.md`](codec-format.md). Decisions and traces are not values:
build the record you store from their fields (`Truth.value`, `str()` of a
UUID, `codec.encode()` of a value). `copy`, `deepcopy` and `pickle` work on
the Core objects.

## 4. Rule action return values

An action has the shape `action(ctx, fact)`. Return data describing the
result; do not execute side effects inside the rule.

| Return value | Meaning |
| --- | --- |
| `Effect(...)` | One effect to be handled by the caller |
| `Signal(...)` | A derived signal, handled by the cascade |
| `dict` | A context delta |
| `list` or `tuple` | A combination of supported effects, signals and dictionaries |
| `None` | A match without an effect or context delta |

Returning anything else, or an `EvaluationResult`, makes the rule fail with
`InvalidEffectError`. So does producing what the rule did not declare: an
effect type outside `emits`, a change to a context key outside `writes`, or
a derived signal with `derives=False`. So does putting in the context a value
outside the universe. With the default policy, a failing rule gets a
`RuleTrace` with `outcome="error"` and the message in `error`, the other
rules run, and `Decision.has_errors` is true. Nothing the failing rule did is
kept: its context changes, direct or returned, are rolled back. Direct calls
such as `requests.post(...)` or `db.save(...)` belong in an executor
controlled by the application.

Prefer returning a dictionary for context updates:

```python
def count_strikes(ctx, fact):
    return {"strike_count": ctx.get("strike_count", 0) + 1}
```

Calling `ctx.set()` directly also changes the context, like a returned
delta; the difference is visibility: a returned dictionary is the
`EvaluationResult.context_delta` of the rule.

## 5. Fact schemas

A `FactSchema` describes the payload of a fact type. A root fact that
violates its schema raises `FactSchemaError` before any rule runs. At
`compile()`, the conditions of the rules whose `on` types all have a schema
are checked against them.

```python
from sinmonto import DecisionEngine, FactSchema, Field, InvalidConditionError, Rule

schema = FactSchema("payment", required={"amount": "number"}, optional={"vip": "bool"})

engine = DecisionEngine(schemas=[schema])
engine.add_rule(Rule("big", on="payment", condition=Field("amount") > 1000))
engine.add_rule(Rule("vip", on="payment", condition=Field("vip") == True))
engine.compile()
print({rid: sorted(t.value for t in truths) for rid, truths in engine.analysis().items()})

engine = DecisionEngine(schemas=[schema])
engine.add_rule(Rule("typo", on="payment", condition=Field("amout") > 1000))
try:
    engine.compile()
except InvalidConditionError as exc:
    print(exc)
```

It prints:

```text
{'big': ['false', 'true'], 'vip': ['false', 'true', 'unknown']}
rule 'typo': field 'amout' is not declared in the schema of fact type 'payment' (did you mean 'amount'?)
```

`engine.analysis()` lists the truth values each condition can take on valid
facts: `amount` is required, so `big` is never `UNKNOWN`; `vip` is optional,
so `vip` can be. The analysis is sound: a value the condition can take is
always listed. A leaf that can never be `TRUE`, or never `FALSE`, on valid
facts (`Field("vip") == "yes"` on a boolean field) is refused at `compile()`.
Sorts are `null`, `bool`, `number`, `integer`, `text`, `bytes`, `uuid`, `day`,
`instant`, `sequence`, `set`, `mapping` and `any`; `extra="allow"` accepts
undeclared fields.

## 6. Decisions, traces and cascades

`Decision` carries the effects of every rule that fired, in evaluation
order; `context_version` (the version written for the root entity) and
`context_versions` (for each entity visited); `has_errors`; `has_unknowns` and
`unknown_rules`; and the `trace`. Each `RuleTrace` has an `outcome`:
`"matched"`, `"not_matched"`, `"unknown"` or `"error"`. The condition tree
shows the values read and, for an `UNKNOWN` field, why (`detail`). A
guardrail that must fail closed refuses when the decision is not fully
decided:

```python
def allowed(decision):
    if decision.has_errors or decision.has_unknowns:
        return False
    return not any(e.effect_type == "DENY" for e in decision.effects)
```

An action may return a `Signal` to start another hop. The engine processes
derived signals in FIFO order, in the same `evaluate()` call, up to
`max_derived_depth` (3 by default, set with `EngineConfig`). A signal beyond
it is dropped and listed with status `"dropped"`; `has_errors` is then true.
`decision.trace.hops` lists every signal of the cascade with its entity, its
depth and the version written, including hops where no rule fired, so
`len(decision.trace.hops) > 1` tells whether a cascade happened.

`trace_id` is deterministic: the same evaluation from the same stored state
with the same engine gives the same `trace_id`.

## 7. Context, atomicity and concurrency

During a cascade, each entity has one working context; at the end, the engine
saves one new version per entity visited, in one atomic
`ContextStore.save_all()`. If an exception reaches the caller, nothing is
saved, and a retry starts again from the same stored state.

The default context store is in-memory: it carries state between evaluations
while the process lives; it is not durable storage. Concurrent evaluations
that start from the same version of an entity cannot both save: the second
raises `StaleContextError`, whatever `rule_error_policy` is. Serialize the
operations of an entity, or catch `StaleContextError` and evaluate the signal
again; the retry re-runs the rules from the stored state. The engine does not
make external side effects transactional: execute effects after the decision,
with your own deduplication. See [`production.md`](production.md) for
concurrency, retention and storage responsibilities.

## 8. Inject time

For repeatable tests, pass a `ManualClock` and set its time explicitly with
`ManualClock.set(Decimal(...))`. Production code injects a clock suited to
the application: any object with a `now()` method returning a finite
`Decimal`. The Core does not call `time.time()`. After each hop, the engine
checks that `now()` does not go back for the entity of the hop (the same
instant is allowed); otherwise it raises `ClockError` whatever
`rule_error_policy` is, and nothing is saved. To replay a history with a
`ManualClock` set back in time, use a fresh context store.

## 9. Public API and next steps

The stable import surface is the 45-name `sinmonto.__all__`; import public
objects from `sinmonto`, not from underscored modules. See
[`core-spec.md`](core-spec.md) for the full public contract,
[`codec-format.md`](codec-format.md) for the encoding of values and
[`production.md`](production.md) for deployment considerations.
