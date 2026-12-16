# Sinmonto Core public contract

*[Version française](./fr/core-spec.md)*

This document describes the observable behavior of the Python package
`sinmonto`, version 0.2. It describes the Core shipped by the repository; it
does not specify a platform, an effect executor or a particular storage
adapter. The changes from 0.1 are listed in the [migration guide](./migration-0.2.md).

## 1. Scope and public surface

The Core evaluates rules on signals and facts, keeps a context per entity
and returns a decision along with a trace. It does not execute the `Effect`
objects it produces: their handling belongs to the calling application.

The public Python contract is the `sinmonto.__all__` list, 45 names:

```python
__version__
EngineError
EngineConfigurationError
EngineNotCompiledError
EngineAlreadyCompiledError
DuplicateRuleError
InvalidConditionError
InvalidEffectError
EngineRuntimeError
RuleEvaluationError
ContextCorruptionError
ClockError
MaxDerivedDepthExceededError
StaleContextError
FactSchemaError
BackendError
Truth
Clock
ManualClock
Fact
Signal
Effect
Evaluable
EvaluationResult
Decision
EvaluationContext
FrozenContext
FactStore
InMemoryFactStore
ContextStore
InMemoryContextStore
ConditionTrace
RuleTrace
HopTrace
DecisionTrace
Field
FieldCondition
CompositeCondition
Rule
rule
FactSchema
AlphaIndex
EngineConfig
DecisionEngine
codec
```

Every name can be imported from `sinmonto`; `codec` is a public module
(`from sinmonto import codec`, or `import sinmonto.codec`). Modules and
objects not exposed by `__all__`, in particular those whose name starts with
`_`, are internal and are not a stable API.

`DecisionEngine(clock=None, fact_store=None, context_store=None, *,
config=None, schemas=None)`: the default clock is `ManualClock()` (not the
system clock), the default stores are `InMemoryFactStore` and
`InMemoryContextStore`, the default configuration is `EngineConfig()`.
`EngineConfig(rule_error_policy="continue", max_derived_depth=3)` is a frozen
dataclass: `rule_error_policy` is `"continue"`, `"fail_fast"` or
`"fail_loud"`, `max_derived_depth` an `int` >= 0; any other value raises
`EngineConfigurationError`. `schemas` is a list of `FactSchema`, at most one
per fact type (section 5).

## 2. Data model and rules

- `Fact(fact_id, entity_id, fact_type, _payload, timestamp, causality=())`:
  `fact_id` is a `uuid.UUID`, `entity_id` and `fact_type` non-empty strings,
  `timestamp` a finite `Decimal`, `causality` a sequence of UUIDs (stored as
  a tuple). The payload is a mapping of values of the universe (section 3),
  copied and deeply frozen, exposed as `payload`.
- `Signal(signal_id, fact, signal_type, timestamp, entity_id=None)`: with a
  fact, `entity_id` is taken from it when omitted and must equal it when
  given; without a fact (timer signal), `entity_id` is required.
- `Effect(effect_type, payload, rule_id)` describes an action to be executed
  outside the engine; its payload is frozen like a fact's.
- Every field is validated at construction: a wrong type raises `TypeError`,
  a wrong value (empty name, NaN or infinite timestamp, mismatched entity)
  raises `ValueError`.
- `Rule(rule_id, priority=0, condition=None, action=None, *, on=None,
  on_signal=None, emits=None, writes=None, derives=None)`. `priority` is an
  `int` (not a `bool`) within the signed 64-bit range. `action(ctx, fact)`
  runs only when the condition is `TRUE` and returns `None`, an `Effect`, a
  `Signal`, a `dict` of context deltas, or a list or tuple of these; any
  other return raises `InvalidEffectError`, an error of that rule.
- Scope: `on` (fact types) and `on_signal` (signal types) are a string or a
  collection of strings. A rule is a candidate only for a fact whose
  `fact_type` is in `on`, and only for a signal whose `signal_type` is in
  `on_signal`; `None` means every type. A rule with `on` is never a
  candidate for a signal without a fact. Outside its scope a rule is not
  evaluated and does not count.
- Declaration: `emits` (effect types), `writes` (context keys) and `derives`
  (whether derived signals are allowed). `None` means not declared. A rule
  whose action produces an effect type outside `emits`, changes a context key
  outside `writes` (a key added, removed or whose canonical encoding
  changed), or derives a signal while `derives=False` fails with
  `InvalidEffectError`: the engine handles it as any rule error, and nothing
  of that rule is kept.
- `@rule(name=..., priority=..., condition=..., engine=..., on=..., ...)`
  builds a `Rule` from a function and registers it when `engine` is given.
- `Evaluable` is the protocol of any rule object: `rule_id`, `priority`,
  `condition`, the optional `on`, `on_signal`, `emits`, `writes`, `derives`,
  and `evaluate(ctx, fact) -> EvaluationResult(truth, effects,
  derived_signals, context_delta, condition_trace)`. The engine checks the
  result: `truth` is a `Truth`, a non-`TRUE` result carries no effect,
  derived signal or delta, and the trace (if any) agrees with `truth` and
  is checked node by node: `ConditionTrace` nodes (at most 100 levels) of a
  documented kind, `str` texts, `Truth` values, and actual values of the
  universe, frozen as for a built-in `Rule`. A violation is an error of the
  rule (`InvalidEffectError`), handled by `rule_error_policy`.

Rule actions must be deterministic and free of external effects: return an
`Effect` and execute it in a separate component. Actions are trusted code
(section 9).

## 3. Value universe

The values accepted in a payload, a context and a condition reference form a
closed universe.

- Leaves (exact types; subclasses are refused): `None`, `bool`, `int` (at
  most 2000 bits), `float`, `Decimal`, `str`, `bytes`, `uuid.UUID`,
  `datetime.date`, `datetime.datetime` with a time zone.
- Containers: any `Mapping`, `list`, `tuple`, `set`, `frozenset` (and their
  subclasses), frozen into a canonical read-only form; at most 100 levels of
  nested containers, a top-level payload mapping included.
- A mapping key and a set element are hashable values. A frozen set (read
  from a payload or a context) is hashable, so a rule can use it there: in
  those positions, also inside a tuple, it is frozen as a `frozenset`, the
  only hashable set, and thaws back to a `frozenset`. A mapping or a list is
  refused there with `TypeError`.
- Anything else raises `TypeError`, with the path of the faulty value; an
  invalid value of a supported type raises `ValueError` (cyclic structure,
  too deep, integer too large, naive `datetime`, NaN as a set element or a
  mapping key).
- An aware `datetime` is frozen with a fixed UTC offset (`datetime.timezone`)
  valid at that instant: the time zone name is not kept, the offset is.

Sorts: null, bool, number (`int`, `float`, `Decimal`), text, bytes, uuid,
day (`date`), instant (`datetime`), sequence (`list`, `tuple`), set
(`set`, `frozenset`), mapping.

Equality (`==`, `!=`, `in_`), defined by the engine:

- values of different sorts are different: `True == 1` is `FALSE`, a day is
  never equal to an instant;
- numbers compare by exact real value: `1 == 1.0 == Decimal("1.00")`,
  `Decimal("0.1") != 0.1` (the float is a binary fraction), `-0.0 == 0`;
- NaN (float or `Decimal`, quiet or signaling) makes any comparison that
  involves it `UNKNOWN`, also inside a sequence or a mapping;
- a list equals a tuple element by element; sets and mappings compare as
  sets and by key;
- two instants are equal when they designate the same instant, whatever
  their offsets.

Order (`<`, `<=`, `>`, `>=`) is defined only within the orderable sorts:
number (exact, infinities included), text (code points), bytes
(lexicographic), day (calendar) and instant (chronological). Between two
different sorts, or for another sort, an order comparison is `UNKNOWN`. A
comparison never raises and does not depend on the decimal context of the
thread.

## 4. Conditions: three-valued logic

`Field(name)` builds elementary conditions: `==`, `!=`, `<`, `<=`, `>`,
`>=`, `in_(values)` and `exists()`. `FieldCondition(field_name, operator,
reference)` accepts `eq`, `ne`, `lt`, `le`, `gt`, `ge`, `in`, `exists` and the
aliases `neq`, `lte`, `gte` (normalized). The reference is validated and
frozen at construction (`InvalidConditionError` otherwise): it is a value of
the universe without NaN; an order comparison needs an orderable reference;
`in_` takes a list, tuple, set or frozenset (a string, bytes or mapping is
refused); `exists()` takes no reference.

A condition is evaluated to a `Truth`: `TRUE`, `FALSE` or `UNKNOWN` (strong
Kleene logic). `UNKNOWN` means the question has no answer on this fact:

| Leaf | `TRUE` | `FALSE` | `UNKNOWN` |
|---|---|---|---|
| `x == r` | equal | different | `x` missing, or NaN involved |
| `x != r` | `NOT (x == r)` | | |
| `x < r` etc. | relation holds | relation does not hold | `x` missing, sorts not orderable together, NaN |
| `x.in_(rs)` | equal to one of `rs` | different from all | `x` missing, or no `TRUE` and a NaN involved |
| `x.exists()` | `x` present | `x` missing | never |

`CompositeCondition(kind, children)`: `kind` is `"and"`, `"or"` or `"not"`
(normalized to lowercase); `NOT` has exactly one child. `&`, `|` and `~`
build them. Nested `AND` inside `AND` and `OR` inside `OR` are flattened at
construction: `a & b & c`, `a & (b & c)` and `(a & b) & c` are the same
condition. Evaluation follows the strong Kleene tables: `AND` is `FALSE` as
soon as a child is `FALSE`, `TRUE` when all are `TRUE`, `UNKNOWN` otherwise;
`OR` dually; `NOT` exchanges `TRUE` and `FALSE` and keeps `UNKNOWN`.
`AND()` is `TRUE`, `OR()` is `FALSE`. A condition is at most 100 levels deep
(a field condition counts as one level; flattening does not add levels); a
deeper one raises `InvalidConditionError` at construction, so compilation,
evaluation, analysis and traces never reach Python's recursion limit.
`AND` stops at the first `FALSE` child
and `OR` at the first `TRUE` child; `UNKNOWN` does not stop them, and the
short-circuit never changes the result.

Laws, checked by property tests on random conditions and facts of the whole
universe (`tests/test_p1_logic_properties.py`): commutativity, associativity,
distributivity, absorption, De Morgan, double negation; `x != r` is
`NOT (x == r)`; for an orderable reference, exactly one of `<`, `==`, `>` is
`TRUE` unless all are `UNKNOWN`; evaluation never raises.

A `Truth` is not a `bool`: `bool(Truth.FALSE)` raises `TypeError`. Compare it
with `Truth.TRUE` explicitly; `&`, `|` and `~` follow the Kleene tables.

A rule fires only when its condition is `TRUE`; a rule without a condition
is always `TRUE`. To write a condition on an optional field, use `exists()`
or scope the rule with `on=`: `Field("vip").exists() & (Field("vip") == True)`
is `FALSE`, not `UNKNOWN`, when `vip` is missing.

## 5. Fact schemas and compile-time analysis

`FactSchema(fact_type, required=None, optional=None, extra="forbid")`
describes the payload of one fact type. `required` and `optional` map field
names to a sort or a tuple of sorts: `"null"`, `"bool"`, `"number"` (never
NaN), `"integer"` (a number with an integral finite value), `"text"`,
`"bytes"`, `"uuid"`, `"day"`, `"instant"`, `"sequence"`, `"set"`,
`"mapping"`, `"any"`. `extra="forbid"` refuses an undeclared field;
`extra="allow"` accepts it with the sort `"any"`.

- At the start of `evaluate()`, the fact of the root signal is checked
  against the schema of its type. A violation raises `FactSchemaError` (a
  subclass of `EngineRuntimeError`, with `fact_type`, `field` and `problem`)
  before any rule runs: nothing is evaluated, recorded or saved, whatever the
  policy. A derived fact that violates its schema is an error of the rule
  that produced it.
- At `compile()`, the condition of every rule whose scope `on` only contains
  fact types with a schema is checked: a field not declared in a schema with
  `extra="forbid"` raises `InvalidConditionError` with the closest declared
  names; a leaf that can never be `TRUE`, or never be `FALSE`, on valid facts
  raises `InvalidConditionError`.
- `engine.analysis()` gives, for each rule, the set of truth values its
  condition can take on the valid facts of its scope. The analysis is sound:
  a value the condition can take is always listed. A listed value may be
  impossible because of correlations between values that the analysis does
  not track. Without a covering schema, every field may be missing or hold
  any value.

## 6. Evaluation and decision

Rules are registered (`add_rule`, or `@rule(engine=...)`), then `compile()`
is called once, then `evaluate(signal)`. Adding a rule after compilation, or
a second `compile()`, raises `EngineAlreadyCompiledError`; `evaluate()`,
`analysis()` or `fingerprint` before compilation raise
`EngineNotCompiledError`. `add_rule` checks the rule (`rule_id`, priority,
condition, scope and declaration) and raises `DuplicateRuleError` for a
`rule_id` already registered. `engine.rules` is a read-only mapping of the
registered rules, in registration order.

**Candidates.** At `compile()`, each condition is evaluated once on an empty
fact. If the result is not `FALSE`, the rule is a candidate for every fact
of its scope; otherwise it is indexed on the fields it references, and is a
candidate only for a fact that has one of them. A condition depends only on
the fields it references, so a rule left out is `FALSE` on that fact: the
candidates are exactly the rules that can be `TRUE` or `UNKNOWN`, plus some
that are `FALSE`. A rule with `on` is indexed under each of its fact types:
the candidates of a fact are looked up among the rules of its scope only, so
the cost of an evaluation follows the number of rules in scope, not the
number of rules compiled. The candidates of the scope are evaluated by
decreasing priority, then registration order. Only candidates appear in the
trace: a rule outside the scope of the fact, or left out by the index, has
no `RuleTrace`.

**Outcomes.** Each candidate gets a `RuleTrace` with `outcome`:
`"matched"` (`TRUE`: its action ran and its effects, deltas and derived
signals are kept), `"not_matched"` (`FALSE`), `"unknown"` (`UNKNOWN`: nothing
runs) or `"error"` (the rule raised; `error` holds the exception type and
message).

**Errors.** With `rule_error_policy="continue"`, a failing rule is traced and
the others run; with `"fail_fast"`, the remaining rules of the current hop
are skipped; with `"fail_loud"`, `RuleEvaluationError` (caused by the
original exception) reaches the caller. A failing rule never applies any part
of its work: the context of the hop is restored to its state before that
rule, even when the action changed it directly before raising. The context
produced by a rule is frozen after it: a value that cannot be frozen is an
error of that rule.

**Cascade.** Derived signals are processed in FIFO order in the same
`evaluate()` call: the root signal at depth 0, its derived signals at depth
1, and so on. A derived signal that would exceed `max_derived_depth` is
dropped and listed in `DecisionTrace.hops` with the status `"dropped"`;
`Decision.has_errors` becomes `True` (with `"fail_loud"`,
`MaxDerivedDepthExceededError` reaches the caller instead).

**Atomicity.** During a cascade, each entity has one working context: the
first hop on an entity reads its latest saved context
(`ContextStore.get_latest`), and later hops on the same entity continue from
the working context. `get_latest` must return `None` or a `FrozenContext` of
the requested entity; anything else raises `ContextCorruptionError`, whatever
the error policy. Deltas are visible to the following rules and hops of
that entity, never to other entities. At the end of the cascade, the engine
saves one new context per visited entity, version = version read + 1, in a
single `ContextStore.save_all()` call, which is atomic. If anything reaches
the caller before or during that call (`StaleContextError`, `ClockError`,
`FactSchemaError`, `ContextCorruptionError`, or `RuleEvaluationError` and
`MaxDerivedDepthExceededError` under `"fail_loud"`), no context of the
cascade is saved: a retry starts again from the same saved state.

**Time.** After the rules of each hop, the engine reads `clock.now()`. It must
return a finite `Decimal` that is not earlier than the timestamp of the last
known context of the hop's entity (saved, or from an earlier hop of the same
cascade); equality is allowed. Otherwise `evaluate()` raises `ClockError` and
saves nothing. A saved context carries the time of the last hop on its
entity. To replay a history with a `ManualClock` set back in time, use a
fresh store.

**Facts.** Each evaluated fact is appended to the fact store at the start of
its hop: the root fact once its schema is checked, a derived fact when its
hop starts. Appending a known `fact_id` again replaces the record without a
duplicate. The fact store is the log of the facts evaluated; it is not part
of the atomic save, so a fact evaluated during a cascade that then fails
stays recorded.

**Decision.** `Decision` holds the root `signal_id` and `entity_id`; the
`effects` of every matched rule of the cascade, in evaluation order;
`context_version`, the version written for the root entity;
`context_versions`, the version written for each visited entity;
`has_errors` (a rule failed or a signal was dropped); `has_unknowns` and
`unknown_rules` (the traces of the candidates whose condition was
`UNKNOWN`); and the `trace`. An application that must fail closed treats
`has_errors or has_unknowns` as a refusal.

**Concurrency.** `ContextStore.save_all(contexts)` saves the contexts of one
evaluation, at most one per entity, atomically: for each one, the version
must be strictly greater than the stored version of its entity; if one is
not, nothing is saved and `StaleContextError` is raised. `save(ctx)` is
`save_all([ctx])`. The check and the writes must be atomic with respect to
every other writer: `InMemoryContextStore` holds a lock; a custom store must
provide the same guarantee. An engine serializes its own evaluations with a
lock; two engines (or processes) sharing a store are settled by
`StaleContextError`, which always reaches the caller. The engine does not
retry: the caller retries, which re-runs the rules from the saved state.
Every interleaving of evaluations following this protocol is serializable in
the order of their saves (exhaustive check in
`tests/test_c3_concurrency_model.py`).

## 7. Trace and determinism

`DecisionTrace` holds `trace_id`, the root `signal_id` and `entity_id`,
`rule_traces` and `evaluation_order` (the candidates of every hop, in
evaluation order), `hops` and `context_version`. A `RuleTrace` holds
`rule_id`, `outcome`, `condition_tree` (`None` for an error), `hop` (depth),
`entity_id`, `trigger_signal_id` and `error`. A `HopTrace` holds
`signal_id`, `entity_id`, `depth`, `parent_signal_id`, `status`
(`"evaluated"` or `"dropped"`) and `context_version` (the version written for
its entity, `None` for a dropped signal); `hops` lists every signal of the
cascade in processing order, including those that triggered no rule.

`ConditionTrace` is the evaluation tree: `kind` (`"field"`, `"and"`, `"or"`,
`"not"`, or `"none"` for a rule without condition, described as
`"(no condition: always true)"`), `description`, `truth`, `actual_value` (the
frozen value read from the fact; `None` when the field is missing), `detail`
(why a field node is `UNKNOWN`: `"field 'x' is missing"`, values that cannot
be ordered, NaN) and `children` (only the children actually evaluated).
Descriptions are deterministic: sets and mappings are written in a canonical
order.

`trace_id` is deterministic: a UUID version 5 computed from the engine
fingerprint, the root `signal_id` and the versions written for each entity.
`engine.fingerprint` is the SHA-256 of the declarative part of the engine,
written with the format-1 writing rules: configuration, schemas, and for
each rule in registration order its kind, `rule_id`, priority, scope,
condition and declaration. This text is only hashed, never decoded, so it is
not limited to the 100 levels that `decode()` accepts. Rule actions are code and are identified by their `rule_id`.
With identical inputs, the same registration order and a controlled clock,
decisions, effects, orders, contexts, traces and `trace_id` are identical,
whatever `PYTHONHASHSEED` and the decimal context of the thread (its
precision, rounding, traps or exponent letter case change nothing): a
reference probe is replayed in separate
processes with several hash seeds and compared with a fixed fingerprint, on
Linux, macOS and Windows, CPython 3.11 to 3.14.

## 8. Immutability and serialization

`Fact`, `Effect`, `FrozenContext` and `ConditionTrace.actual_value` expose
frozen values: mappings and lists are read-only subclasses of `dict` and
`list` (`isinstance` and `json.dumps` keep working), sets are `frozenset`.
Any mutation through their interface raises `TypeError`. Input values are
copied: the caller keeps a free object. When a context is handed to the next
evaluation, its values are thawed into fresh `dict`, `list` and `set`
objects. `copy`, `deepcopy` and `pickle` work and keep values frozen.

`sinmonto.codec.encode(value)` and `decode(text)` implement the canonical
encoding, format 1, specified in [`codec-format.md`](./codec-format.md) with
test vectors: ASCII JSON text, exact round-trip (types, exact form of a
`Decimal`, sign of zero, UTC offset, key order), one encoding per value, and
`decode` refuses any non-canonical text with `CodecError`.

## 9. Definitions and trust boundaries

These points are definitions of the contract, not pending limitations:

- Rule actions are trusted code running in the engine's process: the Core
  does not sandbox them. In-process code can always bypass a protection
  (for example `dict.__setitem__` on a frozen mapping); the guarantee of
  section 8 is about the interface of the objects. The only boundary against
  hostile code is process isolation, as in `sinmonto-mcp`, where the guarded
  agent has no access to the guard's process.
- The in-memory stores are not persistent. `InMemoryContextStore` never
  evicts a context: evicting one would restart its entity at version 1 and
  break the version check. `InMemoryFactStore` keeps the `max_facts` most
  recent facts (100,000 by default), as a ring buffer. Durable storage
  belongs to adapters such as `sinmonto-sqlite`.
- The fact store is the log of the facts evaluated (section 6), not part of
  the atomic save of contexts.
- `trace_id` identifies an evaluation within the history of one context
  store: two separate stores that start from the same state and evaluate the
  same signal with the same engine produce the same `trace_id` for the same
  decision.
- Time windows, state machines and `engine.replay()` are not part of this
  version. An audit produced by the project is an internal check, not a
  certification by an outside body.

## 10. Related contract tests

- `tests/test_p1_logic_properties.py`: Kleene laws, duality, total
  evaluation, equality and order, exact index.
- `tests/test_p2_codec_properties.py`, `tests/test_codec_vectors.py`: codec
  fidelity, uniqueness, refusal of non-canonical text, vectors.
- `tests/test_p3_schema_properties.py`: soundness of the analysis and of the
  compile-time refusals.
- `tests/test_c3_concurrency_model.py`: protocol of the engine with the
  store, exhaustive interleavings, concurrent engines.
- `tests/test_audit_2026_12_11.py`: the probes P1 to P12 of the 2026-12-11
  mathematical audit.
- `tests/test_engine.py`: scope, unknowns, declarations, schemas, atomicity,
  `trace_id`.
- `tests/test_a3_determinism.py`: reference fingerprint under several hash
  seeds.
- `tests/test_a4_public_api.py`: the 45 public names.
- `tests/test_e2_core_imports.py`: static imports limited to the standard
  library, and a dynamic check that the Core opens no socket, starts no
  process and writes no file.
