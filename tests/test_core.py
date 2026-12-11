"""Tests nominaux pour sinmonto._core — objets fondamentaux."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sinmonto import codec
from sinmonto._core import Effect, Fact, ManualClock, Signal


def _raises(exc_type, fn) -> None:
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"{exc_type.__name__} attendue")


def test_fact_payload_is_read_only() -> None:
    f = Fact(
        fact_id=uuid.uuid4(),
        entity_id="user:1",
        fact_type="transaction",
        _payload={"amount": 1500},
        timestamp=Decimal("0"),
    )
    assert f.payload["amount"] == 1500
    try:
        f.payload["amount"] = 9999  # type: ignore[index]
    except TypeError:
        pass
    else:
        raise AssertionError("payload should be read-only")


def test_manual_clock() -> None:
    clock = ManualClock(Decimal("100"))
    assert clock.now() == Decimal("100")
    clock.set(Decimal("200"))
    assert clock.now() == Decimal("200")


def test_manual_clock_accepts_only_finite_decimals() -> None:
    for bad in (1, 1.5, "1", None, True, Decimal("NaN"), Decimal("-Infinity")):
        _raises((TypeError, ValueError), lambda: ManualClock(bad))
        _raises((TypeError, ValueError), lambda: ManualClock().set(bad))
    assert ManualClock().now() == Decimal(0)


def test_codec_handles_decimal_and_uuid() -> None:
    uid = uuid.uuid4()
    text = codec.encode({"amount": Decimal("10.5"), "id": uid})
    assert codec.decode(text) == {"amount": Decimal("10.5"), "id": uid}
    assert '"v":"10.5"' in text and str(uid) in text


def test_fact_fields_are_validated() -> None:
    good = dict(fact_id=uuid.uuid4(), entity_id="e", fact_type="t",
                _payload={}, timestamp=Decimal("0"))
    bad_values = [
        ("fact_id", "not-a-uuid"), ("entity_id", ""), ("entity_id", 1),
        ("fact_type", ""), ("fact_type", None), ("timestamp", 1.5),
        ("timestamp", 0), ("timestamp", Decimal("NaN")), ("timestamp", Decimal("Infinity")),
        ("causality", ("x",)), ("causality", "abc"), ("_payload", [1]),
    ]
    for name, value in bad_values:
        _raises((TypeError, ValueError), lambda: Fact(**{**good, name: value}))
    fact = Fact(**{**good, "causality": [uuid.UUID(int=1)]})
    assert fact.causality == (uuid.UUID(int=1),)  # une liste devient un tuple


def test_signal_and_effect_fields_are_validated() -> None:
    fact = Fact(uuid.uuid4(), "e", "t", {}, Decimal(0))
    _raises(TypeError, lambda: Signal("id", fact, "t", Decimal(0)))
    _raises(TypeError, lambda: Signal(uuid.uuid4(), {"x": 1}, "t", Decimal(0)))
    _raises(ValueError, lambda: Signal(uuid.uuid4(), fact, "", Decimal(0)))
    _raises(TypeError, lambda: Signal(uuid.uuid4(), fact, "t", 0.5))
    _raises(ValueError, lambda: Signal(uuid.uuid4(), fact, "t", Decimal(0), entity_id="other"))
    _raises(ValueError, lambda: Effect("", {}, "r"))
    _raises(ValueError, lambda: Effect("E", {}, ""))
    _raises(TypeError, lambda: Effect("E", {"x": object()}, "r"))


def test_signal_entity_id_derived_from_fact() -> None:
    f = Fact(
        fact_id=uuid.uuid4(), entity_id="user:42", fact_type="t",
        _payload={}, timestamp=Decimal("0"),
    )
    s = Signal(signal_id=uuid.uuid4(), fact=f, signal_type="t", timestamp=Decimal("0"))
    assert s.entity_id == "user:42"


def test_signal_requires_explicit_entity_id_without_fact() -> None:
    try:
        Signal(signal_id=uuid.uuid4(), fact=None, signal_type="timer", timestamp=Decimal("0"))
    except ValueError:
        pass
    else:
        raise AssertionError("un signal timer sans entity_id explicite devrait lever")

    s = Signal(
        signal_id=uuid.uuid4(), fact=None, signal_type="timer",
        timestamp=Decimal("0"), entity_id="user:99",
    )
    assert s.entity_id == "user:99"
