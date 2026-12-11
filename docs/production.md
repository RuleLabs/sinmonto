# Using Sinmonto in production

*[Version française](./fr/production.md)*

This guide sets out what the Core guarantees in operation and what remains
with the application. The in-memory stores provided are suitable for tests,
demos and prototypes. An application that needs durable persistence,
retention or coordination between processes provides suitable adapters, such
as `sinmonto-sqlite`.

## 1. The cycle of an evaluation

The application registers the rules, calls `compile()`, then passes a
`Signal` to `DecisionEngine.evaluate()`. The engine processes the signal and
its cascade of derived signals, saves the contexts, and returns a
`Decision`. The returned `Effect` objects are data: the application executes
them.

During the cascade, each entity has one working context. A rule's context
changes are kept only if its condition is `TRUE` and it completes; if it
fails, every change it made is rolled back before the error is handled. At
the end of the cascade, the engine saves one new version per entity visited,
in one call to `ContextStore.save_all()`, which saves all of them or none.
If an exception reaches the caller before or during that call
(`StaleContextError`, `ClockError`, `FactSchemaError`, or a rule error under
`fail_loud`), no context of the evaluation is saved.

The fact store is the log of the facts evaluated: each fact is appended at
the start of its hop, and stays there if the evaluation fails afterwards. It
is not part of the atomic save of contexts.

## 2. Concurrency and `StaleContextError`

### A single engine

Calls to `evaluate()` on one `DecisionEngine` instance are serialized by a
reentrant lock. This lock is not shared by other instances, nor by other
processes.

### Several engines sharing a store

The contract of `ContextStore.save_all()` is to save the contexts of one
evaluation atomically, and to reject the whole save if one version is not
strictly greater than the version already saved for its entity.
`InMemoryContextStore` performs the check and the writes under a lock. If two
engines read the same version of an entity, only one can save the next
version; the other receives `StaleContextError` instead of silently
overwriting the concurrent work, and saves nothing for any entity.

`StaleContextError` propagates to the caller of `evaluate()`, whatever the
rule error policy. It is not a rule error and the engine does not retry. The
repository checks this protocol exhaustively: every interleaving of three
overlapping evaluations, and of two overlapping cascades over two entities,
is equivalent to running them one after the other in the order of their
saves.

### Reacting to a stale context

The caller has two strategies: serialize the evaluations of an entity itself
(a single writer per entity), or catch `StaleContextError` and evaluate the
signal again. A failed evaluation saves nothing, so a retry starts from the
stored state, as if the failed attempt had not happened. The retry
re-executes the rules: their actions must not perform external effects
themselves. Return an `Effect`, then handle it after the decision with a
deduplication policy suited to the application.

### A custom store

A custom store implements the atomic version check in `save_all()` itself,
for every context of the call: in a SQL database, one transaction that
locks the rows or the database, reads the stored versions, and writes all
contexts or none. A `get_latest()` followed by an unconditional write does
not protect against lost updates.

`get_latest(entity_id)` returns `None` or the latest `FrozenContext` of that
entity. Any other answer, such as the context of another entity after a
wrong key in a cache, raises `ContextCorruptionError`, whatever the error
policy: the engine stops the evaluation and saves nothing, rather than
deciding on the state of another entity.

## 3. In-memory stores and retention

The built-in stores live in RAM and are not persistent. They survive neither
the process stopping nor its restart. They do not share their state between
several processes.

### `InMemoryContextStore`

The store keeps the latest `FrozenContext` of each `entity_id`, with no size
limit, TTL or eviction: evicting a context would restart its entity at
version 1 and break the version check that prevents lost updates. Its memory
use grows with the number of distinct entities and the size of their
contexts. Retention is a policy of a durable store.

### `InMemoryFactStore`

The store keeps at most `max_facts` facts (100,000 by default) in a ring
buffer: when it is full, the oldest fact is evicted. The limit is on the
number of facts, not on their size in bytes. Appending a known `fact_id`
again replaces the stored fact without a second position. Every operation
holds the store's lock, so `get()` and `query()` see a consistent state while
other threads append. `query()` scans the facts in insertion order: it is
meant for tests and prototypes, not as an analytical database.

### Decision traces

The Core returns a `DecisionTrace` in each `Decision`; the stores do not keep
traces. Keeping them, and for how long, belongs to the application.

## 4. Causality, cascade and errors

The cascade processes derived signals in FIFO order. Each hop works on the
context of its signal's entity; the deltas of a hop are visible to the later
hops of the same entity, never to other entities. The `Decision` keeps the
identity of the root signal and aggregates the effects and traces of the
whole cascade. `Decision.context_versions` gives the version written for each
entity, each `RuleTrace` carries the `entity_id` of its hop, and
`DecisionTrace.hops` lists every signal of the cascade, including those where
no rule fired.

The derived depth is at most `max_derived_depth` hops beyond the root (3 by
default, set with `EngineConfig`). With the `continue` and `fail_fast`
policies, a signal that would exceed it is dropped, listed in `hops` with
status `"dropped"`, and `Decision.has_errors` is `True`. With `fail_loud`,
`MaxDerivedDepthExceededError` reaches the caller and nothing is saved.

A rule whose condition is `UNKNOWN` does not fire; `Decision.has_unknowns`
and `Decision.unknown_rules` report it. A guardrail that must fail closed
refuses when `has_errors or has_unknowns` is true.

## 5. Application responsibilities

- Choose durable storage and a retention policy if state must survive a
  restart or grow beyond a prototype.
- Define the concurrency strategy between engines, threads and processes,
  and retry after `StaleContextError` where it fits.
- Keep actions free of external side effects, so that a retry is safe.
- Guarantee the order of evaluations. The engine processes each call to
  `evaluate()` in the order it receives it; across several threads, the lock
  prevents interleaving but does not fix an order. The determinism
  guarantees assume the same signals submitted in the same order: if order
  matters for an entity, the application fixes it before calling the engine.
- Execute the `Effect` objects after the decision, with the deduplication or
  delivery guarantees suited to its system.
- Decide what an `UNKNOWN` condition means for each decision: refuse, ask a
  human, or accept.
- Inject a clock that does not go back in time for an entity.

The Core guarantees that the contexts of one evaluation are saved together
or not at all, given a store whose `save_all()` honors its contract. It
promises neither durable persistence, nor distributed coordination, nor
exactly-once effects: these belong to the application and its adapters.

## 6. Useful checks

The repository's test suite covers, among others:

- `test_c1_store_stale_save_raises`
- `test_c1_engine_two_threads_no_lost_update`
- `test_c1_two_engines_shared_store_stale_error`
- `test_c1_retry_after_hop_error_is_idempotent`
- `test_c3_nothing_is_saved_when_an_error_reaches_the_caller`
- `test_c3_every_interleaving_of_three_evaluators_is_serializable`
- `test_c3_concurrent_engines_with_retry_lose_no_update`
- `test_save_all_is_all_or_nothing`
- `test_d1_alternating_entities_do_not_leak_context`
- `test_d1_cross_entity_cycle_stops_at_max_depth_with_trace`
- `test_c1_fact_store_query_is_isolated_from_append`
- `test_c2_values_nested_mutation_raises`
- `test_e2_core_runs_without_network_processes_or_file_writes`
