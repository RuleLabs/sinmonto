"""FactSchema : schémas de faits facultatifs, vérifiés à l'entrée d'evaluate()
et utilisés à la compilation pour typer les conditions et calculer les valeurs
de vérité possibles de chaque règle (note de conception 0.2, §3.9).

L'analyse est sûre : si une condition peut prendre une valeur sur un fait
valide, l'analyse l'annonce. Elle peut annoncer à tort une valeur impossible
(corrélations entre valeurs), jamais en oublier une.
"""

from __future__ import annotations

import difflib
import itertools
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from collections.abc import Iterable, Mapping
from typing import Any

from ._exceptions import EngineConfigurationError, FactSchemaError, InvalidConditionError
from ._truth import Truth
from ._values import _FrozenMap, is_nan, sort_of

SORTS = (
    "any", "bool", "bytes", "day", "instant", "integer", "mapping", "null",
    "number", "sequence", "set", "text", "uuid",
)
_SORT_SET = frozenset(SORTS)
_MAX_COMBINATIONS = 65_536

_T, _F, _U = Truth.TRUE, Truth.FALSE, Truth.UNKNOWN
_ALL = frozenset({_T, _F, _U})


def _sorts(spec: Any, where: str) -> tuple[str, ...]:
    if type(spec) is str:
        spec = (spec,)
    elif not isinstance(spec, (list, tuple, set, frozenset)):
        raise EngineConfigurationError(
            f"{where}: a sort is a str or a list, tuple or set of str"
        )
    items = set(spec)
    if not items:
        raise EngineConfigurationError(f"{where}: at least one sort is required")
    unknown = sorted(str(s) for s in items if s not in _SORT_SET)
    if unknown:
        raise EngineConfigurationError(
            f"{where}: unknown sort(s) {', '.join(unknown)}; expected: {', '.join(SORTS)}"
        )
    if "any" in items:
        return ("any",)
    return tuple(sorted(items))


def _fields(spec: Any, where: str) -> dict[str, tuple[str, ...]]:
    if spec is None:
        return {}
    if not isinstance(spec, Mapping):
        raise EngineConfigurationError(f"{where} must be a mapping of field name to sort(s)")
    result = {}
    for name, sorts in spec.items():
        if type(name) is not str or not name:
            raise EngineConfigurationError(f"{where}: field names must be non-empty str")
        result[name] = _sorts(sorts, f"{where}[{name!r}]")
    return result


@dataclass(frozen=True, eq=True)
class FactSchema:
    """Schema of the payload of one fact type.

    required and optional map field names to a sort or a tuple of sorts:
    "null", "bool", "number" (int, float or Decimal, never NaN), "integer"
    (a number with an integral finite value), "text", "bytes", "uuid", "day"
    (datetime.date), "instant" (datetime.datetime with a time zone),
    "sequence", "set", "mapping" or "any". extra="forbid" (default) refuses a
    field that is not declared; extra="allow" accepts it with the sort "any".

    Passed to DecisionEngine(schemas=[...]): a fact of this type is checked at
    the start of evaluate() (FactSchemaError), and compile() checks the
    conditions of the rules whose scope (on=) only contains fact types with a
    schema.
    """

    fact_type: str
    required: Mapping[str, tuple[str, ...]] | None = None
    optional: Mapping[str, tuple[str, ...]] | None = None
    extra: str = "forbid"

    def __post_init__(self) -> None:
        if type(self.fact_type) is not str or not self.fact_type:
            raise EngineConfigurationError("FactSchema.fact_type must be a non-empty str")
        where = f"FactSchema {self.fact_type!r}"
        required = _fields(self.required, f"{where} required")
        optional = _fields(self.optional, f"{where} optional")
        both = sorted(set(required) & set(optional))
        if both:
            raise EngineConfigurationError(
                f"{where}: field(s) both required and optional: {', '.join(both)}"
            )
        if self.extra not in ("forbid", "allow"):
            raise EngineConfigurationError(f"{where}: extra must be 'forbid' or 'allow'")
        object.__setattr__(self, "required", _FrozenMap(sorted(required.items())))
        object.__setattr__(self, "optional", _FrozenMap(sorted(optional.items())))

    def field_spec(self, name: str) -> tuple[tuple[str, ...], bool] | None:
        """(sorts, required) of a declared field; None if it is not declared."""
        if name in self.required:
            return self.required[name], True
        if name in self.optional:
            return self.optional[name], False
        return None

    def declared(self) -> list[str]:
        """Sorted names of the declared fields."""
        return sorted([*self.required, *self.optional])

    def validate(self, payload: Mapping[Any, Any]) -> None:
        """Check a frozen payload; raise FactSchemaError on the first problem."""
        for name, sorts in self.required.items():
            if name not in payload:
                raise FactSchemaError(self.fact_type, name, "required field is missing")
            _check_value(self.fact_type, name, payload[name], sorts)
        for name, sorts in self.optional.items():
            if name in payload:
                _check_value(self.fact_type, name, payload[name], sorts)
        if self.extra == "forbid":
            for key in payload:
                if key not in self.required and key not in self.optional:
                    label = key if type(key) is str else repr(key)
                    raise FactSchemaError(
                        self.fact_type, label, "field is not declared in the schema"
                    )

    def describe(self) -> list[Any]:
        """Canonical description of the schema, used in the engine fingerprint."""
        return [
            self.fact_type,
            [[n, list(s)] for n, s in self.required.items()],
            [[n, list(s)] for n, s in self.optional.items()],
            self.extra,
        ]


def _integral(value: Any) -> bool:
    t = type(value)
    if t is int:
        return True
    if t is float:
        return value == value and value not in (float("inf"), float("-inf")) and value.is_integer()
    if t is Decimal:
        return value.is_finite() and value == value.to_integral_value()
    return False


def value_has_sort(value: Any, sort: str) -> bool:
    if sort == "any":
        return True
    if sort == "integer":
        return sort_of(value) == "number" and _integral(value)
    if sort == "number":
        return sort_of(value) == "number" and not is_nan(value)
    if sort == "day":
        return type(value) is date
    if sort == "instant":
        return type(value) is datetime
    return sort_of(value) == sort


def _check_value(fact_type: str, name: str, value: Any, sorts: tuple[str, ...]) -> None:
    if any(value_has_sort(value, s) for s in sorts):
        return
    got = "NaN" if is_nan(value) else sort_of(value)
    raise FactSchemaError(fact_type, name, f"expected {' or '.join(sorts)}; got {got}")


# --- analyse abstraite --------------------------------------------------------


def _eq_truths(state: str, reference: Any) -> frozenset[Truth]:
    rs = sort_of(reference)
    if state in ("number", "integer"):
        if rs != "number":
            return frozenset({_F})
        if state == "integer" and not _integral(reference):
            return frozenset({_F})
        return frozenset({_T, _F})
    if state != rs:
        return frozenset({_F})
    if state == "null":
        return frozenset({_T})
    if state in ("sequence", "mapping"):
        return _ALL  # un NaN imbriqué peut rendre l'égalité inconnue
    return frozenset({_T, _F})


def _order_truths(state: str, reference: Any) -> frozenset[Truth]:
    rs = sort_of(reference)
    if state in ("number", "integer") and rs == "number":
        return frozenset({_T, _F})
    if state == rs:
        return frozenset({_T, _F})
    return frozenset({_U})


def leaf_truths(leaf: Any, state: str) -> frozenset[Truth]:
    """Valeurs possibles d'une feuille quand son champ est dans l'état donné :
    "absent", ou une sorte (dont "any")."""
    op = leaf.operator
    if state == "absent":
        return frozenset({_F}) if op == "exists" else frozenset({_U})
    if op == "exists":
        return frozenset({_T})
    if state == "any":
        return _ALL
    if op == "eq":
        return _eq_truths(state, leaf.reference)
    if op == "ne":
        return frozenset(~t for t in _eq_truths(state, leaf.reference))
    if op == "in":
        acc = frozenset({_F})
        for item in leaf.reference:
            options = _eq_truths(state, item)
            acc = frozenset(a | b for a in acc for b in options)
        return acc
    return _order_truths(state, leaf.reference)


def _abstract(condition: Any, states: Mapping[str, frozenset[str]]) -> frozenset[Truth]:
    kind = getattr(condition, "kind", None)
    if kind is None:  # FieldCondition
        result: set[Truth] = set()
        for state in states[condition.field_name]:
            result |= leaf_truths(condition, state)
        return frozenset(result)
    if kind == "not":
        return frozenset(~t for t in _abstract(condition.children[0], states))
    is_and = kind == "and"
    acc = frozenset({_T if is_and else _F})
    for child in condition.children:
        options = _abstract(child, states)
        if is_and:
            acc = frozenset(a & b for a in acc for b in options)
        else:
            acc = frozenset(a | b for a in acc for b in options)
    return acc


def condition_truths(condition: Any, leaves: list[Any],
                     states: Mapping[str, frozenset[str]]) -> frozenset[Truth]:
    """Valeurs possibles d'une condition. Les champs référencés par plusieurs
    feuilles sont énumérés état par état (présence et sorte corrélées) ; les
    autres sont traités indépendamment, sans perte. Au-delà de
    _MAX_COMBINATIONS, tous sont traités indépendamment (résultat sûr)."""
    if condition is None:
        return frozenset({_T})
    counts: dict[str, int] = {}
    for leaf in leaves:
        counts[leaf.field_name] = counts.get(leaf.field_name, 0) + 1
    shared = sorted(n for n, c in counts.items() if c > 1 and len(states[n]) > 1)
    combinations = 1
    for n in shared:
        combinations *= len(states[n])
    if combinations > _MAX_COMBINATIONS:
        shared = []
    if not shared:
        return _abstract(condition, states)
    result: set[Truth] = set()
    for choice in itertools.product(*(sorted(states[n]) for n in shared)):
        fixed = dict(states)
        fixed.update((n, frozenset({s})) for n, s in zip(shared, choice))
        result |= _abstract(condition, fixed)
        if result == _ALL:
            break
    return frozenset(result)


def field_states(name: str, schemas: Iterable[FactSchema] | None) -> frozenset[str]:
    """États possibles d'un champ sur les faits valides de la portée ; sans
    schéma, le champ peut manquer ou valoir n'importe quoi."""
    if schemas is None:
        return frozenset({"absent", "any"})
    states: set[str] = set()
    for schema in schemas:
        spec = schema.field_spec(name)
        if spec is None:
            states |= {"absent", "any"}
        else:
            sorts, required = spec
            states |= set(sorts)
            if not required:
                states.add("absent")
    return frozenset(states)


def check_rule(rule_id: str, leaves: list[Any], schemas: list[FactSchema]) -> None:
    """Vérifications de compilation d'une règle couverte par des schémas :
    champs déclarés, et feuilles capables de valoir TRUE et FALSE."""
    for leaf in leaves:
        name = leaf.field_name
        for schema in schemas:
            if schema.field_spec(name) is None and schema.extra == "forbid":
                close = difflib.get_close_matches(name, schema.declared(), n=3)
                hint = f" (did you mean {', '.join(repr(c) for c in close)}?)" if close else ""
                raise InvalidConditionError(
                    f"rule {rule_id!r}: field {name!r} is not declared in the schema "
                    f"of fact type {schema.fact_type!r}{hint}"
                )
        truths: set[Truth] = set()
        for state in field_states(name, schemas):
            truths |= leaf_truths(leaf, state)
        types = ", ".join(repr(s.fact_type) for s in schemas)
        if _T not in truths:
            raise InvalidConditionError(
                f"rule {rule_id!r}: condition {leaf.description!r} can never be "
                f"true on facts of type {types}"
            )
        if _F not in truths:
            raise InvalidConditionError(
                f"rule {rule_id!r}: condition {leaf.description!r} can never be "
                f"false on facts of type {types}"
            )
