from __future__ import annotations

import copy
from abc import ABC, abstractmethod
import threading
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Mapping
from uuid import UUID

from ._core import Fact, _freeze
from ._exceptions import StaleContextError


@dataclass(frozen=True, slots=True)
class FrozenContext:
    """Context snapshot after an evaluation. Immutable and serializable.

    Deliberately not hashable: `values` holds arbitrary application data
    (lists, nested dicts...) that cannot be guaranteed hashable.
    `__hash__ = None` makes the failure explicit and immediate.
    """
    entity_id: str
    version: int
    values: Mapping[str, Any]
    causality: tuple[UUID, ...]
    timestamp: Decimal

    __hash__ = None  # explicite — voir docstring

    def __post_init__(self) -> None:
        # Gel profond, y compris pour les objets créés à la main ou par
        # désérialisation (pas seulement via commit()).
        object.__setattr__(self, "values", _freeze(self.values))


class ContextStore(ABC):
    """Persists the latest known FrozenContext of each entity, so that each
    evaluate() starts from the entity's previous state."""

    @abstractmethod
    def get_latest(self, entity_id: str) -> FrozenContext | None: ...

    @abstractmethod
    def save(self, frozen: FrozenContext) -> None: ...


class InMemoryContextStore(ContextStore):
    """Unbounded in-memory store: the latest FrozenContext of each entity.

    No cap, TTL or eviction is applied, so memory grows with the number of
    distinct entity identifiers. This implementation suits tests, demos and
    prototypes; an application that needs a retention policy must define it
    in its storage adapter.
    """

    def __init__(self) -> None:
        self._latest: dict[str, FrozenContext] = {}
        self._lock = threading.Lock()

    def get_latest(self, entity_id: str) -> FrozenContext | None:
        return self._latest.get(entity_id)

    def save(self, frozen: FrozenContext) -> None:
        # Comparaison et écriture atomiques (C1). Le store rend l'objet même
        # (tests/test_context.py : `retrieved is frozen`) : aucune copie ici.
        with self._lock:
            current = self._latest.get(frozen.entity_id)
            if current is not None and frozen.version <= current.version:
                raise StaleContextError(
                    frozen.entity_id, current.version, frozen.version
                )
            self._latest[frozen.entity_id] = frozen


class EvaluationContext:
    """Mutable. Lives only during one call to engine.evaluate()."""
    __slots__ = ("entity_id", "_base_version", "_values")

    def __init__(
        self,
        entity_id: str,
        base_version: int = 0,
        values: dict[str, Any] | None = None,
    ) -> None:
        self.entity_id = entity_id
        self._base_version = base_version
        self._values = values if values is not None else {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._values[key] = value

    def commit(self, causality: tuple[UUID, ...], clock) -> FrozenContext:
        """Freeze the current context into an immutable FrozenContext.

        The version is incremented from ``self._base_version``. The timestamp
        is read from ``clock.now()``, never from ``time.time()``. The values are
        deeply frozen, like ``Fact.payload``.
        """
        return FrozenContext(
            entity_id=self.entity_id,
            version=self._base_version + 1,
            # deepcopy et non .copy() : une valeur imbriquée (liste, dict)
            # mutée en place après coup ne doit pas pouvoir corrompre
            # rétroactivement ce FrozenContext déjà figé. .copy() est
            # superficiel. Trouvé en revue croisée (Kimi, confirmé par
            # ChatGPT/Qwen/Grok) — 2026-08.
            values=_freeze(self._values),
            causality=causality,
            timestamp=clock.now(),
        )


class FactStore(ABC):
    """Append-only fact storage, indexed by entity and time."""

    @abstractmethod
    def append(self, fact: Fact) -> None:
        ...

    @abstractmethod
    def get(self, fact_id: UUID) -> Fact | None:
        ...

    @abstractmethod
    def query(
        self,
        entity_id: str,
        since: Decimal | None = None,
        until: Decimal | None = None,
    ) -> tuple[Fact, ...]:
        ...


class InMemoryFactStore(FactStore):
    """In-memory fact store bounded by a number of facts (ring buffer).

    ``max_facts`` defaults to 100,000; when it is full, the oldest fact is
    evicted. The bound applies to the number of facts, not to their total
    size in bytes. It does not set the retention of contexts, nor of traces
    that an adapter may keep.
    """

    def __init__(self, max_facts: int = 100_000) -> None:
        if max_facts < 1:
            # deque(maxlen=0) fait planter le premier append() avec un
            # IndexError obscur (popleft sur deque vide) plutôt qu'un message
            # clair. Trouvé en revue (DeepSeek/Qwen) — 2026-08.
            raise ValueError("max_facts must be >= 1")
        self._facts: dict[UUID, Fact] = {}
        self._order: deque[UUID] = deque(maxlen=max_facts)

    def append(self, fact: Fact) -> None:
        if fact.fact_id in self._facts:
            # Fait déjà connu (ex : même événement redélivré deux fois en
            # amont, livraison "at-least-once") — mise à jour de la valeur
            # SANS dupliquer l'entrée dans _order. Sinon : la même fact_id
            # occupe deux positions dans _order ; quand la première atteint
            # le front et déclenche une éviction, `del self._facts[oldest]`
            # supprime l'unique entrée du dict, mais la seconde position
            # dans _order pointe encore vers cet id désormais absent —
            # query() lève alors KeyError sur un fact_id pourtant "présent"
            # dans _order. Trouvé en test adversarial (2026-09).
            self._facts[fact.fact_id] = fact
            return
        if len(self._order) == self._order.maxlen:
            oldest = self._order.popleft()
            del self._facts[oldest]
        self._facts[fact.fact_id] = fact
        self._order.append(fact.fact_id)

    def get(self, fact_id: UUID) -> Fact | None:
        return self._facts.get(fact_id)

    def query(
        self,
        entity_id: str,
        since: Decimal | None = None,
        until: Decimal | None = None,
    ) -> tuple[Fact, ...]:
        result = []
        for fid in self._order:
            fact = self._facts[fid]
            if fact.entity_id != entity_id:
                continue
            if since is not None and fact.timestamp < since:
                continue
            if until is not None and fact.timestamp > until:
                continue
            result.append(fact)
        return tuple(result)
