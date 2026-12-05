"""Field, FieldCondition, CompositeCondition — expressions de condition
indexables et composables par surcharge d'opérateurs. Rule — implémentation
concrète de Evaluable utilisée par le DSL. @rule — décorateur d'enregistrement.

Implémenté par Gemini (mission docs/core-spec.md), intégré avec une
correction : EvaluationResult transporte désormais `condition_trace`
(l'arbre réel produit par .evaluate()) et non plus `condition_results`
(un champ plat, hérité d'avant l'introduction de ConditionTrace en arbre —
voir la note d'intégration dans _core.py).

Test sur téléphone : `python3 -m sinmonto._dsl` depuis le dossier parent
de sinmonto/.
"""

from __future__ import annotations

import re
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Sequence

from ._core import Effect, EvaluationResult, Fact, Signal
from ._exceptions import InvalidConditionError, InvalidEffectError
from ._trace import ConditionTrace

__all__ = [
    "Field",
    "FieldCondition",
    "CompositeCondition",
    "Rule",
    "rule",
]


def _to_condition(val: Any) -> "FieldCondition | CompositeCondition":
    if isinstance(val, (FieldCondition, CompositeCondition)):
        return val
    raise TypeError(f"Expected FieldCondition or CompositeCondition, got {type(val).__name__}")


_ADDRESS_RE = re.compile(r" at 0x[0-9a-fA-F]+")

# Fast path conservateur : seuls les types exacts dont repr() ne peut pas
# introduire une adresse mémoire ni être réécrit par _ADDRESS_RE.
_STABLE_REPR_PRIMITIVES = frozenset((type(None), bool, int, float, complex))

# Références dont la description de trace peut être calculée une seule fois :
# types exacts immuables, dont _stable_repr ne dépend que de la valeur.
_IMMUTABLE_REFERENCE_LEAVES = frozenset(
    (type(None), bool, int, float, complex, str, bytes, Decimal)
)


def _is_immutable_reference(value: Any) -> bool:
    """Vrai si value ne peut pas changer après la construction de la condition.

    Parcours itératif : aucune RecursionError, quelle que soit l'imbrication.
    """
    pending = [value]
    while pending:
        item = pending.pop()
        item_type = type(item)
        if item_type in _IMMUTABLE_REFERENCE_LEAVES:
            continue
        if item_type is tuple or item_type is frozenset:
            pending.extend(item)
            continue
        return False
    return True


def _type_name(value: Any) -> str:
    value_type = type(value)
    return f"{value_type.__module__}.{value_type.__qualname__}"


def _stable_sort_key(value: Any) -> tuple[str, str]:
    """Clé indépendante de l'ordre de hash et des adresses mémoire."""
    return (_type_name(value), _stable_repr(value))


def _stable_repr(value: Any, _path: set[int] | None = None) -> str:
    """Représentation stable des références inscrites dans une trace.

    Les conteneurs sont parcourus récursivement ; les ensembles et mappings
    sont triés par représentation canonique. Une feuille opaque utilisant
    object.__repr__ est décrite par son nom de classe, jamais par son adresse.
    """
    value_type = type(value)
    if value_type in _STABLE_REPR_PRIMITIVES:
        return repr(value)

    if _path is None:
        _path = set()

    is_mapping = isinstance(value, MappingABC)
    is_list = isinstance(value, list)
    is_tuple = isinstance(value, tuple)
    is_set = isinstance(value, set)
    is_frozenset = isinstance(value, frozenset)
    is_container = is_mapping or is_list or is_tuple or is_set or is_frozenset

    if is_container:
        object_id = id(value)
        if object_id in _path:
            return "<cycle>"
        _path.add(object_id)
        try:
            if is_mapping:
                items = [
                    (_stable_repr(key, _path), _stable_repr(item, _path))
                    for key, item in value.items()
                ]
                items.sort()
                return "{" + ", ".join(
                    f"{key}: {item}" for key, item in items
                ) + "}"

            if is_list:
                items = [_stable_repr(item, _path) for item in value]
                return "[" + ", ".join(items) + "]"

            if is_tuple:
                items = [_stable_repr(item, _path) for item in value]
                body = ", ".join(items)
                if len(items) == 1:
                    body += ","
                return "(" + body + ")"

            items = sorted(value, key=_stable_sort_key)
            rendered = [_stable_repr(item, _path) for item in items]
            body = ", ".join(rendered)
            if is_frozenset:
                return "frozenset({" + body + "})"
            if not rendered:
                return "set()"
            return "{" + body + "}"
        finally:
            _path.remove(object_id)

    if value_type.__repr__ is object.__repr__:
        return f"<{value_type.__name__}>"
    return _ADDRESS_RE.sub(" at <adresse>", repr(value))


class Field:
    """Reference to a field of a Fact payload."""

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __gt__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "gt", value)

    def __ge__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "gte", value)

    def __lt__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "lt", value)

    def __le__(self, value: Any) -> "FieldCondition":
        return FieldCondition(self.name, "lte", value)

    def __eq__(self, value: Any) -> "FieldCondition":  # type: ignore[override]
        return FieldCondition(self.name, "eq", value)

    def __ne__(self, value: Any) -> "FieldCondition":  # type: ignore[override]
        return FieldCondition(self.name, "ne", value)

    __hash__ = None  # Field.__eq__ est détourné — non hashable, assumé (§5)

    def in_(
        self, values: Sequence[Any] | set[Any] | frozenset[Any]
    ) -> "FieldCondition":
        if isinstance(values, (set, frozenset)):
            values = sorted(values, key=_stable_sort_key)
        return FieldCondition(self.name, "in", tuple(values))


_VALID_OPERATORS = frozenset({"eq", "ne", "neq", "gt", "ge", "gte", "lt", "le", "lte", "in"})


class _DescriptionSlot:
    """Slot de cache de FieldCondition, hors des champs dataclass.

    Ni __init__ ni __getstate__ n'y touchent : la construction ne paie rien
    (suite B4 compile), fields()/asdict()/repr/égalité/hash restent ceux
    d'avant 0.1.0, et une copie ou un pickle repart sans cache. Non
    initialisé tant que la condition n'a pas été évaluée ; ensuite la
    description mémoïsée, ou None si la référence est mutable (rendue à
    chaque évaluation).
    """

    __slots__ = ("_description",)


@dataclass(frozen=True, slots=True)
class FieldCondition(_DescriptionSlot):
    """Elementary condition on one field of a Fact."""

    field_name: str
    operator: str
    reference: Any

    def __post_init__(self) -> None:
        # Avant : un opérateur inconnu (ex. faute de frappe "gtt") ne levait
        # jamais rien, nulle part — evaluate() retournait juste False en
        # silence, pour toujours. Contraire à "fail loud". Validé ici, au
        # moment le plus tôt possible — avant même add_rule()/compile().
        # Trouvé en revue croisée (ChatGPT, Qwen, Kimi) — 2026-08.
        if self.operator not in _VALID_OPERATORS:
            raise InvalidConditionError(
                f"Unknown FieldCondition operator: {self.operator!r}. "
                f"Expected one of: {sorted(_VALID_OPERATORS)}"
            )

    def __and__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("and", (self, _to_condition(other)))

    def __or__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("or", (self, _to_condition(other)))

    def __invert__(self) -> "CompositeCondition":
        return CompositeCondition("not", (self,))

    def evaluate(self, fact: Fact | None) -> ConditionTrace:
        """Evaluate the condition on the given fact. If fact is None or the
        field is missing, return False without raising."""
        try:
            desc = self._description
        except AttributeError:
            # Première évaluation. La description ne dépend que de
            # field_name, operator et reference : si les trois sont immuables,
            # elle ne changera plus et peut être mémoïsée. Course bénigne
            # entre threads : tous écrivent la même valeur.
            desc = (
                f"{self.field_name} {self.operator} "
                f"{_stable_repr(self.reference)}"
            )
            cacheable = type(self.field_name) is str and _is_immutable_reference(
                self.reference
            )
            object.__setattr__(self, "_description", desc if cacheable else None)
        else:
            if desc is None:
                desc = (
                    f"{self.field_name} {self.operator} "
                    f"{_stable_repr(self.reference)}"
                )

        if fact is None or self.field_name not in fact.payload:
            return ConditionTrace(
                kind="field", description=desc, result=False, actual_value=None, children=()
            )

        actual_value = fact.payload[self.field_name]
        res = False
        try:
            op = self.operator
            if op == "eq":
                res = actual_value == self.reference
            elif op in ("ne", "neq"):
                res = actual_value != self.reference
            elif op == "gt":
                res = actual_value > self.reference
            elif op in ("ge", "gte"):
                res = actual_value >= self.reference
            elif op == "lt":
                res = actual_value < self.reference
            elif op in ("le", "lte"):
                res = actual_value <= self.reference
            elif op == "in":
                res = actual_value in self.reference
        except (TypeError, ValueError):
            res = False

        return ConditionTrace(
            kind="field", description=desc, result=bool(res), actual_value=actual_value, children=()
        )


_VALID_KINDS = frozenset({"and", "or", "not"})


@dataclass(frozen=True, slots=True)
class CompositeCondition:
    """Boolean combination (AND, OR, NOT) of conditions."""

    kind: str
    children: tuple["FieldCondition | CompositeCondition", ...]

    def __post_init__(self) -> None:
        # Avant : un kind inconnu (ex. "xor") ne levait ValueError qu'à
        # evaluate() — trop tard, après add_rule()/compile(). Validé ici
        # pour un vrai fail-loud à la construction. Trouvé en revue croisée
        # (Qwen) — 2026-08.
        kind = self.kind.lower()
        if kind not in _VALID_KINDS:
            raise InvalidConditionError(
                f"Unknown composite condition kind: {self.kind!r}. "
                f"Expected one of: {sorted(_VALID_KINDS)}"
            )
        if kind == "not" and len(self.children) != 1:
            raise InvalidConditionError(
                "NOT requires exactly one child; "
                f"got {len(self.children)}"
            )
        object.__setattr__(self, "kind", kind)

    def __and__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("and", (self, _to_condition(other)))

    def __or__(self, other: Any) -> "CompositeCondition":
        return CompositeCondition("or", (self, _to_condition(other)))

    def __invert__(self) -> "CompositeCondition":
        return CompositeCondition("not", (self,))

    def evaluate(self, fact: Fact | None) -> ConditionTrace:
        """Evaluate the condition tree. AND and OR short-circuit: branches that
        are not evaluated do not appear in children."""
        kind_lower = self.kind.lower()

        if kind_lower == "and":
            child_traces: list[ConditionTrace] = []
            overall_result = True
            for child in self.children:
                trace = child.evaluate(fact)
                child_traces.append(trace)
                if not trace.result:
                    overall_result = False
                    break
            return ConditionTrace(
                kind="and", description="AND", result=overall_result,
                actual_value=None, children=tuple(child_traces),
            )

        elif kind_lower == "or":
            child_traces = []
            overall_result = False
            for child in self.children:
                trace = child.evaluate(fact)
                child_traces.append(trace)
                if trace.result:
                    overall_result = True
                    break
            return ConditionTrace(
                kind="or", description="OR", result=overall_result,
                actual_value=None, children=tuple(child_traces),
            )

        elif kind_lower == "not":
            if not self.children:
                return ConditionTrace(kind="not", description="NOT", result=True, children=())
            child_trace = self.children[0].evaluate(fact)
            return ConditionTrace(
                kind="not", description="NOT", result=not child_trace.result,
                children=(child_trace,),
            )

        else:
            raise ValueError(f"Unknown condition kind: {self.kind}")


class Rule:
    """Standard implementation of the Evaluable protocol for DSL rules."""

    __slots__ = ("rule_id", "priority", "condition", "action")

    def __init__(
        self,
        rule_id: str,
        priority: int = 0,
        condition: "FieldCondition | CompositeCondition | None" = None,
        action: Callable[..., Any] | None = None,
    ) -> None:
        self.rule_id = rule_id
        self.priority = priority
        self.condition = condition
        self.action = action

    def evaluate(self, ctx: Any, fact: Fact | None) -> EvaluationResult:
        cond_trace: ConditionTrace | None = None

        if self.condition is not None:
            cond_trace = self.condition.evaluate(fact)
            cond_matched = cond_trace.result
        else:
            cond_matched = True

        if not cond_matched:
            return EvaluationResult(
                matched=False,
                effects=(),
                derived_signals=(),
                context_delta={},
                condition_trace=cond_trace,
            )

        effects: list[Effect] = []
        derived_signals: list[Signal] = []
        context_delta: dict[str, Any] = {}

        if self.action is not None:
            res = self.action(ctx, fact)
            if res is None:
                pass
            elif isinstance(res, Effect):
                effects.append(res)
            elif isinstance(res, Signal):
                derived_signals.append(res)
            elif isinstance(res, dict):
                context_delta.update(res)
            elif isinstance(res, (list, tuple)):
                for item in res:
                    if isinstance(item, Effect):
                        effects.append(item)
                    elif isinstance(item, Signal):
                        derived_signals.append(item)
                    elif isinstance(item, dict):
                        context_delta.update(item)
                    else:
                        raise InvalidEffectError(
                            f"Unrecognized item in the action result of rule "
                            f"'{self.rule_id}': {type(item).__name__}. "
                            "Expected Effect, Signal or dict."
                        )
            else:
                # Avant : un retour non reconnu (int, str, EvaluationResult
                # direct...) était silencieusement ignoré — matched=True mais
                # 0 effet, sans trace ni erreur, le moteur "mentait poliment".
                # EvaluationResult direct est maintenant explicitement
                # interdit : ça permettait à une action d'écraser le
                # condition_trace déjà calculé par la règle, une deuxième
                # voie de mutation qui contourne la trace construite plus
                # haut. Trouvé en revue croisée (ChatGPT, Qwen) — 2026-08.
                raise InvalidEffectError(
                    f"Unrecognized action result for rule "
                    f"'{self.rule_id}': {type(res).__name__}. Expected None, "
                    "Effect, Signal, dict, or a list/tuple of these."
                )

        return EvaluationResult(
            matched=True,
            effects=tuple(effects),
            derived_signals=tuple(derived_signals),
            context_delta=context_delta,
            condition_trace=cond_trace,
        )


def rule(
    rule_id_or_func: "str | Callable[..., Any] | None" = None,
    *,
    name: str | None = None,
    priority: int = 0,
    condition: "FieldCondition | CompositeCondition | None" = None,
    engine: Any | None = None,
) -> Any:
    """Decorator that registers a rule with a DecisionEngine.

    Supported forms:
      - @rule(name="my_name", priority=10, condition=cond)
      - @rule("my_id", priority=10, condition=cond, engine=engine)
      - @rule (no arguments: uses the function name)
    """

    def _register(r: Rule) -> None:
        if engine is None:
            return
        if hasattr(engine, "add_rule"):
            engine.add_rule(r)
        elif hasattr(engine, "register"):
            engine.register(r)
        elif hasattr(engine, "register_rule"):
            engine.register_rule(r)

    def decorator(fn: Callable[..., Any]) -> Rule:
        r_id = name or (rule_id_or_func if isinstance(rule_id_or_func, str) else None) or fn.__name__
        r = Rule(rule_id=r_id, priority=priority, condition=condition, action=fn)
        _register(r)
        return r

    if callable(rule_id_or_func):
        fn = rule_id_or_func
        r_id = name or fn.__name__
        r = Rule(rule_id=r_id, priority=priority, condition=condition, action=fn)
        _register(r)
        return r

    return decorator


