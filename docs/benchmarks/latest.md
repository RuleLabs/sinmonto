# Benchmark 0.1.0

*[Version française](../fr/benchmarks/latest.md)*

Measured figures, not estimates. They come from `scripts/benchmark.py`, run
from the repository root; the script writes `benchmark_results.json` with its
environment. Another machine will give other absolute values: the shape of
the curves is portable, the microseconds are not.

## Environment and method

- CPython 3.13.18, 4 vCPUs, Linux x86_64, shared
  machine (cloud environment). On this machine, the same version measured
  several times varies by up to about ±15% over 5 runs and ±6% over 15
  (A/A control below).
- Each value is the median of 15 complete runs of the
  script, alternated with rc6 for the comparison in the last section.
- Measured tree: `7f403dea0a1d…` (commit `11afa41`).
  Later 0.1.0 changes (documentation, version, changelog, license,
  messages and docstrings translated into English) do not change the logic
  of the measured code: identical syntax tree, strings aside.

## Evaluation and the role of the index

| Rules | Single candidate (indexed) | All candidates |
|---:|---:|---:|
| 1 | 10.1 µs | 10.3 µs |
| 10 | 10.5 µs | 28.5 µs |
| 50 | 11.0 µs | 106 µs |
| 100 | 11.6 µs | 202 µs |
| 500 | 17.0 µs | 987 µs |
| 1,000 | 24.0 µs | 2,067 µs |

The cost depends on the number of candidate rules for a fact, not on the number
of compiled rules. What remains with a single candidate comes from walking the
registration order, kept for deterministic tie-breaking.

## Actions (20 rules fired)

| Action return | Median |
|---|---:|
| `None` | 47.4 µs |
| `Effect` | 83.1 µs |
| context delta | 79.9 µs |

## Derived-signal cascade

| Depth | Hops | Median |
|---:|---:|---:|
| 0 | 1 | 9.5 µs |
| 1 | 2 | 20.0 µs |
| 2 | 3 | 30.6 µs |
| 3 | 4 | 41.3 µs |
| 5 | 6 | 61.9 µs |
| 8 | 9 | 90.4 µs |
| 10 | 11 | 111 µs |

| Depth × branching | Rule evaluations | Median |
|---:|---:|---:|
| 3 × 2 | 15 | 146 µs |
| 4 × 2 | 31 | 305 µs |
| 5 × 2 | 63 | 636 µs |
| 4 × 3 | 121 | 1,192 µs |
| 6 × 2 | 127 | 1,272 µs |

A linear cascade costs one more hop at each level; branching grows with the
size of the signal graph, which the application controls.

## Error policy (one rule that raises)

| Policy | Median |
|---|---:|
| `continue` | 11.3 µs |
| `fail_fast` | 11.3 µs |
| `fail_loud` | 3.3 µs |

`fail_loud` stops the evaluation at the first exception; `continue` and
`fail_fast` trace the error and assemble a complete `Decision`.

## `InMemoryFactStore.query()` (one entity)

| Stored facts | Median |
|---:|---:|
| 1,000 | 60.5 µs |
| 5,000 | 309 µs |
| 10,000 | 660 µs |
| 50,000 | 3,726 µs |
| 100,000 | 7,639 µs |

Linear scan, with no per-entity index: the in-memory store is meant for tests,
demos and prototypes, not as an analytical database (see
[`production.md`](../production.md)).

## Compilation

| Rules | Median (rule creation and `compile()`) |
|---:|---:|
| 1 | 1.9 µs |
| 10 | 11.1 µs |
| 100 | 102 µs |
| 1,000 | 1,129 µs |
| 5,000 | 5,766 µs |

## Comparison with a bare Python loop

| Rules | Bare loop | Sinmonto | Ratio |
|---:|---:|---:|---:|
| 1 | 0.11 µs | 9.9 µs | ×89 |
| 10 | 0.28 µs | 28.0 µs | ×101 |
| 50 | 0.96 µs | 105 µs | ×165 |
| 100 | 3.0 µs | 203 µs | ×103 |
| 500 | 7.5 µs | 991 µs | ×213 |
| 1,000 | 18.8 µs | 2,065 µs | ×112 |

The bare loop does almost nothing: no trace, no `Fact`, no context, no
validation. The ratio measures the price of these guarantees, not a comparison
with another rule engine.

## Memory

| Evaluations | `tracemalloc` peak |
|---:|---:|
| 500 | 365 KiB |
| 1,000 | 662 KiB |
| 2,000 | 1,299 KiB |

The growth comes from the facts and the latest context kept per entity in
the in-memory stores (retention: see [`production.md`](../production.md)).

## No regression against 0.1.0rc6

Each 0.1.0 run is paired with an rc6 run from the same round; the criterion
applies to the median of the paired differences per scenario. Threshold:
at most +5% per scenario, none above +10%, any excess over +5% attributed
to a 0.1.0 guarantee; memory at most +5%. An A/A control (rc6 against rc6,
same rounds) gives the noise of the machine.

- 0.1.0: 55 rows under the threshold, 0 to attribute, 0 above +10%.
- A/A control: 55 rows under the threshold; largest median difference +6.1%.

Largest decreases: `handcoded_vs_sinmonto` rules=500: -28.9%; `handcoded_vs_sinmonto` rules=1000: -28.5%; `eval_all_candidates` rules=500: -28.1%.
