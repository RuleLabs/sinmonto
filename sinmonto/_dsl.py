"""Field, FieldCondition, CompositeCondition : conditions évaluées en logique
de Kleene forte (note de conception 0.2, §1). Rule : implémentation concrète
d'Evaluable, avec portée (on, on_signal) et déclaration d'effets (emits,
writes, derives). @rule : décorateur d'enregistrement.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from ._core import Effect, EvaluationResult, Fact, Signal
from .codec import _encode_frozen
from ._exceptions import (
    EngineConfigurationError,
    InvalidConditionError,
    InvalidEffectError,
)
from ._trace import ConditionTrace
from ._truth import Truth
from ._values import (
    ORDERED_SORTS,
    contains_nan,
    eq3,
    freeze,
    is_nan,
    order3,
    sort_of,
    stable_repr,
)

__all__ = ["Field", "FieldCondition", "CompositeCondition", "Rule", "rule"]

_OPERATORS = {
    "eq": "eq", "ne": "ne", "neq": "ne",
    "gt": "gt", "ge": "ge", "gte": "ge",
    "lt": "lt", "le": "le", "lte": "le",
    "in": "in", "exists": "exists",
}
_ORDER = {
    "lt": lambda c: c < 0,
    "le": lambda c: c <= 0,
    "gt": lambda c: c > 0,
    "ge": lambda c: c >= 0,
}
_INT64 = 2**63
_MISSING = object()  # absence d'un champ (None est une valeur de l'univers)


def _field_name(name: Any) -> str:
    if type(name) is not str or not name:
        raise InvalidConditionError(
            f"a field name must be a non-empty str; got {name!r}"
        )
    return name


class Field:
    """Reference to a field of a Fact payload.

    Comparison operators build FieldCondition objects: ``==``, ``!=``, ``<``,
    ``<=``, ``>``, ``>=``, plus ``in_(values)`` and ``exists()``.
    """

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = _field_name(name)

    def __gt__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "gt", value)

    def __ge__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "ge", value)

    def __lt__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "lt", value)

    def __le__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "le", value)

    def __eq__(self, value: Any) -> "FieldCondition":  # type: ignore[override]
        return FieldCondition(self.name, "eq", value)

    def __ne__(self, value: Any) -> "FieldCondition":  # type: ignore[override]
        return FieldCondition(self.name, "ne", value)

    __hash__ = None  # Field.__eq__ construit une condition : non hachable

    def in_(self, values: Any) -> "FieldCondition":
        """Membership: TRUE if the field equals one of the values (a list,
        tuple, set or frozenset; a str, bytes or mapping is refused)."""
        return FieldCondition(self.name, "in", values)

    def exists(self) -> "FieldCondition":
        """TRUE if the field is present in the fact, FALSE if it is missing.
        Never UNKNOWN: the way to write an optional field."""
        return FieldCondition(self.name, "exists")


class _DescriptionSlot:
    """Slot de cache de la description, hors des champs dataclass : une copie
    ou un pickle repart sans cache, l'égalité et le hash l'ignorent."""

    __slots__ = ("_description",)


def _reference(operator: str, reference: Any) -> Any:
    """Valide et gèle la référence d'une condition (note §1.3)."""
    if operator == "exists":
        if reference is not None:
            raise InvalidConditionError("exists() takes no reference value")
        return None
    if operator == "in":
        if isinstance(reference, (str, bytes, bytearray, Mapping)) or not isinstance(
            reference, (list, tuple, set, frozenset)
        ):
            raise InvalidConditionError(
                "in_() expects a list, tuple, set or frozenset of values; got "
                f"{type(reference).__name__}"
            )
        try:
            frozen = freeze(tuple(reference), "in_() values")
        except (TypeError, ValueError) as exc:
            raise InvalidConditionError(str(exc)) from None
        if contains_nan(frozen):
            raise InvalidConditionError(
                "in_() values must not contain NaN: its equality is undefined"
            )
        if isinstance(reference, (set, frozenset)):
            frozen = tuple(sorted(frozen, key=_encode_frozen))
        return frozen
    try:
        frozen = freeze(reference, "condition reference")
    except (TypeError, ValueError) as exc:
        raise InvalidConditionError(str(exc)) from None
    if contains_nan(frozen):
        raise InvalidConditionError(
            "a condition reference must not contain NaN: the condition would "
            "always be unknown"
        )
    if operator in _ORDER and sort_of(frozen) not in ORDERED_SORTS:
        raise InvalidConditionError(
            f"an order comparison needs a number, text, bytes, date or datetime "
            f"reference; got {type(reference).__name__}"
        )
    return frozen


def _unknown_detail(operator: str, value: Any, reference: Any) -> str:
    if operator in _ORDER:
        if is_nan(value):
            return "NaN has no order"
        sv, sr = sort_of(value), sort_of(reference)
        if sv != sr:
            return f"a {sv} value cannot be ordered with a {sr} reference"
        return f"{sv} values have no order"
    return "the value contains NaN, whose equality is undefined"


@dataclass(frozen=True, slots=True)
class FieldCondition(_DescriptionSlot):
    """Elementary condition on one field of a Fact.

    operator is one of eq, ne, lt, le, gt, ge, in, exists (the aliases neq,
    lte and gte are normalized). The reference is a value of the universe,
    frozen at construction; it is refused when the condition could only be
    UNKNOWN (NaN, or an order comparison with a value that has no order).
    """

    field_name: str
    operator: str
    reference: Any = None

    def __post_init__(self) -> None:
        _field_name(self.field_name)
        if type(self.operator) is not str or self.operator not in _OPERATORS:
            raise InvalidConditionError(
                f"Unknown FieldCondition operator: {self.operator!r}. "
                f"Expected one of: {sorted(_OPERATORS)}"
            )
        operator = _OPERATORS[self.operator]
        object.__setattr__(self, "operator", operator)
        object.__setattr__(self, "reference", _reference(operator, self.reference))

    def __and__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("and", (self, other))

    def __or__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("or", (self, other))

    def __invert__(self) -> "CompositeCondition":
        return CompositeCondition("not", (self,))

    @property
    def description(self) -> str:
        """Deterministic text of the condition, as shown in traces."""
        try:
            return self._description
        except AttributeError:
            pass
        if self.operator == "exists":
            desc = f"{self.field_name} exists"
        else:
            desc = f"{self.field_name} {self.operator} {stable_repr(self.reference)}"
        object.__setattr__(self, "_description", desc)
        return desc

    def evaluate(self, fact: Fact | None) -> ConditionTrace:
        """Evaluate the condition on a fact (None: no fact). A missing field
        gives UNKNOWN, except for exists(), which gives FALSE."""
        desc = self.description
        name = self.field_name
        op = self.operator
        value = _MISSING if fact is None else fact.payload.get(name, _MISSING)
        if value is _MISSING:
            if op == "exists":
                return ConditionTrace("field", desc, Truth.FALSE)
            return ConditionTrace("field", desc, Truth.UNKNOWN,
                                  detail=f"field {name!r} is missing")
        if op == "exists":
            truth = Truth.TRUE
        elif op == "eq":
            truth = eq3(value, self.reference)
        elif op == "ne":
            truth = ~eq3(value, self.reference)
        elif op == "in":
            truth = Truth.FALSE
            for item in self.reference:
                truth = truth | eq3(value, item)
                if truth is Truth.TRUE:
                    break
        else:
            c = order3(value, self.reference)
            truth = Truth.UNKNOWN if c is None else Truth.of(_ORDER[op](c))
        detail = None
        if truth is Truth.UNKNOWN:
            detail = _unknown_detail(op, value, self.reference)
        return ConditionTrace("field", desc, truth, value, (), detail)


_KINDS = frozenset({"and", "or", "not"})

# Profondeur maximale d'une condition : une FieldCondition compte 1, une
# composition 1 + la profondeur de son enfant le plus profond. Bornée comme
# les valeurs : compilation, évaluation, analyse et trace restent loin de la
# limite de récursion de Python.
MAX_CONDITION_DEPTH = 100


class _DepthSlot:
    """Slot de cache de la profondeur, hors des champs dataclass (comme
    _DescriptionSlot) : une copie ou un pickle la recalcule à la demande."""

    __slots__ = ("_depth",)


def _condition_depth(condition: Any) -> int:
    if isinstance(condition, FieldCondition):
        return 1
    try:
        return condition._depth
    except AttributeError:
        pass
    depth = 1 + max((_condition_depth(c) for c in condition.children), default=0)
    object.__setattr__(condition, "_depth", depth)
    return depth


@dataclass(frozen=True, slots=True)
class CompositeCondition(_DepthSlot):
    """Combination of conditions: "and", "or" (n-ary) or "not" (one child).

    Nested AND inside AND, and OR inside OR, are flattened at construction:
    ``a & b & c`` and ``a & (b & c)`` give the same AND with three children.
    AND stops at the first FALSE child and OR at the first TRUE child;
    UNKNOWN does not stop them. An empty AND is TRUE, an empty OR is FALSE.
    A condition is at most 100 levels deep (a field condition counts as one
    level); a deeper one raises InvalidConditionError.
    """

    kind: str
    children: tuple["FieldCondition | CompositeCondition", ...]

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind.lower() not in _KINDS:
            raise InvalidConditionError(
                f"Unknown composite condition kind: {self.kind!r}. "
                f"Expected one of: {sorted(_KINDS)}"
            )
        kind = self.kind.lower()
        if isinstance(self.children, (str, bytes, Mapping)) or not isinstance(
            self.children, (list, tuple)
        ):
            raise InvalidConditionError(
                "CompositeCondition children must be a tuple or list of conditions"
            )
        flat: list[FieldCondition | CompositeCondition] = []
        for child in self.children:
            if not isinstance(child, (FieldCondition, CompositeCondition)):
                raise InvalidConditionError(
                    "Expected FieldCondition or CompositeCondition, got "
                    f"{type(child).__name__}"
                )
            if kind != "not" and isinstance(child, CompositeCondition) and child.kind == kind:
                flat.extend(child.children)
            else:
                flat.append(child)
        if kind == "not" and len(flat) != 1:
            raise InvalidConditionError(
                f"NOT requires exactly one child; got {len(flat)}"
            )
        depth = 1 + max((_condition_depth(c) for c in flat), default=0)
        if depth > MAX_CONDITION_DEPTH:
            raise InvalidConditionError(
                f"condition too deep: at most {MAX_CONDITION_DEPTH} levels of "
                "nested conditions (a field condition counts as one level)"
            )
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "children", tuple(flat))
        object.__setattr__(self, "_depth", depth)

    def __and__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("and", (self, other))

    def __or__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("or", (self, other))

    def __invert__(self) -> "CompositeCondition":
        return CompositeCondition("not", (self,))

    def evaluate(self, fact: Fact | None) -> ConditionTrace:
        """Evaluate the tree with strong Kleene logic. Only the children
        actually evaluated appear in the trace."""
        if self.kind == "not":
            child = self.children[0].evaluate(fact)
            return ConditionTrace("not", "NOT", ~child.truth, None, (child,))
        is_and = self.kind == "and"
        stop = Truth.FALSE if is_and else Truth.TRUE
        result = Truth.TRUE if is_and else Truth.FALSE
        traces: list[ConditionTrace] = []
        for child in self.children:
            trace = child.evaluate(fact)
            traces.append(trace)
            if trace.truth is stop:
                result = stop
                break
            if trace.truth is Truth.UNKNOWN:
                result = Truth.UNKNOWN
        return ConditionTrace(self.kind, self.kind.upper(), result, None, tuple(traces))


def leaves(condition: Any) -> Iterable[FieldCondition]:
    """Feuilles d'un arbre de conditions, de gauche à droite."""
    if isinstance(condition, FieldCondition):
        yield condition
    elif isinstance(condition, CompositeCondition):
        for child in condition.children:
            yield from leaves(child)


def names(value: Any, where: str, *, allow_empty: bool) -> frozenset[str] | None:
    """Ensemble de noms d'une déclaration (on, on_signal, emits, writes)."""
    if value is None:
        return None
    if type(value) is str:
        value = (value,)
    elif isinstance(value, (bytes, bytearray, Mapping)) or not isinstance(
        value, (list, tuple, set, frozenset)
    ):
        raise EngineConfigurationError(
            f"{where} must be a str or a list, tuple or set of str"
        )
    items = frozenset(value)
    if not items and not allow_empty:
        raise EngineConfigurationError(f"{where} must not be empty")
    for item in items:
        if type(item) is not str or not item:
            raise EngineConfigurationError(f"{where} must contain non-empty str only")
    return items


def check_priority(priority: Any, where: str) -> int:
    if type(priority) is not int or not -_INT64 <= priority < _INT64:
        raise EngineConfigurationError(
            f"{where} must be an int (not a bool) that fits in 64 bits; got {priority!r}"
        )
    return priority


@dataclass(frozen=True, slots=True, eq=False)
class Rule:
    """Standard implementation of the Evaluable protocol.

    rule_id: non-empty str. priority: int; higher runs first, then
    registration order. condition: FieldCondition, CompositeCondition or None
    (always TRUE). action(ctx, fact) runs only when the condition is TRUE and
    returns None, an Effect, a Signal, a dict of context deltas, or a list or
    tuple of these.

    Scope: on (fact types) and on_signal (signal types) restrict the facts and
    signals the rule is a candidate for; None means all. Declaration: emits
    (effect types), writes (context keys) and derives (derived signals
    allowed); None means not declared. A declared rule that produces anything
    outside its declaration fails with InvalidEffectError.
    """

    rule_id: str
    priority: int = 0
    condition: "FieldCondition | CompositeCondition | None" = None
    action: Callable[..., Any] | None = None
    on: frozenset[str] | None = field(default=None, kw_only=True)
    on_signal: frozenset[str] | None = field(default=None, kw_only=True)
    emits: frozenset[str] | None = field(default=None, kw_only=True)
    writes: frozenset[str] | None = field(default=None, kw_only=True)
    derives: bool | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        if type(self.rule_id) is not str or not self.rule_id:
            raise EngineConfigurationError(
                f"rule_id must be a non-empty str; got {self.rule_id!r}"
            )
        check_priority(self.priority, f"priority of rule {self.rule_id!r}")
        if self.condition is not None and not isinstance(
            self.condition, (FieldCondition, CompositeCondition)
        ):
            raise InvalidConditionError(
                f"condition of rule '{self.rule_id}' must be None, "
                f"FieldCondition or CompositeCondition; got "
                f"{type(self.condition).__name__}"
            )
        if self.action is not None and not callable(self.action):
            raise EngineConfigurationError(
                f"action of rule {self.rule_id!r} must be callable"
            )
        set_ = object.__setattr__
        set_(self, "on", names(self.on, f"on of rule {self.rule_id!r}", allow_empty=False))
        set_(self, "on_signal",
             names(self.on_signal, f"on_signal of rule {self.rule_id!r}", allow_empty=False))
        set_(self, "emits", names(self.emits, f"emits of rule {self.rule_id!r}", allow_empty=True))
        set_(self, "writes",
             names(self.writes, f"writes of rule {self.rule_id!r}", allow_empty=True))
        if self.derives is not None and type(self.derives) is not bool:
            raise EngineConfigurationError(
                f"derives of rule {self.rule_id!r} must be True, False or None"
            )

    def evaluate(self, ctx: Any, fact: Fact | None) -> EvaluationResult:
        if self.condition is None:
            trace = None
            truth = Truth.TRUE
        else:
            trace = self.condition.evaluate(fact)
            truth = trace.truth
        if truth is not Truth.TRUE:
            return EvaluationResult(truth, (), (), {}, trace)

        effects: list[Effect] = []
        derived: list[Signal] = []
        delta: dict[Any, Any] = {}
        if self.action is not None:
            res = self.action(ctx, fact)
            items = res if isinstance(res, (list, tuple)) else (res,)
            for item in items:
                if item is None and not isinstance(res, (list, tuple)):
                    continue
                if isinstance(item, Effect):
                    effects.append(item)
                elif isinstance(item, Signal):
                    derived.append(item)
                elif isinstance(item, dict):
                    delta.update(item)
                else:
                    raise InvalidEffectError(
                        f"Unrecognized action result for rule '{self.rule_id}': "
                        f"{type(item).__name__}. Expected None, Effect, Signal, "
                        "dict, or a list/tuple of these."
                    )
        return EvaluationResult(Truth.TRUE, tuple(effects), tuple(derived), delta, trace)


def rule(
    rule_id_or_func: "str | Callable[..., Any] | None" = None,
    *,
    name: str | None = None,
    priority: int = 0,
    condition: "FieldCondition | CompositeCondition | None" = None,
    engine: Any | None = None,
    on: Any = None,
    on_signal: Any = None,
    emits: Any = None,
    writes: Any = None,
    derives: bool | None = None,
) -> Any:
    """Decorator that builds a Rule from a function and, when engine is
    given, registers it with engine.add_rule().

    Supported forms:
      - @rule(name="my_name", priority=10, condition=cond, engine=engine)
      - @rule("my_id", priority=10, condition=cond, engine=engine)
      - @rule (no arguments: uses the function name)
    """

    def build(fn: Callable[..., Any], rule_id: str) -> Rule:
        r = Rule(rule_id, priority, condition, fn, on=on, on_signal=on_signal,
                 emits=emits, writes=writes, derives=derives)
        if engine is not None:
            engine.add_rule(r)
        return r

    if callable(rule_id_or_func):
        fn = rule_id_or_func
        return build(fn, name or fn.__name__)

    def decorator(fn: Callable[..., Any]) -> Rule:
        rid = name or (rule_id_or_func if isinstance(rule_id_or_func, str) else None)
        return build(fn, rid or fn.__name__)

    return decorator
