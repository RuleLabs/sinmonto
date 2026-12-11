---
name: Bug report
about: Report incorrect behavior of the engine
title: "[bug] "
labels: bug
---

## Expected behavior

## Observed behavior

## Reproduce

```python
# the smallest possible example that shows the problem
```

## Environment
- `sinmonto` version (`sinmonto.__version__`):
- Python (`python3 --version`):
- OS / environment (Linux, macOS, Windows...):

## Error trace or test output (if relevant)
Paste the full error trace here, or the output of
`python3 tests/run_all.py` run from a clone of the repository.

## Note
Some limitations are **intentional** and documented with the test that shows
them (`duration_ms` at zero, non-persistent in-memory stores, etc.).
Check the "Known limitations" section of the
[README](https://github.com/RuleLabs/sinmonto/blob/main/README.md#known-limitations)
and section 8 of
[`docs/core-spec.md`](https://github.com/RuleLabs/sinmonto/blob/main/docs/core-spec.md)
before opening. Do not report a security vulnerability here: follow
[`SECURITY.md`](https://github.com/RuleLabs/sinmonto/blob/main/SECURITY.md).
