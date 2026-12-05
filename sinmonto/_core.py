"""Objets fondamentaux : temps injecté, Fait, Signal, Effet, Décision.

Ne dépend que de la stdlib. Les annotations vers EvaluationContext et
DecisionTrace (définis dans _context.py et _trace.py) restent volontairement
non importées : `from __future__ import annotations` les rend paresseuses,
ce qui évite un cycle d'import (_context.py a besoin de Fact, défini ici).
Voir docs/core-spec.md — c'est exactement le "Piège 1" que Kimi a
signalé lors de la revue Q6.

Les tests pour ce module sont dans tests/test_core.py et
tests/test_regressions.py (déplacés hors du package en Phase 3 de la
restructuration, 2026-08) : `python3 tests/run_all.py test_core` depuis la
racine du dépôt.
"""

from __future__ import annotations

import base64
import copy
import json
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from collections.abc import Mapping as _MappingABC
from typing import Any, Mapping, Protocol
from uuid import UUID


class Clock(Protocol):
    """Injected time. The engine never calls time.time() directly."""

    def now(self) -> Decimal: ...


class ManualClock:
    """Manually driven clock, for tests and for recomputing past decisions."""

    __slots__ = ("_current",)

    def __init__(self, start: Decimal = Decimal(0)) -> None:
        self._current = start

    def now(self) -> Decimal:
        return self._current

    def set(self, value: Decimal) -> None:
        self._current = value



_ATOMIC = (str, int, float, bool, bytes, type(None), Decimal, UUID)


def _immutable(self, *args, **kwargs):
    raise TypeError(
        f"{type(self).__name__} is immutable: copy it with dict(...) / list(...) "
        "before modifying it"
    )


class _FrozenMap(dict):
    """Read-only dict: any mutation raises TypeError."""

    __slots__ = ("_h",)  # hauteur mémoïsée, voir _height (finding C6)
    __setitem__ = __delitem__ = __ior__ = _immutable
    clear = pop = popitem = setdefault = update = _immutable

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return (_FrozenMap, (dict(self),))


class _FrozenList(list):
    """Read-only list: any mutation raises TypeError."""

    __slots__ = ("_h",)
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _immutable
    append = extend = insert = remove = pop = clear = sort = reverse = _immutable

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return (_FrozenList, (list(self),))


class _FrozenSet(frozenset):
    """frozenset made from a set; it becomes a set again when thawed."""

    __slots__ = ("_h",)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


# Profondeur maximale d'une valeur gelée (finding C6, audit A2, 2026-12-05) :
# nombre de conteneurs imbriqués (dict, list, tuple, set, frozenset), le
# conteneur de plus haut niveau compris. Avant : RecursionError à un seuil
# qui dépendait de la pile de l'appelant (sous 800 niveaux, et moins quand
# l'appelant avait déjà une pile profonde). Une borne
# fixe rend le refus déterministe, et tout ce qui relit une valeur gelée
# (dégel, trace, JSON) reste loin de la limite de récursion de Python.
_MAX_DEPTH = 100

_TOO_DEEP = (
    f"structure too deep: at most {_MAX_DEPTH} levels of nested containers "
    "(dict, list, tuple, set, frozenset) in a payload or a context"
)


def _height(v) -> int:
    """Hauteur d'une valeur déjà gelée (0 pour une feuille). Bornée par
    _MAX_DEPTH par construction ; mémoïsée sur les conteneurs gelés, qui
    sont immuables."""
    t = type(v)
    if t is _FrozenMap or t is _FrozenList or t is _FrozenSet:
        try:
            return v._h
        except AttributeError:
            pass
        h = 1 + max(map(_height, v.values() if t is _FrozenMap else v), default=0)
        v._h = h
        return h
    if t is tuple or t is frozenset:
        return 1 + max(map(_height, v), default=0)
    return 0


def _freeze(v, _path=None):
    """Gel profond : conteneurs gelés récursivement, feuilles copiées.
    Une structure qui se contient elle-même lève ValueError (acceptée avant 0.1.0),
    de même qu'une structure de plus de _MAX_DEPTH niveaux (finding C6)."""
    if isinstance(v, _ATOMIC):
        return v
    t = type(v)
    if t is _FrozenMap or t is _FrozenList or t is _FrozenSet:
        # Déjà gelé, donc déjà borné ; imbriqué dans un nouveau conteneur, sa
        # hauteur s'ajoute à la profondeur courante.
        if _path and len(_path) + _height(v) > _MAX_DEPTH:
            raise ValueError(_TOO_DEEP)
        return v
    is_map = isinstance(v, _MappingABC)
    is_list = isinstance(v, list)
    is_set = isinstance(v, set)
    if not (is_map or is_list or is_set or t is tuple or t is frozenset):
        try:
            return copy.deepcopy(v)
        except RecursionError:
            raise ValueError(
                "opaque value too deep to be copied: "
                f"{type(v).__name__}"
            ) from None
    if _path is None:
        _path = set()
    k = id(v)
    if k in _path:
        raise ValueError(
            "cyclic structure not supported: a payload or a context "
            "cannot contain itself"
        )
    # _path contient exactement les conteneurs au-dessus de v.
    if len(_path) >= _MAX_DEPTH:
        raise ValueError(_TOO_DEEP)
    _path.add(k)
    try:
        if is_map:
            return _FrozenMap((key, _freeze(x, _path)) for key, x in v.items())
        if is_list:
            return _FrozenList([_freeze(x, _path) for x in v])
        if t is tuple:
            return tuple(_freeze(x, _path) for x in v)
        if is_set:
            return _FrozenSet(_freeze(x, _path) for x in v)
        return frozenset(_freeze(x, _path) for x in v)
    finally:
        _path.discard(k)


def _require_mapping(value: Any, owner: str) -> None:
    """Un payload est un mapping (finding A8, audit A2, 2026-12-05) : une
    liste ou un scalaire était accepté, puis aucune règle ne pouvait le lire
    — non-correspondance silencieuse au lieu d'une erreur."""
    if type(value) is dict or isinstance(value, _MappingABC):
        return
    raise TypeError(
        f"{owner} must be a mapping (dict); got {type(value).__name__}"
    )


def _thaw(v):
    """Inverse de _freeze : copie mutable, types d'origine rétablis."""
    if isinstance(v, _ATOMIC):
        return v
    if isinstance(v, _MappingABC):
        return {k: _thaw(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_thaw(x) for x in v]
    if isinstance(v, set) or type(v) is _FrozenSet:
        return {_thaw(x) for x in v}
    if type(v) is tuple:
        return tuple(_thaw(x) for x in v)
    if type(v) is frozenset:
        return frozenset(_thaw(x) for x in v)
    return copy.deepcopy(v)


@dataclass(frozen=True, slots=True)
class Fact:
    """Contextual information, immutable. A fact never triggers an evaluation
    by itself; see Signal."""

    fact_id: UUID
    entity_id: str
    fact_type: str
    _payload: dict[str, Any]
    timestamp: Decimal
    causality: tuple[UUID, ...] = ()

    def __post_init__(self) -> None:
        # Copie défensive : sans ça, un appelant qui garde une référence au
        # dict passé en _payload peut le muter après coup et le Fact change
        # silencieusement malgré frozen=True. La propriété .payload protège
        # déjà la lecture (MappingProxyType) mais pas la construction.
        # Trouvé en revue croisée (Kimi, Qwen) — 2026-08.
        #
        # deepcopy et non dict() superficiel : un dict() ne protège que le
        # premier niveau — une liste ou un dict imbriqué dans le payload
        # restait partagé, mutable de l'extérieur après construction. Un
        # Fact qui prétend être figé mais laisse fuir ses valeurs imbriquées
        # n'est pas vraiment figé. Trouvé en re-revue (ChatGPT, Grok) —
        # 2026-08, sur le tour suivant.
        _require_mapping(self._payload, "Fact.payload")
        object.__setattr__(self, "_payload", _freeze(self._payload))

    @property
    def payload(self) -> Mapping[str, Any]:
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
        if self.entity_id is None:
            if self.fact is not None:
                object.__setattr__(self, "entity_id", self.fact.entity_id)
            else:
                raise ValueError(
                    "Signal.entity_id is required when fact is None "
                    "(timer signal): it cannot be derived."
                )
        elif self.fact is not None and self.entity_id != self.fact.entity_id:
            # entity_id explicite en désaccord avec fact.entity_id : sans ce
            # check, le moteur suit signal.entity_id pour l'évaluation pendant
            # que le Fact reste stocké sous une autre entité — une séparation
            # silencieuse entre les deux qui corrompt le contexte. Trouvé par
            # ChatGPT en revue — 2026-08.
            raise ValueError(
                f"Signal.entity_id ({self.entity_id!r}) does not match "
                f"fact.entity_id ({self.fact.entity_id!r}). Use the same "
                "entity_id on both sides, or omit it so that it is derived "
                "from the fact."
            )


@dataclass(frozen=True, slots=True)
class Effect:
    """Description of a side effect. The engine never executes it."""

    effect_type: str
    payload: Mapping[str, Any]
    rule_id: str

    def __post_init__(self) -> None:
        # Effect.payload n'avait aucune protection — ni copie, ni
        # MappingProxyType, contrairement à Fact.payload. Un Effect stocké
        # dans une trace/un log d'audit devrait être aussi figé qu'un Fact.
        # deepcopy pour la même raison que Fact._payload ci-dessus (valeurs
        # imbriquées), MappingProxyType pour bloquer aussi une réaffectation
        # de clé au premier niveau après coup. Trouvé en revue croisée
        # (Grok) — 2026-08.
        _require_mapping(self.payload, "Effect.payload")
        object.__setattr__(self, "payload", _freeze(self.payload))


class Evaluable(Protocol):
    """Common protocol implemented by Rule (and future evaluable types)."""

    rule_id: str
    priority: int

    def evaluate(self, ctx: EvaluationContext, fact: Fact | None) -> EvaluationResult: ...


@dataclass(slots=True)
class EvaluationResult:
    """Result of one rule evaluation: whether it matched, its condition trace,
    and the effects, derived signals and context delta it produced."""

    matched: bool
    effects: tuple[Effect, ...]
    derived_signals: tuple[Signal, ...]
    context_delta: Mapping[str, Any]
    condition_trace: ConditionTrace | None
    # CORRECTION D'INTÉGRATION : ce champ s'appelait condition_results
    # (Mapping[str, bool]) — un reliquat d'avant l'introduction de l'arbre
    # ConditionTrace. Gemini (_dsl.py) et DeepSeek pro (_engine.py) ont chacun
    # dû contourner ce trou différemment (l'un l'a laissé vide, l'autre a
    # reconstruit une trace plate synthétique côté moteur). condition_trace
    # transporte maintenant le vrai arbre produit par
    # FieldCondition/CompositeCondition.evaluate() — voir docs/core-spec.md
    # §1 et §5. ConditionTrace est défini dans _trace.py ; référencé ici en
    # lazy (from __future__ import annotations) pour ne pas créer de cycle,
    # même logique que EvaluationContext et DecisionTrace juste au-dessus.


@dataclass(frozen=True, slots=True)
class Decision:
    signal_id: UUID
    entity_id: str
    effects: tuple[Effect, ...]
    trace: DecisionTrace
    context_version: int
    has_errors: bool = False


class _EngineJSONEncoder(json.JSONEncoder):
    """Encodeur JSON pour Decimal, UUID, bytes. Jamais pickle."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return {"__type": "Decimal", "value": str(obj)}
        if isinstance(obj, UUID):
            return {"__type": "UUID", "value": str(obj)}
        if isinstance(obj, bytes):
            # base64, jamais un décodage UTF-8 direct : `bytes` n'est pas
            # forcément du texte encodé (données binaires arbitraires,
            # blob chiffré...) et `.decode("utf-8")` levait UnicodeDecodeError
            # sur tout ce qui n'est pas de l'UTF-8 valide. base64 encode
            # n'importe quelle séquence d'octets sans exception, au prix
            # d'un format non lisible tel quel (documenté). Trouvé en test
            # adversarial (2026-09).
            return {"__type": "bytes", "value": base64.b64encode(obj).decode("ascii")}
        return super().default(obj)


