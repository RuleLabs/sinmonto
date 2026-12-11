"""Tests nominaux pour sinmonto._context : FrozenContext, stores, contexte
d'évaluation.

0.2 : EvaluationContext.commit() n'existe plus ; le moteur construit le
FrozenContext de chaque entité à la fin de la cascade et les enregistre en
un seul ContextStore.save_all(), atomique.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from sinmonto import ContextStore, StaleContextError
from sinmonto._context import (
    EvaluationContext,
    FrozenContext,
    InMemoryContextStore,
    InMemoryFactStore,
)
from sinmonto._core import Fact


def _frozen(entity_id="user_42", version=6, values=None, causality=(), ts="1234.567"):
    return FrozenContext(entity_id, version, values or {}, causality, Decimal(ts))


def test_frozen_context_keeps_its_fields() -> None:
    causality = (uuid4(), uuid4())
    frozen = _frozen(values={"score": Decimal("0.85"), "status": "flagged", "count": 3},
                     causality=causality)
    assert frozen.entity_id == "user_42"
    assert frozen.version == 6
    assert frozen.timestamp == Decimal("1234.567")
    assert frozen.causality == causality
    assert frozen.values["score"] == Decimal("0.85")
    assert frozen.values["status"] == "flagged"
    assert frozen.values["count"] == 3


def test_frozen_context_validates_its_fields() -> None:
    bad = [
        dict(entity_id=""), dict(entity_id=1), dict(version=0), dict(version=True),
        dict(version=1.0), dict(ts="NaN"), dict(causality=("x",)), dict(values={"x": object()}),
    ]
    for kwargs in bad:
        try:
            _frozen(**kwargs)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError(f"FrozenContext accepté à tort : {kwargs}")
    try:
        FrozenContext("e", 1, [("a", 1)], (), Decimal(0))
    except TypeError:
        pass
    else:
        raise AssertionError("values doit être un mapping")


def test_frozen_values_reject_external_mutation() -> None:
    frozen = _frozen(values={"score": Decimal("0.85")})
    try:
        frozen.values["score"] = Decimal("0.99")  # type: ignore[index]
    except TypeError:
        pass
    else:
        raise AssertionError("La mutation de frozen.values devrait lever TypeError")


def test_source_mutation_does_not_affect_frozen() -> None:
    source = {"score": [Decimal("0.85")]}
    frozen = _frozen(values=source)
    source["score"].append(Decimal("0.10"))
    source["other"] = 1
    assert list(frozen.values["score"]) == [Decimal("0.85")]
    assert "other" not in frozen.values


def test_get_with_default() -> None:
    ctx = EvaluationContext(entity_id="e1")
    ctx.set("score", Decimal("0.10"))
    assert ctx.get("score") == Decimal("0.10")
    assert ctx.get("missing") is None
    assert ctx.get("missing", "fallback") == "fallback"
    assert ctx.base_version == 0
    assert EvaluationContext("e1", 4).base_version == 4


def test_inmemory_fact_store_basic() -> None:
    store = InMemoryFactStore(max_facts=3)
    f1 = Fact(
        fact_id=uuid4(), entity_id="e1", fact_type="tx",
        _payload={"amount": 100}, timestamp=Decimal("1.0"),
    )
    f2 = Fact(
        fact_id=uuid4(), entity_id="e1", fact_type="tx",
        _payload={"amount": 200}, timestamp=Decimal("2.0"),
    )
    store.append(f1)
    store.append(f2)
    assert store.get(f1.fact_id) is f1
    assert len(store.query("e1")) == 2
    assert len(store.query("e1", since=Decimal("2.0"))) == 1
    assert len(store.query("e1", since=2)) == 1  # un int est une borne exacte
    assert store.get("not-a-uuid") is None


def test_inmemory_fact_store_rejects_invalid_bounds() -> None:
    store = InMemoryFactStore()
    for bad in (1.5, Decimal("NaN"), Decimal("Infinity"), "1", True):
        for kwargs in ({"since": bad}, {"until": bad}):
            try:
                store.query("e1", **kwargs)
            except (TypeError, ValueError):
                pass
            else:
                raise AssertionError(f"borne acceptée à tort : {kwargs}")
    for bad in (0, -1, 1.5, True):
        try:
            InMemoryFactStore(max_facts=bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"max_facts accepté à tort : {bad!r}")


def test_frozen_context_explicitly_non_hashable() -> None:
    try:
        hash(_frozen())
    except TypeError:
        pass
    else:
        raise AssertionError("FrozenContext ne devrait pas être hashable")


def test_context_store_persists_by_entity() -> None:
    frozen = _frozen(causality=(uuid4(),))
    cstore = InMemoryContextStore()
    assert isinstance(cstore, ContextStore)
    assert cstore.get_latest("user_42") is None
    cstore.save(frozen)
    retrieved = cstore.get_latest("user_42")
    assert retrieved is frozen
    assert cstore.get_latest("autre_entite") is None


def test_save_all_is_all_or_nothing() -> None:
    store = InMemoryContextStore()
    store.save_all([_frozen("a", 1), _frozen("b", 1)])
    try:
        # "a" passe en version 2, mais "b" reste en version 1 : périmé.
        store.save_all([_frozen("a", 2), _frozen("b", 1), _frozen("c", 1)])
    except StaleContextError as exc:
        assert (exc.entity_id, exc.stored_version, exc.received_version) == ("b", 1, 1)
    else:
        raise AssertionError("StaleContextError attendue")
    assert store.get_latest("a").version == 1  # rien n'a été écrit
    assert store.get_latest("c") is None
    store.save_all([_frozen("a", 2), _frozen("b", 3)])
    assert (store.get_latest("a").version, store.get_latest("b").version) == (2, 3)


def test_save_all_validates_its_argument() -> None:
    store = InMemoryContextStore()
    for bad in ([_frozen("a", 1), _frozen("a", 2)], [{"entity_id": "a"}]):
        try:
            store.save_all(bad)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError(f"save_all() accepté à tort : {bad!r}")
    assert store.get_latest("a") is None
    store.save_all([])  # une liste vide n'écrit rien
