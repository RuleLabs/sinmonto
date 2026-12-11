"""Objets fondamentaux : temps injecté, Fait, Signal, Effet, Décision.

Ne dépend que de la stdlib et des modules feuilles du cœur. Les valeurs
portées (payloads) appartiennent à l'univers fermé de _values (note de
conception 0.2, §2.1) et sont gelées en profondeur à la construction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from collections.abc import Mapping
from typing import Any, Protocol
from uuid import UUID

from ._truth import Truth
from ._values import EMPTY_MAP, freeze


class Clock(Protocol):
    """Injected time. The engine never calls time.time() directly.

    now() must return a finite Decimal that never goes back in time for an
    entity; the engine checks it (ClockError).
    """

    def now(self) -> Decimal: ...


def check_timestamp(value: Any, where: str) -> Decimal:
    """Un instant du moteur : un Decimal fini (type exact)."""
    if type(value) is not Decimal:
        raise TypeError(f"{where} must be a Decimal; got {type(value).__name__}")
    if not value.is_finite():
        raise ValueError(f"{where} must be a finite Decimal; got {value}")
    return value


def check_name(value: Any, where: str) -> str:
    """Un nom (identifiant d'entité, type de fait, de signal, d'effet, de
    règle) : une chaîne non vide."""
    if type(value) is not str:
        raise TypeError(f"{where} must be a str; got {type(value).__name__}")
    if not value:
        raise ValueError(f"{where} must not be empty")
    return value


def check_uuid(value: Any, where: str) -> UUID:
    if type(value) is not UUID:
        raise TypeError(f"{where} must be a uuid.UUID; got {type(value).__name__}")
    return value


def check_causality(value: Any, where: str) -> tuple[UUID, ...]:
    if isinstance(value, (str, bytes)) or not hasattr(value, "__iter__"):
        raise TypeError(f"{where} must be a sequence of uuid.UUID")
    items = tuple(value)
    for i, item in enumerate(items):
        check_uuid(item, f"{where}[{i}]")
    return items


def require_mapping(value: Any, where: str) -> None:
    if isinstance(value, Mapping):
        return
    raise TypeError(f"{where} must be a mapping (dict); got {type(value).__name__}")


class ManualClock:
    """Manually driven clock, for tests and for recomputing past decisions."""

    __slots__ = ("_current",)

    def __init__(self, start: Decimal = Decimal(0)) -> None:
        self._current = check_timestamp(start, "ManualClock start")

    def now(self) -> Decimal:
        return self._current

    def set(self, value: Decimal) -> None:
        """Set the time returned by now(); value must be a finite Decimal."""
        self._current = check_timestamp(value, "ManualClock.set() value")


@dataclass(frozen=True, slots=True)
class Fact:
    """Contextual information about an entity, immutable. A fact never
    triggers an evaluation by itself; see Signal.

    fact_id is a UUID, entity_id and fact_type are non-empty strings,
    timestamp is a finite Decimal and causality a tuple of UUIDs. The payload
    is a mapping of values of the sinmonto value universe; it is copied and
    deeply frozen, and exposed through ``payload``.
    """

    fact_id: UUID
    entity_id: str
    fact_type: str
    _payload: Mapping[str, Any]
    timestamp: Decimal
    causality: tuple[UUID, ...] = ()

    def __post_init__(self) -> None:
        check_uuid(self.fact_id, "Fact.fact_id")
        check_name(self.entity_id, "Fact.entity_id")
        check_name(self.fact_type, "Fact.fact_type")
        check_timestamp(self.timestamp, "Fact.timestamp")
        object.__setattr__(self, "causality",
                           check_causality(self.causality, "Fact.causality"))
        require_mapping(self._payload, "Fact.payload")
        object.__setattr__(self, "_payload", freeze(self._payload, "Fact.payload"))

    @property
    def payload(self) -> Mapping[str, Any]:
        """The deeply frozen payload: any mutation raises TypeError."""
        return self._payload


@dataclass(frozen=True, slots=True)
class Signal:
    """Trigger of an evaluation cycle. `fact` is None for a timer signal.

    `entity_id` is derived from `fact.entity_id` when it is not given and a
    `fact` is present. It is required when `fact` is None (timer signal):
    otherwise there is no way to know which entity the signal is about.
    """

    signal_id: UUID
    fact: Fact | None
    signal_type: str
    timestamp: Decimal
    entity_id: str | None = None

    def __post_init__(self) -> None:
        check_uuid(self.signal_id, "Signal.signal_id")
        if self.fact is not None and not isinstance(self.fact, Fact):
            raise TypeError(
                f"Signal.fact must be a Fact or None; got {type(self.fact).__name__}"
            )
        check_name(self.signal_type, "Signal.signal_type")
        check_timestamp(self.timestamp, "Signal.timestamp")
        if self.entity_id is None:
            if self.fact is not None:
                object.__setattr__(self, "entity_id", self.fact.entity_id)
            else:
                raise ValueError(
                    "Signal.entity_id is required when fact is None "
                    "(timer signal): it cannot be derived."
                )
        else:
            check_name(self.entity_id, "Signal.entity_id")
            if self.fact is not None and self.entity_id != self.fact.entity_id:
                raise ValueError(
                    f"Signal.entity_id ({self.entity_id!r}) does not match "
                    f"fact.entity_id ({self.fact.entity_id!r}). Use the same "
                    "entity_id on both sides, or omit it so that it is derived "
                    "from the fact."
                )


@dataclass(frozen=True, slots=True)
class Effect:
    """Description of a side effect. The engine never executes it.

    effect_type and rule_id are non-empty strings; the payload is a mapping
    of values of the universe, copied and deeply frozen.
    """

    effect_type: str
    payload: Mapping[str, Any]
    rule_id: str

    def __post_init__(self) -> None:
        check_name(self.effect_type, "Effect.effect_type")
        check_name(self.rule_id, "Effect.rule_id")
        require_mapping(self.payload, "Effect.payload")
        object.__setattr__(self, "payload", freeze(self.payload, "Effect.payload"))


class Evaluable(Protocol):
    """Common protocol implemented by Rule (and future evaluable types).

    The engine reads rule_id, priority and condition, and the optional
    attributes on, on_signal, emits, writes and derives (None when absent).
    evaluate() returns an EvaluationResult whose truth is a Truth.
    """

    rule_id: str
    priority: int

    def evaluate(self, ctx: Any, fact: Fact | None) -> "EvaluationResult": ...


@dataclass(slots=True)
class EvaluationResult:
    """Result of one rule evaluation: the truth of its condition, its
    condition trace, and the effects, derived signals and context delta it
    produced (empty unless truth is Truth.TRUE)."""

    truth: Truth
    effects: tuple[Effect, ...]
    derived_signals: tuple[Signal, ...]
    context_delta: Mapping[str, Any]
    condition_trace: Any  # ConditionTrace | None


@dataclass(frozen=True, slots=True)
class Decision:
    """Outcome of one evaluate() call, for the whole cascade.

    effects: the effects of every rule that matched, in evaluation order.
    context_version: the version written for the root entity by this
    evaluation; context_versions: the version written for each entity of the
    cascade. has_errors: a rule failed or a derived signal was dropped.
    has_unknowns: at least one candidate rule had an UNKNOWN condition;
    unknown_rules holds their traces.
    """

    signal_id: UUID
    entity_id: str
    effects: tuple[Effect, ...]
    trace: Any  # DecisionTrace
    context_version: int
    context_versions: Mapping[str, int] = field(default_factory=lambda: EMPTY_MAP)
    has_errors: bool = False
    has_unknowns: bool = False
    unknown_rules: tuple[Any, ...] = ()  # tuple[RuleTrace, ...]
