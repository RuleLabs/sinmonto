# Contributing to sinmonto

*[Version française](./docs/fr/CONTRIBUTING.md)*

Thanks for your interest in `sinmonto` (*Sɛ́n mɔto*, Fon for “rule engine”).
The project is maintained by its author and **does not accept code
contributions**: pull requests and patches from outside the project are not
merged. Bug reports and questions are welcome as GitHub issues.

## Before you start

1. Read [`README.md`](README.md) for installation and known limitations.
2. Read [`docs/core-spec.md`](docs/core-spec.md) for the observable Core
   contract and public API.
3. For implementation details, read [`AGENTS.md`](AGENTS.md) and
   [`docs/production.md`](docs/production.md) where relevant.

## Core invariants

1. No full Rete network; alpha indexing remains lightweight.
2. Context is mutable within a cycle and frozen at commit; it is not a
   persistent data structure.
3. `Signal` and `Fact` are distinct types.
4. Rules describe effects as data; an external executor applies them.
5. Evaluated conditions are represented in the trace.
6. The Core does not provide multi-day durability; default stores are in-memory.
7. Time is injected through `Clock`.
8. `engine.compile()` locks configuration.
9. User payloads are not constrained with `__slots__`.
10. The `Evaluable` protocol does not replace distinct domain types.

## Install and test

```bash
python -m pip install .
python3 tests/run_all.py
python3 examples/end_to_end.py
```

The runtime Core has no third-party dependencies. Tests use the standard
library runner; `pytest` is not required.

## Report a bug or propose a change

Open a GitHub issue. A useful report states what was expected, what happened,
the smallest way to reproduce it, and the relevant test output.

- A proposal that changes observable behavior or the API should name the
  public contract it affects.
- Features outside the defined release scope are decided by the maintainer.
- Use the public names exported from `sinmonto` in examples, not
  implementation modules such as `sinmonto._core`.
- Do not report a security vulnerability in a public issue: follow
  [`SECURITY.md`](SECURITY.md).

## License

`sinmonto` is released under the Apache License 2.0; see [`LICENSE`](LICENSE).
