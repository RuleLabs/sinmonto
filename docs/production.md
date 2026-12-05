# Using Sinmonto in production

*[Version française](./fr/production.md)*

This guide sets out the operational limits of the Core. The in-memory stores
provided are suitable for tests, demos and prototypes. An application that
needs durable persistence, retention or coordination between processes must
provide suitable adapters.

## 1. The cycle of an evaluation

The application registers the rules, calls `compile()`, then passes a
`Signal` to `DecisionEngine.evaluate()`. The engine returns a `Decision` after
processing the queue of derived signals. The returned `Effect` objects are
data objects: the application is responsible for executing them.

A rule's mutable state lives during its evaluation. A rule's context deltas
are applied only if it matches. If a rule crashes, the direct mutations of
the context made during that rule are rolled back before the error is
handled.

The engine saves a context at each cascade hop, not at the end of a global
transaction. An error at a later hop can therefore occur after one or more
earlier contexts have already been saved. The Core offers no transactional
rollback of the whole cascade. This point matters when several entities are
touched by the same signal.

## 2. Concurrency and `StaleContextError`

### A single engine

Calls to `evaluate()` on one `DecisionEngine` instance are serialized by a
reentrant lock. This prevents two threads using that instance from advancing
the same engine at the same time. This lock is not shared by other instances,
nor by other processes.

### Several engines sharing a store

The contract of `ContextStore.save()` is to reject a context version that is
not strictly greater than the version already saved for the same entity.
`InMemoryContextStore` performs the comparison and the write under a lock. If
two engines read the same version and then compute the same next version
number, only one can save it; the other receives `StaleContextError` instead
of silently overwriting the concurrent work.

`StaleContextError` propagates to the caller of `evaluate()`, whatever the
internal rule error policy. It is not a rule error and the engine does not
turn it into an ordinary `RuleTrace`. No automatic retry is performed.

### Reacting to a stale context

The caller has two strategies: serialize the evaluations of an entity itself
(a single writer per entity), or catch `StaleContextError`, reread the
current context and run the evaluation again with the signal concerned. Such
a retry re-executes the rules: their actions must therefore be idempotent and
must not perform external effects themselves. Prefer returning an `Effect`,
then handling that effect separately with a deduplication policy suited to
the application.

### What a retry replays

`evaluate()` is not transactional across hops: each hop commits its context.
If a derived hop fails (for example under the `fail_loud` policy), the
context of hop 0 is already saved. Running the same signal again then
replays hop 0 on top of that context. Example fixed by
`test_c1_retry_after_hop_error_replays_hop_zero`: a hop 0 rule increments
`n`, a hop 1 rule raises; after the first call, the context is at version 1
with `n=1`; after the retry, at version 2 with `n=2`. An application that
retries must therefore take already committed contexts into account, or
design its rules so that replaying hop 0 has no consequence.

A custom store must itself implement the atomic version check in `save()`. A
plain `get_latest()` followed by an unconditional write does not protect
against lost updates.

## 3. In-memory stores and retention

The built-in stores live in RAM and are not persistent. They survive neither
the process stopping nor its restart. They do not share their state between
several processes.

### `InMemoryContextStore`

The store keeps the latest `FrozenContext` for each `entity_id`. It has no
size limit, no TTL and no eviction mechanism. Its memory use therefore grows
with the number of distinct entity identifiers and the size of their
contexts. It is suited to trials, demos and prototypes, not to production
retention without an explicit policy.

### `InMemoryFactStore`

The store uses a circular buffer and keeps at most `max_facts` facts; the
default value is `100_000`. When full, the oldest fact is evicted when a new
fact identifier is added. The limit is on the number of facts, not on the
total size in bytes. Putting a fact again with an identifier already present
replaces the stored value without adding a second position in the buffer
order.

`InMemoryFactStore` is excluded from the concurrency guarantee of section 2.
The engine calls only `append()`, always under its instance's lock; reads
made by the application do not go through that lock. `get()` and `query()`
walk the store's state without a lock shared with `append()`. A `query()`
that runs concurrently with appends can raise
`RuntimeError: deque mutated during iteration` or `KeyError`; no consistent
view is guaranteed during appends or evictions, and concurrent `append()`
calls coming from several engines or threads are not synchronized either.
The caller must serialize these operations or provide a `FactStore` suited
to its concurrency model.

### Decision traces

The Core returns `DecisionTrace` in each `Decision`, but the in-memory stores
do not themselves keep decision traces. The retention clause that covers
traces applies to an adapter that chooses to store them; it creates no
automatic retention in the Core.

## 4. Causality, cascade and errors

The cascade processes derived signals in FIFO order. The context of each hop
is loaded and saved under the entity identifier of that hop's signal. The
final `Decision` keeps the identity of the root signal; it aggregates the
effects and traces of the cascade, but does not return a separate `Decision`
for each entity touched.

The default derived depth is at most three hops, in addition to the root hop.
With the default internal `continue` policy, a signal that would exceed the
limit is dropped, an error entry is added to the trace and
`Decision.has_errors` is `True`. The `fail_loud` policy, if enabled in the
internal configuration, raises `MaxDerivedDepthExceededError`. These internal
options are not a public configuration interface in the current constructor.

`Decision.context_version` is the latest version of the root context when the
cascade is over. The aggregated trace has no `entity_id` field per
`RuleTrace`, and the recipe
`any(t.hop > 0 for t in decision.trace.rule_traces)` does not see a derived
signal that triggers no candidate rule. See also the
[Core contract](./core-spec.md#4-evaluation-order-and-decision).

## 5. Application responsibilities

- Choose durable storage and a retention policy if state must survive a
  restart or grow beyond a prototype.
- Define the concurrency strategy between engines, threads and processes.
- Make actions idempotent, in particular if the caller retries after
  `StaleContextError`.
- Guarantee the order of evaluations. The engine processes each call to
  `evaluate()` in the order it receives it; across several threads, the lock
  prevents interleaving but does not fix an order. The determinism
  guarantees assume the same signals submitted in the same order: if order
  matters for an entity, the application fixes it before calling the engine.
- Execute the `Effect` objects after the decision and provide the
  deduplication or delivery guarantees suited to its system.
- Do not assume that a whole cascade is transactional; a context saved at an
  earlier hop can persist if a later hop fails.
- Serialize access to `InMemoryFactStore` when reads and writes can overlap,
  or provide a thread-safe adapter.

The Core promises neither durable persistence, nor distributed coordination,
nor exactly-once effects, nor atomic rollback of a complete cascade. These
guarantees belong to the application and its adapters.

## 6. Useful checks

The repository's test suite covers, among others:

- `test_c1_store_stale_save_raises`
- `test_c1_engine_two_threads_no_lost_update`
- `test_c1_two_engines_shared_store_stale_error`
- `test_c1_retry_after_hop_error_replays_hop_zero`
- `test_d1_alternating_entities_do_not_leak_context`
- `test_d1_cross_entity_cycle_stops_at_max_depth_with_trace`
- `test_c2_values_nested_mutation_raises`
- `test_c3_fact_payload_nested_mutation_raises`
- `test_e2_core_has_only_stdlib_or_internal_static_imports`
