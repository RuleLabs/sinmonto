"""FrozenContext, ContextStore (save_all atomique), EvaluationContext,
FactStore et leurs implémentations mémoire."""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from ._core import (
    Fact,
    check_causality,
    check_name,
    check_timestamp,
    require_mapping,
)
from ._exceptions import StaleContextError
from ._values import freeze


@dataclass(frozen=True, slots=True)
class FrozenContext:
    """Context snapshot of an entity after an evaluation. Immutable.

    version is an int >= 1, strictly increasing for an entity; timestamp is a
    finite Decimal; causality a tuple of UUIDs; values a mapping of values of
    the universe, deeply frozen.

    Deliberately not hashable: ``__hash__ = None`` makes the failure explicit.
    """

    entity_id: str
    version: int
    values: Mapping[Any, Any]
    causality: tuple[UUID, ...]
    timestamp: Decimal

    __hash__ = None  # explicite : voir la docstring

    def __post_init__(self) -> None:
        check_name(self.entity_id, "FrozenContext.entity_id")
        if type(self.version) is not int or self.version < 1:
            raise ValueError(
                f"FrozenContext.version must be an int >= 1; got {self.version!r}"
            )
        check_timestamp(self.timestamp, "FrozenContext.timestamp")
        object.__setattr__(self, "causality",
                           check_causality(self.causality, "FrozenContext.causality"))
        require_mapping(self.values, "FrozenContext.values")
        object.__setattr__(self, "values", freeze(self.values, "FrozenContext.values"))


class ContextStore(ABC):
    """Persists the latest FrozenContext of each entity.

    save_all() is the only write: it saves the contexts of one evaluation
    atomically. For each context, the version must be strictly greater than
    the version stored for its entity; if one is not, nothing is saved and
    StaleContextError is raised. The version check and the writes must be
    atomic with respect to every other writer of the store.
    """

    @abstractmethod
    def get_latest(self, entity_id: str) -> FrozenContext | None: ...

    @abstractmethod
    def save_all(self, contexts: Sequence[FrozenContext]) -> None: ...

    def save(self, frozen: FrozenContext) -> None:
        """Save one context: same as save_all([frozen])."""
        self.save_all((frozen,))


def check_contexts(contexts: Iterable[FrozenContext]) -> tuple[FrozenContext, ...]:
    """Valide l'argument de save_all : des FrozenContext, au plus un par entité."""
    items = tuple(contexts)
    seen: set[str] = set()
    for ctx in items:
        if not isinstance(ctx, FrozenContext):
            raise TypeError(
                f"save_all() expects FrozenContext objects; got {type(ctx).__name__}"
            )
        if ctx.entity_id in seen:
            raise ValueError(
                f"save_all(): two contexts for entity {ctx.entity_id!r} in one call"
            )
        seen.add(ctx.entity_id)
    return items


class InMemoryContextStore(ContextStore):
    """In-memory store: the latest FrozenContext of each entity.

    Contexts are never evicted: evicting one would restart its entity at
    version 1 and break the strictly increasing versions that protect against
    lost updates. Retention belongs to durable stores.
    """

    def __init__(self) -> None:
        self._latest: dict[str, FrozenContext] = {}
        self._lock = threading.Lock()

    def get_latest(self, entity_id: str) -> FrozenContext | None:
        with self._lock:
            return self._latest.get(entity_id)

    def save_all(self, contexts: Sequence[FrozenContext]) -> None:
        items = check_contexts(contexts)
        with self._lock:
            for ctx in items:
                current = self._latest.get(ctx.entity_id)
                if current is not None and ctx.version <= current.version:
                    raise StaleContextError(ctx.entity_id, current.version, ctx.version)
            for ctx in items:
                self._latest[ctx.entity_id] = ctx


class EvaluationContext:
    """Mutable context of one entity during one evaluation.

    Rule actions read it with get() and write it with set() (or by returning
    a dict of deltas). Values must belong to the value universe; the engine
    freezes them after each rule, and a value it cannot freeze is an error of
    that rule.
    """

    __slots__ = ("entity_id", "_base_version", "_values")

    def __init__(
        self,
        entity_id: str,
        base_version: int = 0,
        values: dict[Any, Any] | None = None,
    ) -> None:
        self.entity_id = entity_id
        self._base_version = base_version
        self._values = values if values is not None else {}

    @property
    def base_version(self) -> int:
        """Version of the saved context this evaluation started from (0 if none)."""
        return self._base_version

    def get(self, key: Any, default: Any = None) -> Any:
        return self._values.get(key, default)

    def set(self, key: Any, value: Any) -> None:
        self._values[key] = value


class FactStore(ABC):
    """Append-only fact storage, indexed by entity and time.

    Appending a known fact_id again replaces the stored fact without a
    duplicate and keeps its position. query() returns facts in insertion
    order, since and until included (each a finite Decimal or an int).
    """

    @abstractmethod
    def append(self, fact: Fact) -> None: ...

    @abstractmethod
    def get(self, fact_id: UUID) -> Fact | None: ...

    @abstractmethod
    def query(
        self,
        entity_id: str,
        since: Decimal | None = None,
        until: Decimal | None = None,
    ) -> tuple[Fact, ...]: ...


def check_bound(value: Any, name: str) -> Decimal | None:
    """Borne de FactStore.query : None, un int ou un Decimal fini."""
    if value is None:
        return None
    if type(value) is int:
        return Decimal(value)
    return check_timestamp(value, name)


class InMemoryFactStore(FactStore):
    """In-memory fact store bounded by a number of facts (ring buffer).

    ``max_facts`` defaults to 100,000; when it is full, the oldest fact is
    evicted. Every operation holds the store's lock, so query() sees a
    consistent state even with concurrent append().
    """

    def __init__(self, max_facts: int = 100_000) -> None:
        if type(max_facts) is not int or max_facts < 1:
            raise ValueError("max_facts must be an int >= 1")
        self._facts: dict[UUID, Fact] = {}
        self._order: deque[UUID] = deque(maxlen=max_facts)
        self._lock = threading.Lock()

    def append(self, fact: Fact) -> None:
        if not isinstance(fact, Fact):
            raise TypeError(f"append() expects a Fact; got {type(fact).__name__}")
        with self._lock:
            if fact.fact_id in self._facts:
                self._facts[fact.fact_id] = fact
                return
            if len(self._order) == self._order.maxlen:
                oldest = self._order.popleft()
                del self._facts[oldest]
            self._facts[fact.fact_id] = fact
            self._order.append(fact.fact_id)

    def get(self, fact_id: UUID) -> Fact | None:
        if type(fact_id) is not UUID:
            return None
        with self._lock:
            return self._facts.get(fact_id)

    def query(
        self,
        entity_id: str,
        since: Decimal | None = None,
        until: Decimal | None = None,
    ) -> tuple[Fact, ...]:
        since = check_bound(since, "since")
        until = check_bound(until, "until")
        with self._lock:
            facts = [self._facts[fid] for fid in self._order]
        return tuple(
            f for f in facts
            if f.entity_id == entity_id
            and (since is None or f.timestamp >= since)
            and (until is None or f.timestamp <= until)
        )

