# Sinmonto Core public contract

*[Version française](./fr/core-spec.md)*

This document describes the observable behavior of the Python package
`sinmonto`. It replaces assumptions drawn from internal comments or
prototypes. It describes the Core shipped by the repository; it does not
specify a platform, an effect executor or a particular storage adapter.

## 1. Scope and public surface

The Core evaluates rules on signals and facts, keeps a context per entity
and returns a decision along with a trace. It does not execute the `Effect`
objects it produces. External handling of these effects belongs to the
calling application.

The public Python contract is the `sinmonto.__all__` list. The 39 current
names are the following:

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
BackendError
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
DecisionTrace
Field
FieldCondition
CompositeCondition
Rule
rule
AlphaIndex
DecisionEngine
```

Every name in this list can be imported from `sinmonto`. Modules and objects
not exposed by `__all__`, in particular those whose name starts with `_`, are
internal and are not a stable API. The code provides no public `EngineConfig`
class.

The current `DecisionEngine` constructor accepts an optional `clock`,
`fact_store` and `context_store`. When no stores are provided, it creates
`InMemoryFactStore` and `InMemoryContextStore`. The default clock is
`ManualClock`, not the system wall clock.

The injected clock is validated before each context is saved: `now()` must
return a finite `Decimal` that does not go back compared with the last
context saved for the same entity. Equality is allowed: the hops of one
cascade often share the same instant. Otherwise, `evaluate()` raises
`ClockError` (a subclass of `EngineRuntimeError`) and saves nothing for that
hop; the error propagates to the caller whatever the rule error policy. To
replay a history with a `ManualClock` set back in time, use a fresh store.

## 2. Data model and rules

- `Fact` represents the data of an entity at a given instant. Its payload,
like that of an `Effect`, is a mapping (in practice a `dict`); any other type
is rejected at construction with `TypeError`. A payload has at most 100
levels of nested containers, the top-level mapping included (see section 6).
- `Signal` triggers an evaluation. With a `Fact`, its `entity_id` is taken
from the fact automatically if not provided. If it is provided, it must be
identical to the fact's. Without a fact, `entity_id` is required.
- `Effect` describes a result to be executed outside the engine; it does not
itself call a database, a service or a network.
- A rule action can return `None`, an `Effect`, a `Signal`, a dictionary of
context deltas, or a list/tuple of these values. A return value of any other
type makes `Rule.evaluate` raise `InvalidEffectError`; in the engine, this is
an ordinary rule error, handled according to the policy described in
section 4 (traced, or `RuleEvaluationError` caused by `InvalidEffectError`).
- A rule without a condition matches every candidate fact. A rule with a
condition matches only if the condition tree returns `True`.

The application must keep rule actions deterministic and, as far as
possible, free of external effects. In particular, do not make network calls
or external writes in an action: return an `Effect` and execute it in a
separate component.

## 3. Condition contract

`Field` builds elementary conditions through operator overloading: `==`,
`!=`, `>`, `>=`, `<`, `<=`, and `in_`. The internal operators accept the
aliases `eq`, `ne`/`neq`, `gt`, `ge`/`gte`, `lt`, `le`/`lte` and `in`.

If the fact is absent or the requested field does not exist, a field
condition returns `False` with `actual_value=None`. If a comparison raises
`TypeError` or `ValueError`, the condition returns `False` rather than let
that comparison error escape from the evaluation.

`CompositeCondition.kind` is normalized to lowercase at construction. The
only accepted values are `and`, `or` and `not`. `NOT` requires exactly one
child; constructing it with zero or several children raises
`InvalidConditionError`.

The identities and evaluation of composites are the following:

- `AND()` without children is `True`.
- `OR()` without children is `False`.
- `AND` stops at the first false child; the following ones are not evaluated.
- `OR` stops at the first true child; the following ones are not evaluated.
- `NOT` inverts the result of its single child.
- Chained `&` and `|` remain nested. They are not flattened in the trace
tree; this shape is observable and intentional for this version.

The trace of a composite condition contains only the children actually
evaluated. A child skipped by short-circuit does not appear in `children`.
Lists and tuples given to a condition keep their order. Sets and mappings
embedded in a description are rendered in a canonical order. An opaque leaf
without a custom `__repr__` is described by its class name rather than by its
memory address.

For a user class that defines its own `__repr__`, that method remains user
code: its representation must be deterministic to take part in a
deterministic description. The Core normalizes the common address pattern
` at 0x...`, but cannot correct a representation that introduces another
source of variability.

The description of a `FieldCondition` is computed once, at its first
evaluation, then reused, when its reference is of an exact immutable type
(`None`, `bool`, `int`, `float`, `complex`, `str`, `bytes`, `Decimal`, or a
`tuple` or `frozenset` made only of these types). For any other reference
(list, dict, set, subclass, user object), it is still computed at each
evaluation: a mutation of the reference after construction is therefore
visible in the next trace. The text produced is the same in both cases, and
nothing is computed when the condition is constructed. This cache is not a
dataclass field: `dataclasses.fields()`, `asdict()`, `repr`, equality and
hashing of `FieldCondition` are unchanged, and a copy or a pickle starts
without the cache.

## 4. Evaluation order and decision

Rules must be registered, then `compile()` called, before `evaluate()`.
Adding a rule after compilation, like a second call to `compile()`, raises
`EngineAlreadyCompiledError`; evaluating before compilation raises
`EngineNotCompiledError`.

The engine uses an index to select the candidate rules. It then reorders
them by decreasing priority. At equal priority, registration order is kept.
This order is part of the deterministic output.

Matching rules can produce effects, derived signals and context deltas. The
engine processes derived signals in a FIFO queue: the root signal is at hop
`0`, then derived signals at hop `1`, and so on. The context is separated by
`entity_id` and reloaded at the start of each hop. Deltas become visible only
in the context of that hop's entity; they are not merged across entities.

The current internal configuration sets `max_derived_depth` to `3` and
`rule_error_policy` to `continue`. These keys are private: the `_config`
dictionary is not a public configuration interface and mutating it is not
covered by the contract.

With this default policy, a signal that would exceed the depth is dropped, a
special error entry is added to the trace and `Decision.has_errors` becomes
`True`. With the internal `fail_loud` policy, exceeding the depth raises
`MaxDerivedDepthExceededError`. Rules that crash are traced; depending on the
internal policy, the engine continues, stops the remaining rules of the
current hop or raises `RuleEvaluationError`.

A rule that crashes never partially applies its context changes: the hop's
context is restored to what it was before that rule, including when the
action modified it directly before raising an exception. The context
produced by each rule is frozen before moving on to the next one: a rule that
places in it a value the Core cannot freeze (cyclic structure, object that
`copy.deepcopy` refuses, nesting too deep), through its delta or through
`ctx.set()`, is a rule that crashes, handled according to the same policy.

`Decision` returns the `effects` of the whole cascade, along with an
aggregated trace. `Decision.signal_id` and `Decision.entity_id` remain those
of the root signal, even if the cascade touches other entities. The contexts
of the visited entities are saved in the store, but this `Decision` does not
provide a separate decision object per entity.

`Decision.context_version` and `Decision.trace.context_version` are the final
version saved for the root entity once the cascade queue is exhausted. This
is not the version read at the start of the root hop. If a cascade comes back
to the root entity, this value also reflects its last commit.

### Concurrent saves and context versioning

`ContextStore.save(frozen)` rejects a context whose `version` is not strictly
greater than that of the context already saved for the same entity. The
store then raises `StaleContextError`, a public subclass of
`EngineRuntimeError`. The rule is about a strictly increasing version; it
does not require an exact `+1` increment for each save.

The version comparison and the write must be atomic. `InMemoryContextStore`
performs both operations under a lock. If two engines share a store, read the
same version, then try to save the same next version, only one save
succeeds; the other receives `StaleContextError`. The internal lock of
`DecisionEngine` serializes the evaluations of that same instance, but does
not coordinate several engine instances or several processes. Any custom
`ContextStore` must provide its own atomic check; a read followed by an
unconditional write does not protect against lost updates.

`StaleContextError` propagates to the caller of `evaluate()`, regardless of
the internal rule error policy. The engine does not record it as an ordinary
rule error and does not start any automatic retry. The caller can reread the
current context, then decide to run the evaluation again. Such a retry
re-executes the rules: their actions must therefore be idempotent and must
not perform external effects themselves. The commit happens per hop; a whole
cascade is not a global transaction, and a context already committed at an
earlier hop can remain saved if a later hop fails. See also the
[production guide](./production.md) for retry, idempotency and storage
strategies.

The following recipe tells whether the trace contains a rule evaluation at a
derived hop:

```python
any(t.hop > 0 for t in decision.trace.rule_traces)
```

This recipe does not prove that a derived signal was produced or processed if
that signal triggers no candidate rule: in that case, no `RuleTrace` at that
hop makes it detectable. `RuleTrace` has no `entity_id` field; the trace
alone therefore does not explicitly link each hop to an entity during a
multi-entity cascade.

## 5. Trace and determinism

`DecisionTrace` contains, among other things, the `signal_id`, the root
`entity_id`, the rule traces, `context_version` and `evaluation_order`. Each
`RuleTrace` carries the rule name, the result, the condition tree, the hop
and the signal that triggered this evaluation.

`RuleTrace.duration_ms` is always `Decimal("0")` in this version; this field
does not measure execution time.

With identical inputs, the same registration order and a controlled clock,
the engine aims for deterministic decisions, effects, orders, contexts and
condition descriptions. `DecisionTrace.trace_id` is an explicit exception: it
is a new random UUID for each evaluation. The reference probe is replayed in
separate processes with several `PYTHONHASHSEED` values, and its output is
compared with a fingerprint fixed in the test: CI finds it identical on
CPython 3.11, 3.12 and 3.13 (Linux). This check is not a bit-for-bit proof on
other systems or for every `__repr__` defined by applications.

## 6. Immutability and opaque values

Dictionaries passed as input remain freely modifiable by the caller. When a
`Fact`, an `Effect` or a `FrozenContext` exposes them, the Core makes a copy,
then recursively freezes the supported containers. Mutating a mapping, a list
or another frozen value raises `TypeError`. A container structure that
contains itself is rejected at construction with `ValueError`, as is a
structure of more than 100 levels of nested containers (`dict`, `list`,
`tuple`, `set`, `frozenset`), the top-level mapping included: the payload of a
`Fact` or an `Effect`, or the dictionary of a context's values, which
therefore leaves 99 levels to a context value. An already frozen value placed
in a new container counts with its own depth. The bound is fixed: it depends
neither on the caller's stack nor on Python's recursion limit. An opaque leaf
too deep for `copy.deepcopy` to copy is rejected with `ValueError`.

The observable types are worth noting: a frozen `set` is exposed as a
`frozenset`, then becomes a `set` again when the context is thawed for a
later evaluation. Lists, tuples and mappings remain equal to the original
types, but their frozen containers must not be mutated.

An opaque leaf that is not one of the supported containers is copied with
`deepcopy`, but its object is not made immutable. A mutating method of that
object therefore remains callable on the copy held in the frozen structure;
it must not, however, mutate the original object kept by the caller. This
limit also applies to such a value exposed through
`ConditionTrace.actual_value`.

`ConditionTrace.actual_value` is the frozen value read from the fact, not the
original object: a mutation through it raises `TypeError` and cannot modify
the stored fact.

## 7. Serialization

`dataclasses.asdict()` can convert the supported data structures (`Effect`,
`FrozenContext`, `Decision`, including the effects of a decision) into
dictionary structures. The internal encoder `_EngineJSONEncoder` encodes
`Decimal` as `{"__type": "Decimal", "value": "..."}`, UUIDs as
`{"__type": "UUID", "value": "..."}` and `bytes` in Base64 as
`{"__type": "bytes", "value": "..."}`.

This internal encoder is private and is not in `__all__`. Its behavior is not
a guaranteed public extension point. Sets (`set`, `frozenset`) are not
serializable by this encoder: `json.dumps` raises `TypeError`. A tuple
becomes a JSON list. Custom types or opaque values may need an
application-specific encoder. The Core provides no complete decoder for these
JSON markers.

`copy.deepcopy` and `pickle` work on `Fact`, `Effect`, `FrozenContext` and
`Decision`; frozen containers remain frozen after the round trip.

## 8. Known limitations

These limitations are part of this version's contract: the behavior described
is that of the shipped Core, and the cited test shows it. They are not
promises of future features.

| Limitation | Test that shows the behavior |
|---|---|
| `RuleTrace.duration_ms` is always `Decimal("0")`; execution time is not measured. | `test_b1_engine_duration_ms_is_always_zero` |
| Chained AND/OR remain nested in the trace (`(A & B) & C` has two children at the top); evaluation and short-circuit are correct. | `test_composite_and_short_circuit` |
| The `any(t.hop > 0 ...)` recipe does not see a derived signal that triggers no rule, although its context is committed; `RuleTrace` carries no `entity_id`. | `test_b3_cascade_recipe_with_and_without_cascade` |
| `Decision.context_version` is the final version of the root entity after the cascade, not that of the root hop. | `test_b3_context_version_is_final_root_version_after_cascade` |
| An opaque leaf (user object) is copied but not frozen: its mutating methods remain usable on the copy. | `test_c2_opaque_leaf_is_copied` |
| A `set` read from a frozen value is a `frozenset`; rules receive a `set` again. | `test_c2_types_and_equality_preserved`, `test_c2_thaw_restores_types_across_hops` |
| A structure that contains itself is rejected with `ValueError`. | `test_c2_cyclic_structure_error` |
| The JSON encoder writes neither `set` nor `frozenset` (`TypeError`); a tuple becomes a list. | `test_c5_sets_are_not_json_serializable_and_tuples_become_lists` |
| A cascade is not transactional: each hop commits, and a retry replays hop 0 on top of the context already saved. | `test_c1_retry_after_hop_error_replays_hop_zero` |
| The `DecisionEngine` lock covers only its own instance; two engines sharing a store are settled by `StaleContextError`. | `test_c1_two_engines_shared_store_stale_error` |
| `InMemoryFactStore` is outside the concurrency guarantee: `query()` is not isolated from a concurrent `append()`. | `test_c1_fact_store_query_is_not_isolated_from_append` |
| The in-memory stores are not persistent; `InMemoryContextStore` has neither a cap nor eviction; `InMemoryFactStore` is bounded to `max_facts` (100,000 by default). See [`production.md`](./production.md). | `test_e1_context_store_keeps_every_entity_without_eviction`, `test_e1_fact_store_evicts_oldest_at_max_facts` |
| Determinism is checked with a reference fingerprint, identical under several `PYTHONHASHSEED` values and on CPython 3.11, 3.12 and 3.13 (Linux CI); it is not checked on other systems. A user `__repr__` must be deterministic: only the ` at 0x...` pattern is normalized. | `test_a3_fingerprint_is_identical_for_versioned_hash_seeds`, `test_a6_custom_repr_address_pattern_is_normalized` |
| The "offline" check is a static analysis of imports (AST): it does not detect a dynamic import and does not on its own prove the absence of network connections. | `test_e2_core_has_only_stdlib_or_internal_static_imports` |
| No public configuration interface: `rule_error_policy` and `max_derived_depth` are private keys of `_config`. | `test_a4_all_matches_the_versioned_39_name_reference` |

Outside the contract: user actions run arbitrary code, which the Core does
not sandbox; time windows, state machines and `engine.replay()` are not part
of this version.

An audit produced by the project is an internal check, not a certification by
an outside body.

## 9. Related contract tests

The stable test names that exercise parts of this contract include:

- `test_a1_not_requires_exactly_one_child`
- `test_a3_fingerprint_is_identical_for_versioned_hash_seeds`
- `test_a4_all_matches_the_versioned_39_name_reference`
- `test_a4_every_export_can_be_imported_from_the_package_root`
- `test_a5_kind_is_normalized_and_indexed_consistently`
- `test_a6_opaque_reference_has_no_memory_address`
- `test_c2_values_nested_mutation_raises`
- `test_c2_opaque_leaf_is_copied`
- `test_c2_cyclic_structure_error`
- `test_c5_asdict_json_roundtrip`
- `test_d1_chain_crosses_three_entities_in_three_hops`
- `test_d1_cross_entity_cycle_stops_at_max_depth_with_trace`
- `test_e2_core_has_only_stdlib_or_internal_static_imports`
- `test_a7_unfreezable_delta_is_a_traced_rule_error_and_other_rules_survive`
- `test_a8_fact_and_effect_payload_must_be_a_mapping`
- `test_a9_second_compile_message_names_compile`
- `test_c6_payload_deeper_than_100_levels_raises_value_error`
- `test_c6_depth_counts_already_frozen_values`
- `test_e3_clock_must_return_a_finite_decimal`
- `test_e3_clock_going_backwards_raises_clock_error_and_saves_nothing`
- `test_e3_clock_error_ignores_rule_error_policy`
