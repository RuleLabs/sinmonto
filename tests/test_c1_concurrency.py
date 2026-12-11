"""Tests C1 du Release Gate 0.1.0 : concurrence, mise à jour perdue.

Trois niveaux : le store (comparaison atomique), le moteur (verrou
d'instance), deux moteurs sur un même store ; plus le réessai après une
erreur au hop 1. Voir release-gates/0.1.0.md (C1, DEC-5).

0.2 : la cascade est enregistrée en un seul save_all() atomique ; le réessai
après une erreur au hop 1 ne rejoue plus le hop 0 par-dessus un état
partiellement enregistré (rien n'a été enregistré).
"""

from __future__ import annotations

import threading
import time
import uuid
from decimal import Decimal

from sinmonto import (
    DecisionEngine, EngineConfig, EngineRuntimeError, Fact, Field, FrozenContext,
    InMemoryContextStore, ManualClock, Rule, RuleEvaluationError, Signal,
    StaleContextError,
)

TS = Decimal("1")
_n = [1000]


def _nid() -> uuid.UUID:
    _n[0] += 1
    return uuid.UUID(int=_n[0])


def _signal(payload: dict, entity: str = "e1", fact_type: str = "t") -> Signal:
    fact = Fact(_nid(), entity, fact_type, payload, TS)
    return Signal(_nid(), fact, fact_type, TS)


def _commit(entity: str, base: int, key: str) -> FrozenContext:
    return FrozenContext(entity, base + 1, {key: True}, (_nid(),), TS)


# --- niveau store --------------------------------------------------------

def test_c1_store_stale_save_raises() -> None:
    store = InMemoryContextStore()
    first, second = _commit("e", 0, "A"), _commit("e", 0, "B")  # deux versions 1
    store.save(first)
    try:
        store.save(second)
    except StaleContextError as err:
        assert (err.entity_id, err.stored_version, err.received_version) == ("e", 1, 1)
        assert isinstance(err, EngineRuntimeError)
    else:
        raise AssertionError("la seconde sauvegarde de la version 1 doit lever")
    assert store.get_latest("e") is first            # rien d'écrasé en silence
    assert store.get_latest("e") is first            # et l'objet même est rendu
    third = _commit("e", 1, "C")                     # version 2 : strictement supérieure
    store.save(third)
    assert store.get_latest("e") is third


def test_c1_store_accepts_any_first_version() -> None:
    # tests/test_context.py sauvegarde la version 6 dans un store vide (règle 11)
    store = InMemoryContextStore()
    frozen = _commit("e", 5, "A")
    assert frozen.version == 6
    store.save(frozen)
    assert store.get_latest("e") is frozen


# --- niveau moteur : un moteur, deux threads -----------------------------

def _slow_rule(rule_id: str, who: str) -> Rule:
    def action(ctx, fact):
        time.sleep(0.05)      # élargit la fenêtre : les deux lisent la même base
        return {who: True}
    return Rule(rule_id, condition=Field("who") == who, action=action)


def test_c1_engine_two_threads_no_lost_update() -> None:
    engine = DecisionEngine(clock=ManualClock(TS))
    engine.add_rule(_slow_rule("ra", "A"))
    engine.add_rule(_slow_rule("rb", "B"))
    engine.compile()
    barrier = threading.Barrier(2)
    results: list = []

    def run(who: str) -> None:
        barrier.wait()
        try:
            results.append(engine.evaluate(_signal({"who": who})).context_version)
        except Exception as err:  # noqa: BLE001
            results.append(err)

    threads = [threading.Thread(target=run, args=(w,)) for w in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert all(isinstance(r, int) for r in results), results
    final = engine._context_store.get_latest("e1")
    assert final.version == 2 and sorted(results) == [1, 2]
    assert dict(final.values) == {"A": True, "B": True}


# --- deux moteurs sur un même store --------------------------------------

def test_c1_two_engines_shared_store_stale_error() -> None:
    store = InMemoryContextStore()
    started, release = threading.Event(), threading.Event()

    def slow(ctx, fact):
        started.set()
        release.wait(timeout=10)
        return {"B": True}

    engine_b = DecisionEngine(clock=ManualClock(TS), context_store=store)
    engine_b.add_rule(Rule("rb", condition=Field("who") == "B", action=slow))
    engine_b.compile()
    engine_a = DecisionEngine(clock=ManualClock(TS), context_store=store)
    engine_a.add_rule(Rule("ra", condition=Field("who") == "A", action=lambda c, f: {"A": True}))
    engine_a.compile()
    outcome: list = []

    def run_b() -> None:
        try:
            outcome.append(engine_b.evaluate(_signal({"who": "B"})))
        except Exception as err:  # noqa: BLE001
            outcome.append(err)

    thread = threading.Thread(target=run_b)
    thread.start()
    assert started.wait(timeout=10)
    engine_a.evaluate(_signal({"who": "A"}))        # commit la version 1 pendant que B travaille
    release.set()
    thread.join(timeout=10)
    # rule_error_policy est « continue » (défaut) : l'erreur du store remonte quand même
    assert len(outcome) == 1 and isinstance(outcome[0], StaleContextError), outcome
    assert dict(store.get_latest("e1").values) == {"A": True}


# --- réessai après une erreur au hop 1 ------------------------------------

def test_c1_retry_after_hop_error_is_idempotent() -> None:
    # 0.1 (G4) : evaluate() n'était pas transactionnel entre hops, un réessai
    # rejouait le hop 0 par-dessus. 0.2 : rien n'est enregistré quand une
    # erreur remonte, le réessai repart du même état.
    def act0(ctx, fact):
        return [{"n": ctx.get("n", 0) + 1},
                Signal(_nid(), Fact(_nid(), "e1", "derived", {"boom": 1}, TS), "derived", TS)]

    def act1(ctx, fact):
        raise RuntimeError("boom")

    engine = DecisionEngine(clock=ManualClock(TS),
                            config=EngineConfig(rule_error_policy="fail_loud"))
    engine.add_rule(Rule("r0", priority=10, condition=Field("go") == True, action=act0))  # noqa: E712
    engine.add_rule(Rule("r1", priority=5, condition=Field("boom") == 1, action=act1))
    engine.compile()
    for _ in (1, 2):
        try:
            engine.evaluate(_signal({"go": True}))
        except RuleEvaluationError:
            pass
        else:
            raise AssertionError("RuleEvaluationError attendue")
        assert engine._context_store.get_latest("e1") is None
