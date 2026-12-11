# Migrating from 0.1 to 0.2

*[Version française](./fr/migration-0.2.md)*

Sinmonto 0.2 changes the meaning of conditions, the values the engine
accepts, the shape of traces and the way a cascade is saved. Each change below
gives the behavior before, the behavior after, and what to do. The complete
contract is in [`core-spec.md`](./core-spec.md); the encoding of values is
specified in [`codec-format.md`](./codec-format.md).

The changes come from the mathematical audit of 2026-12-11: in 0.1 a missing
field, a NaN or a comparison between unrelated types silently became `False`,
which a `NOT` turned into `True`. 0.2 replaces two-valued logic with
three-valued logic, closes the set of accepted values, and makes a cascade
atomic. In short:

- a rule fires only when its condition is `TRUE`; a question without an
  answer is `UNKNOWN`, and the decision says so;
- values belong to a closed universe and are encoded exactly by
  `sinmonto.codec`;
- an evaluation writes one new version per entity, all at once, or nothing;
- `trace_id` is deterministic.

## 1. Conditions: three-valued logic

- **Missing field.** Before: a condition on a field missing from the fact was
  `False`, for every operator. After: it is `UNKNOWN`; the rule does not
  fire, its trace has `outcome="unknown"`, and the decision has
  `has_unknowns=True` with the rule in `unknown_rules`. What to do: say what
  a missing field means. "Only when present": `Field("x").exists() &
  (Field("x") > 5)` (`FALSE` when `x` is missing). Restrict the rule to the
  facts that carry the field with `on=` (section 4). An application that
  must fail closed treats `decision.has_unknowns` like `has_errors`.
- **`NOT` on a missing field.** Before: `~(Field("vip") == True)` was `True`
  on a fact without `vip`, so the rule fired. After: `NOT UNKNOWN` is
  `UNKNOWN`; the rule does not fire. What to do: write the case explicitly,
  for example `~Field("vip").exists() | (Field("vip") != True)` ("missing or
  not true").
- **`!=`.** Before: Python's `!=` (`nan != 5` was `True`; a missing field was
  `False`). After: `x != r` is exactly `NOT (x == r)`: `UNKNOWN` when `x`
  is missing or a NaN is involved.
- **Types.** Before: Python equality and ordering; a `TypeError` during a
  comparison (`"abc" > 5`) became `False`, and `True == 1` was `True`. After:
  values of different sorts are different (`True == 1` is `FALSE`); an order
  comparison between different sorts, or on a sort without order (`None`,
  booleans, UUIDs, sequences, sets, mappings), is `UNKNOWN`. Numbers compare
  by exact value across `int`, `float` and `Decimal`; dates and instants
  compare chronologically.
- **NaN.** Before: `False` for `==`, `<`..., `True` for `!=`. After: any
  comparison involving NaN is `UNKNOWN`. A NaN reference is refused at
  construction.
- **References.** Before: any object could be a reference, and
  `Field("c").in_("abc")` tested membership in the characters of the string.
  After: a reference is a value of the universe (section 2) without NaN;
  `in_()` takes a list, tuple, set or frozenset (a string, bytes or a
  mapping raises `InvalidConditionError`); an order comparison needs an
  orderable reference (`Field("x") > None` raises `InvalidConditionError`).
- **New operator.** `Field("x").exists()` (`FieldCondition(name, "exists")`):
  `TRUE` when the field is present, `FALSE` when it is missing, never
  `UNKNOWN`.
- **Flattening.** Before: `a & b & c` was an `AND` nested in an `AND`, also in
  the trace. After: one `AND` with three children; `a & (b & c)` is the same
  condition. Update code that walks `children`.
- **Depth.** Before: no bound; a condition nested about a thousand levels
  deep failed with `RecursionError`. After: a condition is at most 100
  levels deep (a field condition counts as one level); a deeper one raises
  `InvalidConditionError` at construction.
- **Results.** `ConditionTrace.result` (bool) becomes `ConditionTrace.truth`
  (`Truth.TRUE`, `Truth.FALSE` or `Truth.UNKNOWN`), and
  `ConditionTrace.detail` explains an `UNKNOWN` field node
  (`"field 'x' is missing"`). `EvaluationResult.matched` (bool) becomes
  `EvaluationResult.truth`. A `Truth` is not a bool: `if trace.truth:` raises
  `TypeError`; write `if trace.truth is Truth.TRUE:`. `Truth.value` is
  `"true"`, `"false"` or `"unknown"`.

## 2. Values: a closed universe

- **Accepted values.** Before: any object could sit in a payload or a
  context; objects outside the built-in containers were copied but not
  frozen. After: leaves are `None`, `bool`, `int` (at most 2000 bits),
  `float`, `Decimal`, `str`, `bytes`, `uuid.UUID`, `datetime.date` and
  `datetime.datetime` with a time zone, of these exact types (a subclass such
  as an `IntEnum` member or a `str` subclass is refused); containers are any
  mapping, `list`, `tuple`, `set` and `frozenset`. Anything else raises
  `TypeError` with the path of the value (`payload['order']['items'][2]`).
  What to do: convert your objects to these values before building a `Fact`
  or setting a context key (an enum to its `.value`, a dataclass to a
  `dict`).
- **Dates.** A `datetime` without a time zone raises `ValueError`. A
  `datetime` with a time zone is stored with the fixed UTC offset valid at
  that instant: the zone name (`Europe/Paris`) is not kept, the offset is.
- **Sets and keys.** A NaN as a set element or a mapping key raises
  `ValueError`; two keys that become equal once frozen raise `ValueError`.
- **Facts, signals, effects.** Fields are checked at construction: `fact_id`
  and `signal_id` are `uuid.UUID`, `entity_id`, `fact_type`,
  `signal_type` and `effect_type` non-empty strings, timestamps finite
  `Decimal` values (before: a timestamp was not checked). A wrong type raises
  `TypeError`, a wrong value `ValueError`.
- **Serialization.** Before: the internal `_EngineJSONEncoder` turned
  `Decimal`, `UUID` and `bytes` into tagged objects and did not handle sets.
  After: `sinmonto.codec.encode(value)` and `decode(text)` encode any value of
  the universe as canonical JSON text with an exact round trip (types, exact
  `Decimal`, sign of zero, UTC offset, key order, sets); the format is
  specified with test vectors in [`codec-format.md`](./codec-format.md).
  Decisions and traces are not values: build the record you need from their
  fields (`Truth.value`, `str(uuid)`, `codec.encode(actual_value)`).

## 3. Engine configuration

- **`EngineConfig`.** Before: configuration through the internal dictionary
  `engine._config`. After: `DecisionEngine(config=EngineConfig(
  rule_error_policy="fail_loud", max_derived_depth=5))`; invalid values raise
  `EngineConfigurationError`.
- **Priorities.** Before: any comparable value. After: an `int` (not a
  `bool`) between -2^63 and 2^63 - 1; anything else raises
  `EngineConfigurationError` when the rule is built or registered.
- **`ContextStore`.** Before: a custom store implemented `get_latest()` and
  `save()`. After: it implements `get_latest()` and `save_all(contexts)`,
  which saves the contexts of one evaluation atomically (all or nothing,
  `StaleContextError` if one version is not strictly greater than the stored
  one); `save(ctx)` is provided and calls `save_all([ctx])`. A 0.1 store
  that only defines `save()` can no longer be instantiated. `get_latest()`
  must return `None` or a `FrozenContext` of the requested entity; anything
  else raises `ContextCorruptionError` and nothing is saved.
- **`EvaluationContext.commit()`** is removed: the engine builds the
  `FrozenContext` objects itself at the end of the cascade.
  `EvaluationContext.base_version` gives the version the evaluation started
  from.
- **`FactStore`.** Appending a known `fact_id` again replaces the stored fact
  without a duplicate. Each evaluated fact is appended at the start of its
  hop (the root fact after its schema check).

## 4. New in 0.2: scopes, declarations, schemas

These are additions; 0.1 code that does not use them is not affected.

- **Scope.** `Rule(..., on="tool_call")` makes a rule a candidate only for
  facts of that type (`on_signal=` does the same for signal types). Rules
  with `on` are indexed by fact type: an evaluation looks only at the rules
  of the fact's scope. This is the simplest way to keep `UNKNOWN` out of
  decisions in an engine that holds rules for several kinds of facts.
- **Declarations.** `emits=` (effect types), `writes=` (context keys) and
  `derives=` (derived signals allowed or not) declare what a rule may
  produce; the engine checks them at each match, and a violation is an
  `InvalidEffectError` of that rule.
- **Schemas.** `DecisionEngine(schemas=[FactSchema("tool_call",
  required={"tool": "text"}, optional={"risk": "text"})])`: a root fact that
  violates its schema raises `FactSchemaError` before any rule runs. At
  `compile()`, for a rule whose `on` types all have a schema, a condition on
  an undeclared field, or a leaf that can never be `TRUE` (or never `FALSE`)
  on valid facts, raises `InvalidConditionError`. `engine.analysis()` lists
  the truth values each condition can take.

## 5. Cascade and versions

- **One version per entity.** Before: each hop saved its context, so an
  entity visited by three hops advanced by three versions. After: an
  evaluation writes one new version per entity it visited, whatever the
  number of hops. `Decision.context_versions` maps each visited entity to the
  version written; `Decision.context_version` is the root entity's.
- **Atomicity.** Before: a failure at a later hop left the contexts of the
  earlier hops saved, and a retry replayed hop 0 on top of them. After: the
  contexts of the cascade are saved in one `save_all()` at the end; if an
  exception reaches the caller (`StaleContextError`, `ClockError`,
  `FactSchemaError`, or a rule error under `fail_loud`), nothing is saved and
  a retry starts again from the same stored state.
- **Dropped signals.** Before: a derived signal beyond `max_derived_depth`
  produced a pseudo rule trace with `rule_id="__max_derived_depth__"`.
  After: it appears in `DecisionTrace.hops` with `status="dropped"`;
  `Decision.has_errors` is still `True`, and `fail_loud` still raises
  `MaxDerivedDepthExceededError`.

## 6. Traces and decisions

- **`RuleTrace`.** `matched` (bool) becomes `outcome`: `"matched"`,
  `"not_matched"`, `"unknown"` or `"error"`. `entity_id` (the entity of the
  hop) and `error` (`"TypeName: message"` for a failing rule) are added;
  `duration_ms` (always zero) is removed. For an error, `condition_tree` is
  `None` (before: a condition node of kind `"error"`). Field order changes:
  build traces by keyword if you build them yourself.
- **`DecisionTrace.hops`** lists every signal of the cascade (`HopTrace`:
  `signal_id`, `entity_id`, `depth`, `parent_signal_id`, `status`,
  `context_version`), including hops where no rule fired. It replaces the
  0.1 recipe `any(t.hop > 0 for t in rule_traces)`.
- **`Decision.has_unknowns` and `Decision.unknown_rules`** are added
  (section 1).
- **`trace_id`.** Before: a random UUID, excluded from determinism. After: a
  UUID version 5 computed from `engine.fingerprint`, the root `signal_id`
  and the versions written; the same evaluation from the same stored state
  gives the same `trace_id`.
- **Custom rules.** An `Evaluable` other than `Rule` returns an
  `EvaluationResult` whose `truth` is a `Truth`; the engine checks that a
  result that is not `TRUE` carries no effect, derived signal or delta, and
  that the condition trace agrees with `truth`.

## 7. Public surface

`sinmonto.__all__` goes from 39 to 45 names: `Truth`, `HopTrace`,
`FactSchema`, `FactSchemaError`, `EngineConfig` and the module `codec` are
added. Nothing is removed from `__all__`; `EvaluationContext.commit()` and the
fields listed above are.

## 8. Checklist

1. Search your conditions for fields that can be missing; add `exists()`,
   restrict the rule with `on=`, or decide that `UNKNOWN` is a refusal.
2. Replace `trace.result` and `trace.matched` with `trace.truth` and
   `trace.outcome`; remove `duration_ms`.
3. Check the values you put in payloads and contexts: exact types, aware
   datetimes, no custom objects.
4. Replace `engine._config[...]` with `EngineConfig`, and any custom
   `ContextStore.save()` with an atomic `save_all()`.
5. If you retried after a partial cascade, remove the compensation: a failed
   evaluation saves nothing.
6. Serialize values with `sinmonto.codec`.
7. Treat `has_errors or has_unknowns` as a refusal where a decision must fail
   closed.
