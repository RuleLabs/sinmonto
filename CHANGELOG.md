# Changelog

*[Version française](./docs/fr/CHANGELOG.md)*

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html)
(`0.x.y` versions are unstable by convention: the API is not frozen yet).

The detailed history (how each bug was found and fixed, including the false
leads) is kept in the integration log of the internal repository; it is not
distributed with the public repository. This file is deliberately kept
readable in a few minutes.

## [0.2.0] - 2026-12-16

0.2.0 follows a mathematical audit of the Core (2026-12-11). It changes the
meaning of conditions, the accepted values, the shape of traces and the way
a cascade is saved: read the [migration guide](docs/migration-0.2.md) before
upgrading. Every limitation listed for 0.1.0 is resolved; what remains are
definitions of the contract, in section 9 of
[`docs/core-spec.md`](docs/core-spec.md).

### Added
- Three-valued logic (strong Kleene): `Truth` (`TRUE`, `FALSE`, `UNKNOWN`;
  not a bool), `Field.exists()`, `ConditionTrace.truth` and `detail`,
  `Decision.has_unknowns` and `unknown_rules`.
- A closed value universe, dates included (`datetime.date`,
  `datetime.datetime` with a time zone), and the public module
  `sinmonto.codec`: canonical text encoding with an exact round trip,
  specified with 68 test vectors in
  [`docs/codec-format.md`](docs/codec-format.md).
- `EngineConfig`, the public configuration of `DecisionEngine`.
- Rule scopes: `on=` (fact types, indexed: an evaluation looks only at the
  rules of the fact's scope) and `on_signal=` (signal types).
- Declarations `emits=`, `writes=` and `derives=`, checked at each match.
- `FactSchema` and `FactSchemaError`: a root fact is checked before any rule,
  conditions are checked at `compile()`, and `engine.analysis()` gives the
  truth values each condition can take (sound analysis).
- `HopTrace` and `DecisionTrace.hops` (every signal of a cascade, dropped ones
  included), `RuleTrace.entity_id` and `error`, `Decision.context_versions`.
- `ContextStore.save_all()`: the contexts of one evaluation are saved
  atomically.
- `engine.fingerprint` (SHA-256 of the declarative part of the engine) and a
  deterministic `trace_id`.
- Tests: property-based tests (Hypothesis, `pip install "sinmonto[test]"`)
  of the Kleene laws, the codec and the schema analysis; an exhaustive model
  of the interleavings of the store protocol; a runtime check that the Core
  opens no socket, starts no process and writes no file; the audit probes;
  CI on Linux, macOS and Windows with CPython 3.11 to 3.14.
- [`docs/migration-0.2.md`](docs/migration-0.2.md) and
  [`docs/codec-format.md`](docs/codec-format.md), in English and in French.

### Changed
- A condition on a missing field is `UNKNOWN` (it was false); `x != r` is
  `NOT (x == r)`; values of different sorts are not equal (`True == 1` is
  false) and have no order between them; NaN makes a comparison `UNKNOWN`;
  numbers compare by exact value, whatever the decimal context of the
  thread.
- `AND` inside `AND` and `OR` inside `OR` are flattened at construction; a
  condition is at most 100 levels deep.
- A reference is a value of the universe without NaN; `in_()` refuses a
  string; an order comparison needs an orderable reference.
- A value outside the universe raises `TypeError` (it was copied without
  being frozen); an aware datetime is stored with a fixed UTC offset; a naive
  datetime raises `ValueError`.
- A cascade is atomic: one new version per visited entity, saved in one
  `save_all()` at the end; nothing is saved when an exception reaches the
  caller.
- A derived signal beyond `max_derived_depth` is listed in
  `DecisionTrace.hops` with status `"dropped"` (it was a pseudo rule trace
  `__max_derived_depth__`).
- `RuleTrace.matched` and `EvaluationResult.matched` become `outcome` and
  `truth`; a rule error is traced with `error` and no condition tree;
  `RuleTrace.duration_ms` is removed.
- Priorities are `int` values in the signed 64-bit range.
- `Fact`, `Signal` and `Effect` check their fields at construction;
  timestamps are finite `Decimal` values.
- `sinmonto.__all__` goes from 39 to 45 names.
- Costs: [`docs/benchmarks/latest.md`](docs/benchmarks/latest.md) measures
  0.2.0 against 0.1.0.

### Fixed
Findings of the mathematical audit, each with a regression test
(`tests/test_audit_2026_12_11.py`, `tests/test_p1_logic_properties.py`):
- An undecidable comparison (missing field, NaN, unrelated types) became
  false without any signal, and a `NOT` turned it into true: `x > 100` and
  `x <= 100` could both be false, and a `~(Field("vip") == True)` rule fired
  on a fact, or a timer signal, without `vip`.
- A `Decimal` NaN made the rule fail, while a `float` NaN gave false: the
  result depended on the order of the operands of `AND` and `OR`.
- Priorities were not checked: a string priority made `evaluate()` raise
  `TypeError`, a NaN made the order undefined.
- A rule whose condition is true on any fact (`(a == 1) | AND()`) was
  indexed on `a` and never evaluated on a fact without `a`.
- `in_("shell")` tested membership in the characters of the string.
- `True == 1` matched, and a comparison between `Decimal` and `float`
  depended on the decimal context of the thread.
- `Fact.timestamp` was not checked: a NaN timestamp made
  `InMemoryFactStore.query()` raise.
- Objects with a hostile `__eq__` or `__bool__` could enter payloads and
  references.

Found while building 0.2, with regression tests (`tests/test_dsl.py`,
`tests/test_engine.py`, `tests/test_c2_freeze.py`):
- A condition about 1,000 levels deep made the registration of its rule
  raise a raw `RecursionError`. A condition deeper than 100 levels is now
  refused at construction with `InvalidConditionError`.
- A custom context store whose `get_latest()` returned the context of
  another entity was accepted silently, and any other object made the engine
  raise a raw `AttributeError`. `ContextCorruptionError`, declared but never
  raised, is now raised in both cases, and nothing is saved.
- A set read from a payload or a context is frozen, hence hashable: a rule
  could use it as a mapping key or as an element of a set, and the engine
  saved it as a set. At the next evaluation of the entity, thawing the
  context raised a raw `TypeError` (`unhashable type: 'set'`), and
  `codec.decode()` refused its encoding: the entity stayed blocked (0.1.0
  has the same defect). In those positions a set is now frozen as a
  `frozenset`, the only hashable set, as the codec format already required.
- `str(Decimal)` follows the decimal context of the thread: with
  `capitals = 0`, a decimal in exponent notation was written `1e+3` instead
  of `1E+3`. The canonical encoding, the engine fingerprint, `trace_id` and
  the trace descriptions then changed for identical inputs, and
  `codec.decode()` refused a valid canonical text. Decimals are now written
  through a fixed context (`tests/test_a3_determinism.py`).
- The trace of a custom `Evaluable` (not a `Rule`) was checked at its root
  only: a node below it could hold an object outside the value universe,
  which made any encoder of the trace fail (found while writing the
  `sinmonto-cli` output). Every node is now checked and its value frozen.

### Removed
- `EvaluationContext.commit()`, `RuleTrace.duration_ms` and the internal
  `_EngineJSONEncoder` (replaced by `sinmonto.codec`).

## [0.1.0] - 2026-12-05

**License.** 0.1.0 is released under the Apache 2.0 license, like the
pre-releases before it; see `LICENSE`. The project does not accept code
contributions: bugs and questions go through issues
([`CONTRIBUTING.md`](CONTRIBUTING.md)), security vulnerabilities through a
private report ([`SECURITY.md`](SECURITY.md)).

Known limitations of this version, each with the test that shows it:
section 8 of the 0.1.0
[`docs/core-spec.md`](https://github.com/RuleLabs/sinmonto/blob/d31a827/docs/core-spec.md#8-known-limitations)
(resolved in 0.2.0).

### Migrating from rc6

One line per observable change: before, after, what the caller does.

- Value read (`FrozenContext.values`, `Fact.payload`, `Effect.payload`,
  `ConditionTrace.actual_value`): a nested value could be mutated, including
  the object of the stored fact; any mutation now raises `TypeError`. Copy
  first (`dict(...)`, `list(...)`).
- A `set` read from a frozen value is a `frozenset` (`isinstance(x, set)`
  becomes false); rules still receive a `set` from the context.
- A structure that contains itself was accepted; it raises `ValueError` at
  construction.
- A payload or a context with more than 100 levels of nested containers
  raised `RecursionError` at a variable threshold; it raises `ValueError`.
  Flatten deeper data.
- `Fact` and `Effect` accepted a payload that is not a mapping; they raise
  `TypeError`. Pass a `dict`.
- `ContextStore.save()` raises `StaleContextError` if the version is not
  strictly greater than the saved one; it propagates from `evaluate()` when
  two engines share a store, whatever the error policy. Reread the context
  and retry: a retry replays hop 0 (see
  [`docs/production.md`](docs/production.md)). A custom `ContextStore` must
  perform the comparison and the write atomically. `sinmonto.__all__` goes
  from 38 to 39 names (`StaleContextError`).
- `Clock.now()` was copied as is; `evaluate()` requires a finite `Decimal`
  that does not go back for the entity, otherwise `ClockError` and nothing is
  saved for the hop. Return a `Decimal`; to replay a history with a
  `ManualClock` set back in time, use a fresh store.
- A rule that places a value that cannot be frozen in the context made
  `evaluate()` raise a raw exception, outside the error policy; it is an
  error of that rule, traced or raised according to `rule_error_policy`.
- `NOT()` without children or `NOT(a, b)` were accepted; they raise
  `InvalidConditionError`. A `NOT` takes exactly one condition.
- The `"NOT"` `kind` (uppercase) did not behave like `"not"`; composite
  `kind` values are normalized to lowercase.
- Condition descriptions that contain a set or an object without `__repr__`
  change shape: sorted set, object rendered by its class name (`<Obj>`),
  without a memory address. Update comparisons of trace text.
- `dataclasses.asdict()` and `json.dumps` failed on `Effect`,
  `FrozenContext` and a `Decision` with effects; they work. Sets remain
  non-serializable to JSON.
- A second `compile()` raised `EngineAlreadyCompiledError` with the message
  of `add_rule()`; the message names `compile()`.
- Exception messages and trace labels produced by the engine were in French;
  they are in English (for example `(no condition: always true)` instead of
  `(pas de condition — toujours vraie)` for a rule without a condition).
  Update comparisons of message or trace text.
- `RuleTrace.duration_ms` (always `Decimal("0")`), chained AND/OR nested in
  the trace and the absence of a "cascade" property on `Decision` are
  unchanged: gate decisions, documented in section 8 of the 0.1.0
  `docs/core-spec.md`.
- Documentation: `UTILISATION.md` is replaced by
  [`docs/usage.md`](docs/usage.md); `docs/core-spec.md` and
  `docs/production.md` are added; the internal documents (constitutions,
  integration log, roadmap, template) and `CLAUDE.md` are no longer in the
  public repository. `CHANGELOG.md` is now in English; its French version is
  [`docs/fr/CHANGELOG.md`](docs/fr/CHANGELOG.md). Update your links.

### Added
- `StaleContextError` (under `EngineRuntimeError`): stale context version on
  save.
- [`docs/core-spec.md`](docs/core-spec.md) (Core contract),
  [`docs/production.md`](docs/production.md) (concurrency, retention,
  retry), [`docs/usage.md`](docs/usage.md) and
  [`docs/benchmarks/latest.md`](docs/benchmarks/latest.md) (0.1.0 figures,
  median of 15 runs, compared with rc6 with an A/A control), in English, with
  French versions of the contract, the production guide and the benchmark in
  [`docs/fr/`](docs/fr/README.md).
- Contract tests: determinism across processes under several
  `PYTHONHASHSEED` values with a reference fingerprint, multi-entity
  cascades beyond one hop, Core imports limited to the stdlib, public
  surface, known limitations, public text and documentation in English;
  121 tests in total.
- [`SECURITY.md`](SECURITY.md) (supported versions, private vulnerability
  reporting) and [`TRADEMARK.md`](TRADEMARK.md) (use of the name), in English
  and in French.

### Changed
- `evaluate()` takes a reentrant instance lock (`RLock`), cascade included:
  concurrent evaluations of one engine are serialized.
- `FrozenContext.values`, `Fact.payload`, `Effect.payload` and
  `ConditionTrace.actual_value` are deeply frozen (see "Migrating from
  rc6").
- A rule's restore point is the frozen state of the context, taken before the
  first rule of the hop and then after each rule; the rollback is unchanged,
  the evaluation faster.
- The trace description of a `FieldCondition` with an immutable reference is
  memoized at the first evaluation; the trace text is unchanged.
- Contributions: no code contributions; bugs and questions go through issues
  ([`CONTRIBUTING.md`](CONTRIBUTING.md)).
- Exception messages, trace labels and public docstrings in English (see
  "Migrating from rc6").
- `CHANGELOG.md`, the bug report template, the comments of `pyproject.toml`
  and of the publish workflow, and the output of `tests/run_all.py`,
  `examples/end_to_end.py` and `scripts/test_all.sh` in English.
- Releases to PyPI use trusted publishing (OpenID Connect): the publish
  workflow no longer reads an API token from the repository secrets.
- Examples are no longer limited to payments: the README quickstart and
  `examples/end_to_end.py` apply a policy to the tool calls of an AI agent,
  and [`docs/usage.md`](docs/usage.md) adds rules from operations, security
  and payments.
- Package metadata: the author's email address is removed; the keywords and
  classifiers no longer point to a single domain (removal of `fintech`,
  `fraud-detection` and the Financial category; addition of
  `policy-engine`, `ai-agents`, `guardrails`, `audit-trail`, etc.).

### Fixed
- Lost update: two evaluations that start from the same context version no
  longer silently overwrite each other (`StaleContextError`).
- Mutating a value read no longer corrupts the stored fact, the saved
  context or the trace.
- The promised `asdict()` and JSON serialization work on `Effect`,
  `FrozenContext` and `Decision`.
- `NOT` requires exactly one child; the case of `kind` no longer separates
  validation, indexing and evaluation.
- Condition descriptions are deterministic: neither hash order nor memory
  address.
- A context that cannot be frozen is an error of the rule that produced it.
- `Fact` and `Effect` reject a payload that is not a mapping.
- A second `compile()` has its own message.
- Depth bounded to 100 levels, deterministic rejection with `ValueError`.
- The injected clock is validated: `ClockError` is raised, as its contract
  announced.

### Removed
- `docs/benchmark-rc4.md` (rc4 figures), `UTILISATION.md`, the internal
  documents and `CLAUDE.md` from the public repository (see "Migrating from
  rc6").

## [0.1.0rc6] - 2026-09-23

### Fixed
- Missing `py.typed` marker (PEP 561) although `pyproject.toml` already
  declares the `"Typing :: Typed"` classifier: typing tools (mypy, pyright)
  did not trust the annotations of an installed `sinmonto` without this
  file. Added; real build checked (`python -m build` + `twine check`) on
  sdist and wheel.
- Two outdated documentation notes cleaned up (`constitution-noyau.md`
  §12/§13): the load benchmark and the packaging listed as "not done yet"
  were already done.

### Note
Nothing on the code side blocks a stable `0.1.0` yet: the
`constitution-noyau.md` §12 "still open" items are explicitly out of scope
for this preview, not gaps. The real remaining milestone is external:
publishing on PyPI (workflow ready, never triggered) to get the first real
usage feedback that the README sets as a condition before considering 0.x
frozen.

## [0.1.0rc5] - 2026-09-22

### Fixed
- `AlphaIndex` silently discarded a `NOT` rule (e.g. `~(Field("vip") == True)`)
  when the field concerned is **absent** from the fact, precisely the case
  where the condition must match. This violated the contract "a superset of
  candidates, never a subset". Any rule whose condition tree contains a `NOT`
  now goes into `_unindexed` (always a candidate).
- `InMemoryFactStore.query()` could raise `KeyError` if a `fact_id` was added
  twice (upstream "at-least-once" redelivery) and the first occurrence was
  evicted from the ring buffer.
- `_EngineJSONEncoder` crashed (`UnicodeDecodeError`) on `bytes` that are not
  valid UTF-8; it now encodes in base64, with no possible exception whatever
  the byte sequence.
- `pyproject.toml` stayed at `0.1.0rc3` while `sinmonto.__version__` already
  said `0.1.0rc4`: two contradictory sources of truth (`pip show sinmonto`
  was lying). Switched to dynamic versioning (`[tool.hatch.version]` reads
  `sinmonto/_version.py`): a single source of truth from now on, structurally.
- FIFO queue of the derived-signal cascade: `list.pop(0)` (O(n), hence O(n²)
  cumulative) replaced by `collections.deque.popleft()` (O(1)).

The 4 bugs and the performance point were found by an adversarial audit
(Grok, rc4 benchmark campaign). The reproduction and fix details are kept in
the internal integration log; this changelog keeps the public summary
(entry of September 22, 2026).

### Added
- `docs/benchmark-rc4.md` and `scripts/benchmark.py`: measured figures (not
  estimates) and a reproducible harness for evaluation, the cascade, the
  `FactStore`, the comparison with a bare Python loop and memory.

## [0.1.0rc4] - 2026-09-22

### Added
- Derived-signal cascade: `EvaluationResult.derived_signals` is now processed
  by a FIFO queue internal to `evaluate()` (never reinjected into the same
  cycle), with `max_derived_depth` actually enforced (default: 3). A single
  `Decision` aggregates the effects and the trace of the whole cascade.
- `MaxDerivedDepthExceededError` (`EngineRuntimeError`): raised when
  `rule_error_policy="fail_loud"` and a derived signal would exceed
  `max_derived_depth`; under `continue`/`fail_fast`, the signal is dropped but
  traced explicitly (`rule_id="__max_derived_depth__"`) and
  `Decision.has_errors` becomes `True`: never a silent truncation.
- `RuleTrace.hop` and `RuleTrace.trigger_signal_id` (backward-compatible
  defaults) to tell apart two evaluations of the same `rule_id` at different
  hops of the cascade.
- 8 new tests covering the cascade (aggregation into one Decision, context
  visibility between hops, causality chaining, including across two
  different `entity_id` values, behavior at both bounds of
  `max_derived_depth`).

### Changed
- Lighter repository root: the governance documents (constitutions,
  integration log, roadmap, living contract) moved to `docs/`. No functional
  change to the core.
- Public surface: 38 names in `sinmonto.__all__` (37 +
  `MaxDerivedDepthExceededError`).

## [0.1.0rc3] - 2026-08-07

### Fixed
- `Fact.payload` / `Effect.payload`: **deep** copy (`copy.deepcopy`) instead
  of a shallow copy. A nested value (list, dict) mutated after construction
  could no longer corrupt the object, but was still open to direct mutation
  through the proxy. `Effect.payload` previously had no protection at all.
- Packaging: `CLAUDE.md` (symlink to `AGENTS.md`) correctly preserved when
  creating archives (`zip -y`).

### Changed
- The bit-for-bit determinism guarantee (same inputs ⇒ same output) now
  explicitly excludes `DecisionTrace.trace_id` (UUID generated at each
  evaluation, not reproducible by construction).

## [0.1.0rc2] - 2026-08-07

### Added
- Real rule atomicity: snapshot of `ctx._values` before each
  `rule.evaluate()`, restored if the rule raises an exception; a direct
  mutation through `ctx.set()` no longer survives a crash.
- Validation of `Signal.entity_id` against `fact.entity_id` (explicit
  `ValueError` if both are provided and differ).
- Validation at construction of `FieldCondition` operators and
  `CompositeCondition` `kind` values (immediate `InvalidConditionError`).
- `InvalidEffectError` on an unrecognized action return, or a direct return of
  `EvaluationResult` (now forbidden: it could overwrite the trace already
  computed by the rule).
- Defensive copy of `Fact._payload` at construction.
- Chained `causality`: `(fact.fact_id, *fact.causality)` for a fact,
  `(signal.signal_id,)` for a timer (instead of empty).
- Non-zero exit code of the test mini-runner (`_testing.py`) on failure,
  usable in CI.

### Fixed
- Deep copy of the context at `commit()` and when reloading an existing
  `FrozenContext`: a nested object mutated afterwards no longer
  retroactively corrupts an already frozen state.
- `InMemoryFactStore(max_facts=0)` raises a clear `ValueError` instead of an
  obscure `IndexError`.

### Changed
- Public contract clarified: the 37 names of `sinmonto.__all__` are the
  stable surface, replacing a documentation placeholder ("Symbole") never
  actually implemented.
- Version, license (Apache-2.0) and package name locked consistently across
  all governance files.

## [0.1.0-rc1] - 2026-08-04

### Added
- First assembled and end-to-end tested version of the `sinmonto` core.
- Fundamental objects: `Fact`, `Signal`, `Effect`, `Decision`,
  `EvaluationResult`, injected clock (`Clock` / `ManualClock`).
- Two-phase context (mutable `EvaluationContext` → immutable `FrozenContext`
  through `commit()`), with per-entity persistence (`ContextStore` /
  `InMemoryContextStore`).
- Condition DSL (`Field`, operators, AND/OR/NOT compositions) and `@rule`
  decorator.
- Engine (`DecisionEngine`): lightweight alpha indexing, `compile()` /
  `evaluate()`, `continue` / `fail_fast` / `fail_loud` error policies.
- Tree-shaped explanation traces (`ConditionTrace`, `RuleTrace`,
  `DecisionTrace`).
- Deterministic tie-breaking at equal priority (stable insertion order).
- Internal test suite with no external dependency (per-module mini-runner +
  `examples/end_to_end.py`).

### Known limitations (accepted, documented from the start)
- Derived signals accepted by the API but not processed (no rule cascade).
- `RuleTrace.duration_ms` always zero (not measured).
- No time windows, no FSM, no `engine.replay()`.
