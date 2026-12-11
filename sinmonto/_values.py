"""Univers des valeurs (note de conception 0.2, §2) : validation, gel, dégel,
égalité et ordre définis par le moteur.

Feuilles admises (types exacts, sous-classes refusées) : None, bool, int
(au plus MAX_INT_BITS bits), float, Decimal, str, bytes, UUID, date,
datetime avec fuseau. Conteneurs : Mapping, list, tuple, set, frozenset (et
leurs sous-classes), gelés sous une forme canonique.

Les comparaisons ne délèguent jamais à == ou < de Python entre types mixtes
sans les avoir définies ici : elles ne lèvent jamais d'exception et ne
dépendent pas du contexte decimal du thread.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Context, Decimal
from typing import Any
from uuid import UUID

from ._truth import Truth

MAX_DEPTH = 100
MAX_INT_BITS = 2000

SUPPORTED_TEXT = (
    "None, bool, int, float, Decimal, str, bytes, UUID, datetime.date, "
    "datetime.datetime with a time zone, and Mapping, list, tuple, set or "
    "frozenset of these"
)

_TOO_DEEP = (
    f"structure too deep: at most {MAX_DEPTH} levels of nested containers "
    "(mapping, list, tuple, set, frozenset)"
)


def _immutable(self, *args, **kwargs):
    raise TypeError(
        f"{type(self).__name__} is immutable: copy it with dict(...) / list(...) "
        "before modifying it"
    )


class _FrozenMap(dict):
    """Read-only dict: any mutation through its interface raises TypeError."""

    __slots__ = ("_h",)  # hauteur mémoïsée (voir _height)
    __setitem__ = __delitem__ = __ior__ = _immutable
    clear = pop = popitem = setdefault = update = _immutable

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return (_FrozenMap, (dict(self),))


class _FrozenList(list):
    """Read-only list: any mutation through its interface raises TypeError."""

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

    def __reduce__(self):
        return (_FrozenSet, (frozenset(self),))


EMPTY_MAP = _FrozenMap()

# str(Decimal) suit getcontext().capitals du thread (« 1e+3 » au lieu de
# « 1E+3 » si capitals vaut 0) : le texte d'un Decimal passe toujours par ce
# contexte fixe, jamais modifié, pour que l'encodage canonique, l'empreinte,
# le trace_id et les descriptions ne dépendent pas du thread.
_TEXT_CONTEXT = Context(capitals=1)


def decimal_text(value: Decimal) -> str:
    """Texte d'un Decimal en notation scientifique (forme de str()),
    indépendant du contexte decimal du thread."""
    return _TEXT_CONTEXT.to_sci_string(value)

_LEAF_SORTS: dict[type, str] = {
    type(None): "null",
    bool: "bool",
    int: "number",
    float: "number",
    Decimal: "number",
    str: "text",
    bytes: "bytes",
    UUID: "uuid",
    date: "day",
    datetime: "instant",
}

ORDERED_SORTS = frozenset({"number", "text", "bytes", "day", "instant"})


def sort_of(value: Any) -> str:
    """Sorte d'une valeur gelée de l'univers (voir note §2.2)."""
    t = type(value)
    sort = _LEAF_SORTS.get(t)
    if sort is not None:
        return sort
    if t is _FrozenMap:
        return "mapping"
    if t is _FrozenList or t is tuple:
        return "sequence"
    if t is _FrozenSet or t is frozenset:
        return "set"
    return "other"


def is_nan(value: Any) -> bool:
    t = type(value)
    if t is float:
        return value != value
    if t is Decimal:
        return value.is_nan()
    return False


def contains_nan(value: Any) -> bool:
    """Vrai si une valeur gelée contient un NaN, à n'importe quelle profondeur."""
    pending = [value]
    while pending:
        item = pending.pop()
        t = type(item)
        if t is float or t is Decimal:
            if is_nan(item):
                return True
        elif t is _FrozenMap:
            pending.extend(item.keys())
            pending.extend(item.values())
        elif t is _FrozenList or t is tuple or t is _FrozenSet or t is frozenset:
            pending.extend(item)
    return False


# --- gel ---------------------------------------------------------------------


def _height(v: Any) -> int:
    """Hauteur d'une valeur déjà gelée (0 pour une feuille), mémoïsée sur les
    conteneurs gelés, qui sont immuables."""
    t = type(v)
    if t is _FrozenMap or t is _FrozenList or t is _FrozenSet:
        try:
            return v._h
        except AttributeError:
            pass
        children = v.values() if t is _FrozenMap else v
        h = 1 + max(map(_height, children), default=0)
        if t is _FrozenMap:
            h = max(h, 1 + max(map(_height, v.keys()), default=0))
        v._h = h
        return h
    if t is tuple or t is frozenset:
        return 1 + max(map(_height, v), default=0)
    return 0


def _instant(value: datetime, where: str) -> datetime:
    """Une datetime avec fuseau, ramenée à un décalage fixe sans nom."""
    if value.tzinfo is None:
        raise ValueError(
            f"{where}: a datetime must carry a time zone (tzinfo); a naive "
            "datetime does not designate a precise instant"
        )
    offset = value.utcoffset()
    if offset is None:
        raise ValueError(
            f"{where}: the time zone of this datetime gives no UTC offset"
        )
    return value.replace(tzinfo=timezone(offset), fold=0)


def freeze(value: Any, where: str = "value") -> Any:
    """Valide une valeur de l'univers et la gèle en profondeur.

    TypeError pour un type hors de l'univers ; ValueError pour une valeur
    invalide d'un type admis (structure cyclique ou trop profonde, entier
    trop grand, datetime sans fuseau, NaN dans un ensemble ou une clé).
    """
    return _freeze(value, where, set(), 0, False)


def _freeze(v: Any, where: str, path: set[int], depth: int, hashed: bool) -> Any:
    t = type(v)
    if t is str or t is bool or v is None or t is bytes or t is UUID or t is date:
        return v
    if t is int:
        if v.bit_length() > MAX_INT_BITS:
            raise ValueError(
                f"{where}: integer too large (more than {MAX_INT_BITS} bits)"
            )
        return v
    if t is float or t is Decimal:
        if hashed and is_nan(v):
            raise ValueError(
                f"{where}: NaN cannot be a set element or a mapping key, "
                "because its equality is undefined"
            )
        return v
    if t is datetime:
        return _instant(v, where)
    if t is _FrozenMap or t is _FrozenList or t is _FrozenSet:
        if not hashed:
            if depth + _height(v) > MAX_DEPTH:
                raise ValueError(f"{where}: {_TOO_DEEP}")
            return v
        # Clé de mapping ou élément d'ensemble : un mapping ou une liste gelés
        # sont refusés plus bas ; un ensemble gelé (_FrozenSet, lu dans un
        # payload ou un contexte) y devient un frozenset, la seule forme
        # d'ensemble hachable une fois dégelée : gardé tel quel, le contexte
        # ne pourrait plus être ni dégelé ni décodé.
    if t is dict:  # types exacts les plus courants : sans test d'ABC
        is_map, is_list, is_tuple, is_set, is_fset = True, False, False, False, False
    elif t is list:
        is_map, is_list, is_tuple, is_set, is_fset = False, True, False, False, False
    else:
        is_map = isinstance(v, Mapping)
        is_list = not is_map and isinstance(v, list)
        is_tuple = not is_map and isinstance(v, tuple)
        is_set = not is_map and isinstance(v, set)
        is_fset = not is_map and isinstance(v, frozenset)
    if not (is_map or is_list or is_tuple or is_set or is_fset):
        raise TypeError(
            f"{where}: {t.__module__}.{t.__qualname__} is not supported; "
            f"supported values: {SUPPORTED_TEXT}"
        )
    if hashed and (is_map or is_list or is_set):
        raise TypeError(f"{where}: unhashable {_kind(t)} used as a set element or a key")
    key = id(v)
    if key in path:
        raise ValueError(
            f"{where}: cyclic structure not supported: a value cannot contain itself"
        )
    if depth + 1 > MAX_DEPTH:
        raise ValueError(f"{where}: {_TOO_DEEP}")
    path.add(key)
    try:
        d = depth + 1
        if is_map:
            items = []
            for k, x in v.items():
                fk = _freeze(k, f"{where}[<key>]", path, d, True)
                items.append((fk, _freeze(x, f"{where}[{_label(k)}]", path, d, False)))
            frozen = _FrozenMap(items)
            if len(frozen) != len(items):
                raise ValueError(
                    f"{where}: two keys of this mapping become equal once frozen"
                )
            return frozen
        if is_list:
            return _FrozenList(
                [_freeze(x, f"{where}[{i}]", path, d, False) for i, x in enumerate(v)]
            )
        if is_tuple:
            return tuple(
                _freeze(x, f"{where}[{i}]", path, d, hashed) for i, x in enumerate(v)
            )
        members = [_freeze(x, f"{where}{{...}}", path, d, True) for x in v]
        return _FrozenSet(members) if is_set else frozenset(members)
    finally:
        path.discard(key)


def _kind(t: type) -> str:
    """Nom d'un type de conteneur pour les messages (jamais un nom privé)."""
    if t is _FrozenMap:
        return "mapping"
    if t is _FrozenList:
        return "list"
    return t.__name__


def _label(key: Any) -> str:
    if type(key) is str or type(key) is int:
        return repr(key)
    return "<key>"


def thaw(v: Any) -> Any:
    """Inverse de freeze : copie mutable (dict, list, set), types rétablis.
    Les feuilles sont immuables et partagées."""
    t = type(v)
    if t is _FrozenMap:
        return {k: thaw(x) for k, x in v.items()}
    if t is _FrozenList:
        return [thaw(x) for x in v]
    if t is _FrozenSet:
        return {thaw(x) for x in v}
    if t is tuple:
        return tuple(thaw(x) for x in v)
    if t is frozenset:
        return frozenset(thaw(x) for x in v)
    return v


# --- égalité et ordre ---------------------------------------------------------


def _num_compare(a: Any, b: Any) -> int:
    """-1, 0 ou 1 ; a et b sont des nombres de l'univers, sans NaN.

    int/int et float/float : opérateurs natifs, exacts. Dès qu'un Decimal est
    en jeu, l'autre opérande est converti explicitement en Decimal (exact) :
    la comparaison reste exacte, ne signale jamais FloatOperation et ne
    matérialise jamais l'entier d'un exposant géant.
    """
    if type(a) is Decimal or type(b) is Decimal:
        if type(a) is float:
            a = Decimal.from_float(a)
        elif type(a) is int:
            a = Decimal(a)
        if type(b) is float:
            b = Decimal.from_float(b)
        elif type(b) is int:
            b = Decimal(b)
    return (a > b) - (a < b)


def typed_key(value: Any) -> Any:
    """Clé hachable qui réalise l'égalité du moteur pour une valeur gelée,
    hachable et sans NaN (élément d'ensemble, clé de mapping)."""
    sort = sort_of(value)
    if sort == "sequence":
        return ("sequence", tuple(typed_key(x) for x in value))
    if sort == "set":
        return ("set", frozenset(typed_key(x) for x in value))
    if sort == "number" and type(value) is Decimal:
        # égalité numérique exacte ; hash(Decimal) est compatible avec int
        # et float, et reste calculable pour un exposant géant
        return ("number", value)
    return (sort, value)


# Types exacts dont l'égalité du moteur est l'égalité native entre deux
# valeurs du même type (jamais NaN) : chemin rapide d'eq3.
_NATIVE_EQ = frozenset({type(None), bool, int, str, bytes, UUID, date, datetime})


def eq3(a: Any, b: Any) -> Truth:
    """Égalité du moteur entre deux valeurs gelées (note §2.2)."""
    t = type(a)
    if t is type(b) and t in _NATIVE_EQ:
        return Truth.TRUE if a == b else Truth.FALSE
    if is_nan(a) or is_nan(b):
        return Truth.UNKNOWN
    sa, sb = sort_of(a), sort_of(b)
    if sa != sb:
        return Truth.FALSE
    if sa == "number":
        return Truth.TRUE if _num_compare(a, b) == 0 else Truth.FALSE
    if sa == "sequence":
        if len(a) != len(b):
            return Truth.FALSE
        result = Truth.TRUE
        for x, y in zip(a, b):
            r = eq3(x, y)
            if r is Truth.FALSE:
                return Truth.FALSE
            if r is Truth.UNKNOWN:
                result = Truth.UNKNOWN
        return result
    if sa == "set":
        same = {typed_key(x) for x in a} == {typed_key(y) for y in b}
        return Truth.TRUE if same else Truth.FALSE
    if sa == "mapping":
        ka = {typed_key(k): k for k in a}
        kb = {typed_key(k): k for k in b}
        if ka.keys() != kb.keys():
            return Truth.FALSE
        result = Truth.TRUE
        for tk, k in ka.items():
            r = eq3(a[k], b[kb[tk]])
            if r is Truth.FALSE:
                return Truth.FALSE
            if r is Truth.UNKNOWN:
                result = Truth.UNKNOWN
        return result
    # null, bool, text, bytes, uuid, day, instant : égalité native des types
    # exacts (un instant est égal à un autre s'il désigne le même instant)
    return Truth.TRUE if a == b else Truth.FALSE


def order3(a: Any, b: Any) -> int | None:
    """Comparaison d'ordre du moteur : -1, 0, 1, ou None si l'ordre n'est pas
    défini (sortes différentes, sorte non ordonnable, NaN)."""
    t = type(a)
    if t is type(b) and (t is int or t is str):  # chemin rapide, même résultat
        return (a > b) - (a < b)
    if is_nan(a) or is_nan(b):
        return None
    sa, sb = sort_of(a), sort_of(b)
    if sa != sb or sa not in ORDERED_SORTS:
        return None
    if sa == "number":
        return _num_compare(a, b)
    return (a > b) - (a < b)


def stable_repr(value: Any) -> str:
    """Représentation déterministe d'une valeur gelée de l'univers, pour les
    descriptions de trace : mappings et ensembles en ordre canonique."""
    t = type(value)
    if t is _FrozenMap:
        items = sorted(f"{stable_repr(k)}: {stable_repr(x)}" for k, x in value.items())
        return "{" + ", ".join(items) + "}"
    if t is _FrozenList:
        return "[" + ", ".join(stable_repr(x) for x in value) + "]"
    if t is tuple:
        body = ", ".join(stable_repr(x) for x in value)
        return "(" + body + ("," if len(value) == 1 else "") + ")"
    if t is _FrozenSet or t is frozenset:
        body = ", ".join(sorted(stable_repr(x) for x in value))
        if t is frozenset:
            return "frozenset({" + body + "})"
        return "{" + body + "}" if value else "set()"
    if t is Decimal:
        return f"Decimal('{decimal_text(value)}')"
    return repr(value)
