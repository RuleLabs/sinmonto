# Benchmark 0.2.0

*[Version française](../fr/benchmarks/latest.md)*

Measured figures, not estimates. They come from `scripts/benchmark.py`, run
from the repository root; the script writes `benchmark_results.json` with its
environment. Another machine will give other absolute values: the shape of the
curves is portable, the microseconds are not.

## Environment and method

- CPython 3.13.18, 4 vCPUs, Linux x86_64, shared machine (cloud environment).
- Each value is the median of 15 complete runs of the script. Each round runs
  0.2.0, 0.1.0, then 0.1.0 again, in an order that alternates from one round
  to the next. A comparison with 0.1.0 is the median of the per-round ratios;
  the second run of 0.1.0 measures the noise of the machine (A/A control, last
  section).
- Measured code: `sinmonto/` at commit `09b6a87`; 0.1.0 at commit `d31a827`,
  with the same script.
- The scenarios are the same for both versions, with one difference: in 0.2.0
  a comparison on an absent field is `UNKNOWN`, so the indexed rules are
  written `Field(f).exists() & (Field(f) >= 0)`; in 0.1.0 they are written
  `Field(f) >= 0` (an absent field made the comparison false, and `exists()`
  did not exist).

## Evaluation and the role of the index

One fact, `n` compiled rules. *Indexed*: one rule concerns the fact, the
others test, behind `exists()`, fields that the fact does not have. *Scoped*:
one rule has the fact's type in its scope (`on=`), the others have other
types. *All candidates*: every rule is a candidate and fires. *Absent fields*:
every rule tests a field without `exists()`, and the fact has only the field
of the first one: the others are `UNKNOWN`.

| Rules | Indexed | Scoped | All candidates | Absent fields |
|---:|---:|---:|---:|---:|
| 1 | 23.0 µs | 21.0 µs | 20.4 µs | 20.5 µs |
| 10 | 22.9 µs | 20.8 µs | 47.4 µs | 37.6 µs |
| 50 | 22.4 µs | 20.7 µs | 157 µs | 102 µs |
| 100 | 22.7 µs | 20.3 µs | 294 µs | 181 µs |
| 500 | 22.5 µs | 21.0 µs | 1,431 µs | 858 µs |
| 1,000 | 22.8 µs | 21.7 µs | 3,022 µs | 1,813 µs |

With the index or a scope, the cost follows the number of candidate rules, not
the number of compiled rules: with 1,000 rules, an evaluation costs 22.8 µs,
as with one. Each candidate that fires adds about 3.0 µs. A comparison without
`exists()` on a field that a fact may lack makes its rule a candidate for
every fact: it is evaluated, about 1.8 µs each, and reported as `UNKNOWN` in
`Decision.unknown_rules` instead of being taken as false. `exists()` or `on=`
keeps such a rule out of the facts it does not concern.

## Actions (20 rules fired)

| Action return | Median |
|---|---:|
| `None` | 74.6 µs |
| `Effect` | 116 µs |
| context delta | 96.6 µs |

## Derived-signal cascade

| Depth | Hops | Median |
|---:|---:|---:|
| 0 | 1 | 19.5 µs |
| 1 | 2 | 36.8 µs |
| 2 | 3 | 50.0 µs |
| 3 | 4 | 62.5 µs |
| 5 | 6 | 85.2 µs |
| 8 | 9 | 118 µs |
| 10 | 11 | 140 µs |

| Depth × branching | Rule evaluations | Median |
|---:|---:|---:|
| 3 × 2 | 15 | 179 µs |
| 4 × 2 | 31 | 352 µs |
| 5 × 2 | 63 | 714 µs |
| 4 × 3 | 121 | 1,316 µs |
| 6 × 2 | 127 | 1,427 µs |

A linear cascade costs one more hop at each level; branching grows with the
size of the signal graph, which the application controls. The whole cascade is
saved once, at the end, in one atomic `save_all()`.

## Error policy (one rule that raises)

| Policy | Median |
|---|---:|
| `continue` | 15.4 µs |
| `fail_fast` | 15.2 µs |
| `fail_loud` | 5.3 µs |

`fail_loud` stops the evaluation at the first exception and saves nothing;
`continue` and `fail_fast` trace the error and assemble a complete `Decision`.

## `InMemoryFactStore.query()` (one entity)

| Stored facts | Median |
|---:|---:|
| 1,000 | 62.7 µs |
| 5,000 | 334 µs |
| 10,000 | 707 µs |
| 50,000 | 3,956 µs |
| 100,000 | 8,123 µs |

Linear scan, with no per-entity index: the in-memory store is meant for tests,
demos and prototypes, not as an analytical database (see
[`production.md`](../production.md)).

## Compilation

| Rules | Median (rule creation and `compile()`) |
|---:|---:|
| 1 | 24.1 µs |
| 10 | 107 µs |
| 100 | 920 µs |
| 1,000 | 9,532 µs |
| 5,000 | 51,467 µs |

Compilation costs about 9.5 µs per rule (1.1 µs in 0.1.0). It checks each rule
and the reference value of each condition, evaluates each condition once on
the empty fact to build the exact index, runs the analysis of section 5 of the
[specification](../core-spec.md), and computes the fingerprint: the SHA-256 of
the canonical description of all the rules. It is paid once, when the engine
starts: 9,532 µs for 1,000 rules.

## Comparison with a bare Python loop

| Rules | Bare loop | Sinmonto | Ratio |
|---:|---:|---:|---:|
| 1 | 0.11 µs | 20.5 µs | ×191 |
| 10 | 0.29 µs | 47.3 µs | ×165 |
| 50 | 0.98 µs | 159 µs | ×162 |
| 100 | 1.9 µs | 297 µs | ×158 |
| 500 | 7.7 µs | 1,431 µs | ×187 |
| 1,000 | 14.6 µs | 2,991 µs | ×205 |

The bare loop does almost nothing: no trace, no `Fact`, no context, no
validation. The ratio measures the price of these guarantees, not a comparison
with another rule engine.

## Memory

| Evaluations | `tracemalloc` peak |
|---:|---:|
| 500 | 393 KiB |
| 1,000 | 714 KiB |
| 2,000 | 1,375 KiB |

The growth comes from the facts and the latest context kept per entity in the
in-memory stores (retention: see [`production.md`](../production.md)).

## Against 0.1.0

Each 0.2.0 run is paired with the 0.1.0 run of the same round; *Ratio* is the
median of the per-round ratios, 0.2.0 / 0.1.0. *A/A* compares the two 0.1.0
runs of each round, the same way: it shows the noise of the machine.

| Scenario | Size | 0.1.0 | 0.2.0 | Ratio | A/A |
|---|---:|---:|---:|---:|---:|
| `eval_selective_index` | 1 | 10.1 µs | 23.0 µs | ×2.27 | ×1.00 |
| `eval_selective_index` | 10 | 10.4 µs | 22.9 µs | ×2.23 | ×1.00 |
| `eval_selective_index` | 50 | 10.7 µs | 22.4 µs | ×2.11 | ×1.02 |
| `eval_selective_index` | 100 | 11.6 µs | 22.7 µs | ×1.92 | ×0.99 |
| `eval_selective_index` | 500 | 17.0 µs | 22.5 µs | ×1.34 | ×1.00 |
| `eval_selective_index` | 1,000 | 23.9 µs | 22.8 µs | ×0.95 | ×1.04 |
| `eval_all_candidates` | 1 | 10.1 µs | 20.4 µs | ×2.01 | ×1.00 |
| `eval_all_candidates` | 10 | 28.3 µs | 47.4 µs | ×1.67 | ×1.00 |
| `eval_all_candidates` | 50 | 106 µs | 157 µs | ×1.47 | ×1.00 |
| `eval_all_candidates` | 100 | 205 µs | 294 µs | ×1.43 | ×1.00 |
| `eval_all_candidates` | 500 | 994 µs | 1,431 µs | ×1.42 | ×1.01 |
| `eval_all_candidates` | 1,000 | 2,075 µs | 3,022 µs | ×1.44 | ×1.00 |
| `action_none` | 20 | 47.6 µs | 74.6 µs | ×1.58 | ×0.98 |
| `action_effect` | 20 | 81.7 µs | 116 µs | ×1.41 | ×1.01 |
| `action_context` | 20 | 80.0 µs | 96.6 µs | ×1.20 | ×0.99 |
| `cascade_linear` | 0 | 9.6 µs | 19.5 µs | ×2.05 | ×1.00 |
| `cascade_linear` | 1 | 19.8 µs | 36.8 µs | ×1.86 | ×1.00 |
| `cascade_linear` | 2 | 30.3 µs | 50.0 µs | ×1.65 | ×1.01 |
| `cascade_linear` | 3 | 40.7 µs | 62.5 µs | ×1.54 | ×1.00 |
| `cascade_linear` | 5 | 61.0 µs | 85.2 µs | ×1.39 | ×1.00 |
| `cascade_linear` | 8 | 89.0 µs | 118 µs | ×1.31 | ×0.99 |
| `cascade_linear` | 10 | 110 µs | 140 µs | ×1.28 | ×1.01 |
| `cascade_branching` | 3 × 2 | 146 µs | 179 µs | ×1.21 | ×0.99 |
| `cascade_branching` | 4 × 2 | 304 µs | 352 µs | ×1.16 | ×1.01 |
| `cascade_branching` | 5 × 2 | 632 µs | 714 µs | ×1.14 | ×1.01 |
| `cascade_branching` | 4 × 3 | 1,192 µs | 1,316 µs | ×1.09 | ×1.01 |
| `cascade_branching` | 6 × 2 | 1,270 µs | 1,427 µs | ×1.12 | ×1.00 |
| `error_policy` | `continue` | 11.2 µs | 15.4 µs | ×1.38 | ×1.01 |
| `error_policy` | `fail_fast` | 11.0 µs | 15.2 µs | ×1.38 | ×1.02 |
| `error_policy` | `fail_loud` | 3.3 µs | 5.3 µs | ×1.61 | ×1.04 |
| `factstore_query` | 1,000 | 58.8 µs | 62.7 µs | ×1.06 | ×1.02 |
| `factstore_query` | 5,000 | 305 µs | 334 µs | ×1.08 | ×1.03 |
| `factstore_query` | 10,000 | 652 µs | 707 µs | ×1.05 | ×1.02 |
| `factstore_query` | 50,000 | 3,719 µs | 3,956 µs | ×1.07 | ×1.01 |
| `factstore_query` | 100,000 | 7,774 µs | 8,123 µs | ×1.08 | ×1.04 |
| `compile` | 1 | 1.9 µs | 24.1 µs | ×13.4 | ×1.04 |
| `compile` | 10 | 11.0 µs | 107 µs | ×9.68 | ×1.01 |
| `compile` | 100 | 101 µs | 920 µs | ×9.19 | ×1.01 |
| `compile` | 1,000 | 1,126 µs | 9,532 µs | ×8.46 | ×0.98 |
| `compile` | 5,000 | 5,813 µs | 51,467 µs | ×8.93 | ×0.99 |
| `memory_after_evaluations` | 500 | 365 KiB | 393 KiB | ×1.08 | ×1.00 |
| `memory_after_evaluations` | 1,000 | 662 KiB | 714 KiB | ×1.08 | ×1.00 |
| `memory_after_evaluations` | 2,000 | 1,299 KiB | 1,375 KiB | ×1.06 | ×1.00 |

The A/A column stays between ×0.98 and ×1.04: a larger difference comes from
the code, not from the machine. Where the differences come from:

- **A fixed cost per evaluation**: 20.4 µs with one rule, against 10.1 µs.
  Each evaluation now records its hops, checks what the context store returns,
  builds the new contexts and saves them in one atomic `save_all()`, and
  computes the deterministic `trace_id`, a hash where 0.1.0 drew a random
  UUID. This cost does not grow with the number of rules: with the index,
  0.2.0 evaluates one candidate among 1,000 rules in 22.8 µs, against 23.9 µs
  for 0.1.0, which walked the whole registration order.
- **A cost per candidate**: about 3.0 µs per rule that fires, against 2.1 µs
  (×1.45). Each leaf is evaluated in three-valued logic, with an exact
  comparison across number types, and after each rule that fires the context
  is frozen again: this is what lets the engine check the declared writes and
  restore the context exactly when a rule fails.
- **Compilation**: ×8.46, paid once, when the engine starts (see Compilation
  above).
- **`InMemoryFactStore.query()`**: +5 to +8%. The scan copies the list of
  facts under the lock that isolates it from a concurrent `append()`.
- **Memory**: +6 to +8%. The measured window includes building the engine,
  which keeps more per rule in 0.2.0 (exact index, descriptions for the
  fingerprint, analysis); what each evaluation leaves in the stores is the
  same in both versions.
