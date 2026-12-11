# AGENTS.md

Instructions for AI assistants and maintainers modifying Sinmonto itself.
Read this file before changing the Core. For application usage, start with
[`docs/usage.md`](docs/usage.md). The public Core contract is in
[`docs/core-spec.md`](docs/core-spec.md); integration responsibilities are in
[`docs/production.md`](docs/production.md).

## Project contract

Do not redesign the architecture when implementing a task. If an actual
technical impossibility appears, report the reproducer and its observable
impact before proposing a contract change.

1. No full Rete network; use lightweight alpha indexing by field name.
2. `EvaluationContext` is mutable during a cycle; the engine turns each
   entity's working context into a frozen `FrozenContext` and saves them all
   in one atomic `ContextStore.save_all()` at the end of the cascade. It is
   not a persistent data structure.
3. `Signal` (trigger) and `Fact` (information) are distinct types.
4. Effects are data. Rules do not perform network calls, database writes or
   other side effects; an application-owned executor applies effects.
5. Every evaluated condition, `TRUE`, `FALSE` or `UNKNOWN`, is represented
   in the trace; a rule fires only on `TRUE`.
6. The Core does not provide multi-day durability. `ContextStore` and
   `FactStore` are interfaces with in-memory defaults.
7. Time is injected through `Clock`; the engine does not call `time.time()`.
8. `engine.compile()` locks configuration; adding a rule afterwards raises
   `EngineAlreadyCompiledError`.
9. Use `__slots__` on hot internal objects, never to constrain user payloads.
10. `Rule` and future evaluable types remain distinct implementations of the
    `Evaluable` protocol.

## Public API and files

- The guaranteed import surface is `from sinmonto import ...`, as listed in
  `sinmonto.__all__`. Do not document imports from internal modules such as
  `sinmonto._engine` or `sinmonto._core`.
- Internal Python modules use a leading underscore. Keep tests in `tests/`.
- Update `docs/core-spec.md`, `docs/usage.md` and `docs/production.md` when
  observable behavior or integration responsibilities change (and
  `docs/codec-format.md` with `docs/codec-vectors.json` if the encoding of
  values changes), and keep the French versions in `docs/fr/` in step with
  the English documents.
- The Core must remain free of runtime third-party dependencies.

## Tests

Run from the repository root:

```bash
python3 tests/run_all.py
python3 examples/end_to_end.py
```

For a single test module, pass its module name to the runner, for example:

```bash
python3 tests/run_all.py test_core
```

Do not weaken or delete existing tests to make a change pass. A code change
that affects a public contract must include a regression test and update the
relevant documentation.
