"""C3 (0.2) : modèle de concurrence vérifié exhaustivement.

1. Protocole du moteur, observé par un store espion : pendant une cascade,
   chaque entité est lue une fois (get_latest, à sa première visite) et la
   cascade se termine par un seul save_all() qui écrit, pour chaque entité,
   la version lue + 1 ; rien n'est écrit quand une erreur remonte.
2. Modèle : des évaluateurs qui suivent ce protocole (lectures, puis un
   save_all) sont entrelacés de toutes les façons possibles sur un vrai
   InMemoryContextStore. Dans chaque entrelacement : chaque évaluateur est
   validé ou reçoit StaleContextError ; un évaluateur validé a lu, pour
   chaque entité, l'état laissé par les validations précédentes (pas de
   mise à jour perdue : l'histoire est sérialisable dans l'ordre des
   validations) ; un évaluateur refusé n'a rien écrit ; le premier save_all
   exécuté réussit toujours (progrès).
3. Moteurs réels concurrents (threads) avec réessai : chaque compteur
   d'entité égale exactement le nombre d'évaluations validées qui l'ont
   touché.
"""

from __future__ import annotations

import itertools
import threading
import uuid
from decimal import Decimal

from sinmonto import (
    ContextStore,
    DecisionEngine,
    EngineConfig,
    Fact,
    FrozenContext,
    InMemoryContextStore,
    ManualClock,
    Rule,
    RuleEvaluationError,
    Signal,
    StaleContextError,
)

TS = Decimal("1")


def _signal(entity: str, payload: dict, fact_type: str = "t") -> Signal:
    return Signal(uuid.uuid4(), Fact(uuid.uuid4(), entity, fact_type, payload, TS),
                  fact_type, TS)


class SpyStore(ContextStore):
    def __init__(self) -> None:
        self.inner = InMemoryContextStore()
        self.calls: list = []

    def get_latest(self, entity_id):
        self.calls.append(("get_latest", entity_id))
        return self.inner.get_latest(entity_id)

    def save_all(self, contexts):
        contexts = list(contexts)
        self.calls.append(("save_all", [(c.entity_id, c.version) for c in contexts]))
        self.inner.save_all(contexts)


def _visit_engine(store, policy="continue") -> DecisionEngine:
    """Une cascade qui visite, dans l'ordre, les entités listées dans "path"."""
    def hop(ctx, fact):
        path = list(fact.payload["path"])
        out: list = [{"n": ctx.get("n", 0) + 1}]
        if fact.payload.get("crash_at") == len(path):
            raise RuntimeError("boom")
        if len(path) > 1:
            out.append(_signal(path[1], {"path": path[1:],
                                         "crash_at": fact.payload.get("crash_at")}))
        return out

    engine = DecisionEngine(clock=ManualClock(TS), context_store=store,
                            config=EngineConfig(max_derived_depth=10, rule_error_policy=policy))
    engine.add_rule(Rule("hop", action=hop))
    engine.compile()
    return engine


def test_c3_engine_reads_each_entity_once_and_saves_once() -> None:
    store = SpyStore()
    store.inner.save(FrozenContext("B", 4, {"n": 10}, (), TS))
    engine = _visit_engine(store)
    decision = engine.evaluate(_signal("A", {"path": ["A", "B", "A", "C", "B"]}))
    assert store.calls == [
        ("get_latest", "A"), ("get_latest", "B"), ("get_latest", "C"),
        ("save_all", [("A", 1), ("B", 5), ("C", 1)]),
    ]
    assert dict(decision.context_versions) == {"A": 1, "B": 5, "C": 1}
    assert store.inner.get_latest("A").values["n"] == 2  # deux visites, une version
    assert store.inner.get_latest("B").values["n"] == 12


def test_c3_nothing_is_saved_when_an_error_reaches_the_caller() -> None:
    store = SpyStore()
    engine = _visit_engine(store, policy="fail_loud")
    try:
        engine.evaluate(_signal("A", {"path": ["A", "B", "C"], "crash_at": 1}))
    except RuleEvaluationError:
        pass
    else:
        raise AssertionError("RuleEvaluationError attendue")
    assert [c for c in store.calls if c[0] == "save_all"] == []
    assert store.inner.get_latest("A") is None


# --- modèle exhaustif -----------------------------------------------------------

class _Evaluator:
    """Suit le protocole du moteur : lire chaque entité, puis un save_all."""

    def __init__(self, name: str, entities: tuple[str, ...]) -> None:
        self.name = name
        self.entities = entities
        self.read: dict[str, FrozenContext | None] = {}
        self.outcome: str | None = None

    def steps(self) -> int:
        return len(self.entities) + 1

    def step(self, store: InMemoryContextStore, index: int) -> None:
        if index < len(self.entities):
            entity = self.entities[index]
            self.read[entity] = store.get_latest(entity)
            return
        contexts = []
        for entity in self.entities:
            base = self.read[entity]
            version = (base.version if base else 0) + 1
            history = tuple(base.values["history"]) if base else ()
            contexts.append(FrozenContext(entity, version,
                                          {"history": history + (self.name,)}, (), TS))
        try:
            store.save_all(contexts)
            self.outcome = "committed"
        except StaleContextError:
            self.outcome = "stale"


def _interleavings(counts: list[int]):
    """Toutes les suites d'indices d'évaluateurs, chacun répété counts[i] fois."""
    total = sum(counts)
    if total == 0:
        yield ()
        return
    for i, c in enumerate(counts):
        if c:
            counts[i] -= 1
            for rest in _interleavings(counts):
                yield (i, *rest)
            counts[i] += 1


def _check_model(specs: list[tuple[str, tuple[str, ...]]], initial: dict[str, int]) -> int:
    runs = 0
    template = [_Evaluator(n, e) for n, e in specs]
    for order in _interleavings([ev.steps() for ev in template]):
        store = InMemoryContextStore()
        for entity, version in initial.items():
            store.save(FrozenContext(entity, version, {"history": ("init",)}, (), TS))
        evaluators = [_Evaluator(n, e) for n, e in specs]
        progress = [0] * len(evaluators)
        commits: list[_Evaluator] = []
        first_save_done = False
        for i in order:
            ev = evaluators[i]
            snapshot = {e: store.get_latest(e) for e in {x for _, es in specs for x in es}}
            ev.step(store, progress[i])
            progress[i] += 1
            if ev.outcome is not None and progress[i] == ev.steps():
                if not first_save_done:
                    assert ev.outcome == "committed", "le premier save_all doit réussir"
                    first_save_done = True
                if ev.outcome == "committed":
                    # sérialisable : il a lu exactement l'état courant
                    for entity in ev.entities:
                        assert ev.read[entity] is snapshot[entity], (order, ev.name)
                    commits.append(ev)
                else:
                    after = {e: store.get_latest(e) for e in snapshot}
                    assert after == snapshot, "un save_all refusé ne doit rien écrire"
        assert all(ev.outcome in ("committed", "stale") for ev in evaluators)
        # l'état final est celui de l'exécution en série des validés
        for entity in {x for _, es in specs for x in es}:
            expected = ("init",) if entity in initial else ()
            for ev in commits:
                if entity in ev.entities:
                    expected = expected + (ev.name,)
            final = store.get_latest(entity)
            got = tuple(final.values["history"]) if final else ()
            assert got == expected, (order, entity, got, expected)
        runs += 1
    return runs


def test_c3_every_interleaving_of_three_evaluators_is_serializable() -> None:
    specs = [("E1", ("A", "B")), ("E2", ("B", "C")), ("E3", ("C", "A"))]
    assert _check_model(specs, initial={}) == 1680
    assert _check_model(specs, initial={"A": 3, "C": 1}) == 1680


def test_c3_every_interleaving_of_two_overlapping_cascades_is_serializable() -> None:
    specs = [("E1", ("A", "B", "C")), ("E2", ("C", "B", "D"))]
    assert _check_model(specs, initial={"B": 2}) == 70
    disjoint = [("E1", ("A", "B")), ("E2", ("C", "D"))]
    assert _check_model(disjoint, initial={}) == 20


# --- moteurs réels concurrents ----------------------------------------------------

def test_c3_concurrent_engines_with_retry_lose_no_update() -> None:
    store = InMemoryContextStore()
    engines = [_visit_engine(store) for _ in range(3)]
    paths = [["A", "B"], ["B", "C"], ["C", "A"], ["A", "B", "C"], ["B"]]
    touched = {e: 0 for e in "ABC"}
    lock = threading.Lock()
    errors: list = []

    def worker(engine, k: int) -> None:
        try:
            for j in range(25):
                path = paths[(k + j) % len(paths)]
                while True:
                    try:
                        engine.evaluate(_signal(path[0], {"path": path}))
                        break
                    except StaleContextError:
                        continue
                with lock:
                    for e in path:
                        touched[e] += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(engine, k))
               for k, engine in enumerate(engines)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert errors == []
    for entity, count in touched.items():
        latest = store.get_latest(entity)
        assert latest.values["n"] == count, (entity, latest.values["n"], count)
    assert list(itertools.islice(touched.values(), 1))  # non vide
