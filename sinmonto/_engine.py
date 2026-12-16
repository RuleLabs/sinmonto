"""EngineConfig, AlphaIndex, DecisionEngine (note de conception 0.2, §3).

Cycle d'evaluate() : la cascade de signaux dérivés est traitée dans une file
FIFO ; les contextes vivent dans un ensemble de travail (un par entité) et
sont enregistrés en une seule opération atomique à la fin (save_all). Une
erreur qui remonte à l'appelant (StaleContextError, ClockError,
FactSchemaError, fail_loud) n'enregistre donc rien.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from collections.abc import Iterable, Mapping
from typing import Any

from json.encoder import encode_basestring_ascii as _json_str

from . import codec
from ._context import (
    ContextStore,
    EvaluationContext,
    FactStore,
    FrozenContext,
    InMemoryContextStore,
    InMemoryFactStore,
)
from ._core import Clock, Decision, Effect, EvaluationResult, Fact, ManualClock, Signal
from ._dsl import (
    MAX_CONDITION_DEPTH,
    CompositeCondition,
    FieldCondition,
    Rule,
    check_priority,
    leaves,
    names,
)
from ._exceptions import (
    ClockError,
    ContextCorruptionError,
    DuplicateRuleError,
    EngineAlreadyCompiledError,
    EngineConfigurationError,
    EngineNotCompiledError,
    InvalidConditionError,
    InvalidEffectError,
    MaxDerivedDepthExceededError,
    RuleEvaluationError,
)
from ._schema import FactSchema, check_rule, condition_truths, field_states
from ._trace import ConditionTrace, DecisionTrace, HopTrace, RuleTrace
from ._truth import Truth
from ._values import EMPTY_MAP, _FrozenMap, freeze, thaw

_POLICIES = ("continue", "fail_fast", "fail_loud")
_TRACE_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/RuleLabs/sinmonto/trace-id/1")
_NO_CONDITION = ConditionTrace("none", "(no condition: always true)", Truth.TRUE)


@dataclass(frozen=True, slots=True)
class EngineConfig:
    """Runtime configuration of a DecisionEngine.

    rule_error_policy: "continue" (default: a failing rule is traced, the
    others run), "fail_fast" (the remaining rules of the hop are skipped) or
    "fail_loud" (the error reaches the caller and nothing is saved).
    max_derived_depth: maximum depth of derived signals (int >= 0, default 3).
    """

    rule_error_policy: str = "continue"
    max_derived_depth: int = 3

    def __post_init__(self) -> None:
        if self.rule_error_policy not in _POLICIES:
            raise EngineConfigurationError(
                f"rule_error_policy must be one of {', '.join(_POLICIES)}; "
                f"got {self.rule_error_policy!r}"
            )
        depth = self.max_derived_depth
        if type(depth) is not int or depth < 0:
            raise EngineConfigurationError(
                f"max_derived_depth must be an int >= 0; got {depth!r}"
            )


class AlphaIndex:
    """Index of rules by the fields their condition references.

    A rule whose condition is not FALSE on an empty fact (no condition, an
    empty AND, a NOT of a field condition...) is a candidate for every fact;
    any other rule is indexed on its fields. A condition depends only on the
    fields it references, so match() returns every rule whose condition is
    not FALSE on the fact: a superset of the rules that fire, never less.
    """

    def __init__(self) -> None:
        self._field_index: dict[Any, set[str]] = {}
        self._always: set[str] = set()

    def index_rule(self, rule_id: str, condition: "FieldCondition | CompositeCondition | None") -> None:
        if condition is None or condition.evaluate(None).truth is not Truth.FALSE:
            self._always.add(rule_id)
            return
        for leaf in leaves(condition):
            self._field_index.setdefault(leaf.field_name, set()).add(rule_id)

    def match(self, fact: Fact | None) -> set[str]:
        candidates = set(self._always)
        if fact is not None:
            for name in fact.payload:
                ids = self._field_index.get(name)
                if ids:
                    candidates |= ids
        return candidates


class _Info:
    """Ce que le moteur retient d'une règle enregistrée."""

    __slots__ = ("rule", "rule_id", "condition", "on", "on_signal", "emits",
                 "writes", "derives", "checked", "rank", "leaves")

    def __init__(self, rule: Any, index: int) -> None:
        rule_id = getattr(rule, "rule_id", None)
        if type(rule_id) is not str or not rule_id:
            raise EngineConfigurationError(
                f"a rule must have a non-empty str rule_id; got {rule_id!r}"
            )
        if not callable(getattr(rule, "evaluate", None)):
            raise EngineConfigurationError(
                f"rule {rule_id!r} must implement evaluate(ctx, fact)"
            )
        priority = check_priority(getattr(rule, "priority", None), f"priority of rule {rule_id!r}")
        condition = getattr(rule, "condition", None)
        if condition is not None and not isinstance(condition, (FieldCondition, CompositeCondition)):
            raise InvalidConditionError(
                f"condition of rule '{rule_id}' must be None, FieldCondition or "
                f"CompositeCondition; got {type(condition).__name__}"
            )
        self.rule = rule
        self.rule_id = rule_id
        self.condition = condition
        self.on = names(getattr(rule, "on", None), f"on of rule {rule_id!r}", allow_empty=False)
        self.on_signal = names(getattr(rule, "on_signal", None),
                               f"on_signal of rule {rule_id!r}", allow_empty=False)
        self.emits = names(getattr(rule, "emits", None), f"emits of rule {rule_id!r}",
                           allow_empty=True)
        self.writes = names(getattr(rule, "writes", None), f"writes of rule {rule_id!r}",
                            allow_empty=True)
        derives = getattr(rule, "derives", None)
        if derives is not None and type(derives) is not bool:
            raise EngineConfigurationError(
                f"derives of rule {rule_id!r} must be True, False or None"
            )
        self.derives = derives
        self.checked = (self.emits is not None or self.writes is not None
                        or derives is not None)
        self.rank = (-priority, index)
        self.leaves = list(leaves(condition))

    def in_scope(self, signal: Signal, fact: Fact | None) -> bool:
        if self.on is not None and (fact is None or fact.fact_type not in self.on):
            return False
        if self.on_signal is not None and signal.signal_type not in self.on_signal:
            return False
        return True

    def describe(self) -> list[Any]:
        cls = type(self.rule)
        kind = "sinmonto.Rule" if cls is Rule else f"{cls.__module__}.{cls.__qualname__}"
        return [
            kind,
            self.rule_id,
            -self.rank[0],
            _sorted(self.on),
            _sorted(self.on_signal),
            _condition_struct(self.condition),
            _sorted(self.emits),
            _sorted(self.writes),
            self.derives,
        ]


def _sorted(values: Iterable[str] | None) -> list[str] | None:
    return None if values is None else sorted(values)


def _condition_struct(condition: Any) -> Any:
    if condition is None:
        return None
    if isinstance(condition, FieldCondition):
        return ["field", condition.field_name, condition.operator, condition.reference]
    return [condition.kind, [_condition_struct(c) for c in condition.children]]


class _Entry:
    """Contexte de travail d'une entité pendant une cascade."""

    __slots__ = ("base_version", "values", "causality", "timestamp")

    def __init__(self, base: FrozenContext | None) -> None:
        self.base_version = base.version if base is not None else 0
        self.values = base.values if base is not None else EMPTY_MAP
        self.causality = base.causality if base is not None else ()
        self.timestamp = base.timestamp if base is not None else None


def _changed_keys(before: Mapping[Any, Any], after: Mapping[Any, Any]) -> list[Any]:
    changed = [k for k in before if k not in after]
    for k, v in after.items():
        if k not in before or codec._encode_frozen(before[k]) != codec._encode_frozen(v):
            changed.append(k)
    return changed


_TRACE_KINDS = frozenset({"field", "and", "or", "not", "none"})


def _checked_trace(rule_id: str, tree: ConditionTrace) -> ConditionTrace:
    """The condition trace of a custom Evaluable, checked node by node and
    rebuilt with frozen values: like the trace of a built-in Rule, it holds
    only ConditionTrace nodes (at most MAX_CONDITION_DEPTH levels) of a known
    kind, with str texts, Truth values and values of the universe."""

    def check(node: Any, depth: int) -> ConditionTrace:
        where = f"rule {rule_id!r}: condition trace"
        if not isinstance(node, ConditionTrace):
            raise InvalidEffectError(
                f"{where}: a node is a {type(node).__name__}, not a ConditionTrace")
        if depth > MAX_CONDITION_DEPTH:
            raise InvalidEffectError(
                f"{where}: more than {MAX_CONDITION_DEPTH} levels")
        if type(node.kind) is not str or node.kind not in _TRACE_KINDS:
            raise InvalidEffectError(
                f"{where}: kind must be one of {', '.join(sorted(_TRACE_KINDS))}; "
                f"got {node.kind!r}")
        if type(node.description) is not str:
            raise InvalidEffectError(f"{where}: description must be a str")
        if not isinstance(node.truth, Truth):
            raise InvalidEffectError(f"{where}: truth must be a Truth")
        if node.detail is not None and type(node.detail) is not str:
            raise InvalidEffectError(f"{where}: detail must be a str or None")
        if not isinstance(node.children, tuple):
            raise InvalidEffectError(f"{where}: children must be a tuple")
        try:
            value = freeze(node.actual_value, f"{where} actual_value")
        except (TypeError, ValueError) as exc:
            raise InvalidEffectError(str(exc)) from None
        children = tuple(check(child, depth + 1) for child in node.children)
        return ConditionTrace(node.kind, node.description, node.truth, value,
                              children, node.detail)

    return check(tree, 1)


class DecisionEngine:
    """Explainable, deterministic rule engine.

    Register rules with add_rule() (or the @rule decorator), call compile()
    once, then evaluate() signals. clock defaults to ManualClock(), the stores
    to the in-memory implementations, config to EngineConfig(). schemas is an
    optional list of FactSchema, at most one per fact type.
    """

    def __init__(
        self,
        clock: Clock | None = None,
        fact_store: FactStore | None = None,
        context_store: ContextStore | None = None,
        *,
        config: EngineConfig | None = None,
        schemas: Iterable[FactSchema] | None = None,
    ) -> None:
        self._clock: Clock = clock if clock is not None else ManualClock()
        self._fact_store: FactStore = fact_store if fact_store is not None else InMemoryFactStore()
        self._context_store: ContextStore = (
            context_store if context_store is not None else InMemoryContextStore()
        )
        if config is None:
            config = EngineConfig()
        elif not isinstance(config, EngineConfig):
            raise EngineConfigurationError(
                f"config must be an EngineConfig; got {type(config).__name__}"
            )
        self._config = config
        self._schemas: dict[str, FactSchema] = {}
        for schema in schemas or ():
            if not isinstance(schema, FactSchema):
                raise EngineConfigurationError(
                    f"schemas must contain FactSchema objects; got {type(schema).__name__}"
                )
            if schema.fact_type in self._schemas:
                raise EngineConfigurationError(
                    f"two schemas for fact type {schema.fact_type!r}"
                )
            self._schemas[schema.fact_type] = schema
        self._infos: dict[str, _Info] = {}
        self._rules: dict[str, Any] = {}
        self._compiled = False
        self._index = AlphaIndex()
        self._scoped: dict[str, AlphaIndex] = {}
        self._ordered: list[_Info] = []
        self._position: dict[str, int] = {}
        self._analysis: dict[str, frozenset[Truth]] = {}
        self._fingerprint = ""
        self._trace_hash: Any = None
        self._lock = threading.RLock()

    # --- configuration ---------------------------------------------------

    @property
    def config(self) -> EngineConfig:
        return self._config

    @property
    def schemas(self) -> Mapping[str, FactSchema]:
        """The schemas by fact type (read-only)."""
        return MappingProxyType(self._schemas)

    @property
    def rules(self) -> Mapping[str, Any]:
        """The registered rules by rule_id, in registration order (read-only)."""
        return MappingProxyType(self._rules)

    @property
    def fingerprint(self) -> str:
        """SHA-256 of the declarative part of the engine (rules in order,
        scopes, conditions, declarations, schemas, configuration); set by
        compile(). Rule actions are code and are identified by their rule_id."""
        self._ensure_compiled("fingerprint")
        return self._fingerprint

    def add_rule(self, rule: Any) -> None:
        with self._lock:
            if self._compiled:
                raise EngineAlreadyCompiledError("Cannot add a rule after compile().")
            info = _Info(rule, len(self._infos))
            if info.rule_id in self._infos:
                raise DuplicateRuleError(f"rule_id already registered: {info.rule_id}")
            self._infos[info.rule_id] = info
            self._rules[info.rule_id] = rule

    def compile(self) -> None:
        """Check every rule against the schemas, build the index and the
        analysis, and lock the configuration."""
        with self._lock:
            if self._compiled:
                raise EngineAlreadyCompiledError(
                    "compile() has already been called on this engine."
                )
            analysis: dict[str, frozenset[Truth]] = {}
            # Rules without `on` in one index; a rule with `on` in the index
            # of each of its fact types, so that the candidates of a fact are
            # looked up among the rules of its scope only.
            index = AlphaIndex()
            scoped: dict[str, AlphaIndex] = {}
            for info in self._infos.values():
                covered = self._covering_schemas(info)
                if covered is not None:
                    check_rule(info.rule_id, info.leaves, covered)
                states = {leaf.field_name: field_states(leaf.field_name, covered)
                          for leaf in info.leaves}
                analysis[info.rule_id] = condition_truths(info.condition, info.leaves, states)
                if info.on is None:
                    index.index_rule(info.rule_id, info.condition)
                else:
                    for fact_type in sorted(info.on):
                        scoped.setdefault(fact_type, AlphaIndex()).index_rule(
                            info.rule_id, info.condition)
            ordered = sorted(self._infos.values(), key=lambda info: info.rank)
            description = [
                "sinmonto-engine", 1,
                [self._config.rule_error_policy, self._config.max_derived_depth],
                [self._schemas[t].describe() for t in sorted(self._schemas)],
                [info.describe() for info in self._infos.values()],
            ]
            self._fingerprint = hashlib.sha256(
                codec._encode_frozen(description).encode("ascii")
            ).hexdigest()
            self._analysis = analysis
            # Préfixe du nom du trace_id (voir _trace_id), haché une fois.
            self._trace_hash = hashlib.sha1(
                _TRACE_NAMESPACE.bytes
                + ("[" + _json_str(self._fingerprint) + ",").encode("ascii"),
                usedforsecurity=False,
            )
            self._index = index
            self._scoped = scoped
            self._ordered = ordered
            self._position = {info.rule_id: i for i, info in enumerate(ordered)}
            self._compiled = True

    def analysis(self) -> Mapping[str, frozenset[Truth]]:
        """For each rule, the truth values its condition can take on valid
        facts of its scope. Sound: a value the condition can take is always
        listed (a listed value may be impossible because of correlations
        between values)."""
        self._ensure_compiled("analysis()")
        return MappingProxyType(dict(self._analysis))

    def _covering_schemas(self, info: _Info) -> list[FactSchema] | None:
        if info.on is None:
            return None
        schemas = [self._schemas.get(t) for t in sorted(info.on)]
        if any(s is None for s in schemas):
            return None
        return schemas  # type: ignore[return-value]

    # --- évaluation --------------------------------------------------------

    def evaluate(self, signal: Signal) -> Decision:
        """Evaluate a signal and its cascade of derived signals; return the
        Decision. The contexts of the cascade are saved in one atomic
        save_all() at the end."""
        with self._lock:
            return self._evaluate(signal)

    def _evaluate(self, signal: Signal) -> Decision:
        self._ensure_compiled("evaluate()")
        if not isinstance(signal, Signal):
            raise TypeError(f"evaluate() expects a Signal; got {type(signal).__name__}")
        if signal.fact is not None:
            schema = self._schemas.get(signal.fact.fact_type)
            if schema is not None:
                schema.validate(signal.fact.payload)

        policy = self._config.rule_error_policy
        max_depth = self._config.max_derived_depth
        queue: deque[tuple[Signal, int, tuple[uuid.UUID, ...], uuid.UUID | None]] = deque(
            [(signal, 0, (), None)]
        )
        working: dict[str, _Entry] = {}
        effects: list[Effect] = []
        rule_traces: list[RuleTrace] = []
        unknown: list[RuleTrace] = []
        order: list[str] = []
        hops: list[tuple[uuid.UUID, str, int, uuid.UUID | None, str]] = []
        has_errors = False

        while queue:
            sig, depth, parent_causality, parent_id = queue.popleft()
            hops.append((sig.signal_id, sig.entity_id, depth, parent_id, "evaluated"))
            fact = sig.fact
            if fact is not None:
                self._fact_store.append(fact)
            own = (fact.fact_id, *fact.causality) if fact is not None else (sig.signal_id,)
            causality = own + parent_causality
            entity_id = sig.entity_id
            entry = working.get(entity_id)
            if entry is None:
                entry = _Entry(self._load(entity_id))
                working[entity_id] = entry
            ctx = EvaluationContext(entity_id, entry.base_version, thaw(entry.values))
            snapshot = entry.values
            where = f"context of entity {entity_id!r}"

            for info in self._candidates(sig, fact):
                order.append(info.rule_id)
                try:
                    result = info.rule.evaluate(ctx, fact)
                    # A built-in Rule builds a valid result by construction;
                    # any other Evaluable is checked.
                    truth = (result.truth if type(info.rule) is Rule
                             else self._check_result(info, result))
                    if truth is Truth.TRUE:
                        for key, value in result.context_delta.items():
                            ctx.set(key, value)
                        after = freeze(ctx._values, where)
                        if info.checked or result.derived_signals:
                            self._check_declarations(info, result, snapshot, after)
                        snapshot = after
                    elif type(info.rule) is not Rule:
                        ctx._values = thaw(snapshot)
                except Exception as exc:
                    ctx._values = thaw(snapshot)
                    if policy == "fail_loud":
                        raise RuleEvaluationError(info.rule_id, exc, sig.signal_id) from exc
                    has_errors = True
                    rule_traces.append(RuleTrace(
                        info.rule_id, "error", None, depth, entity_id, sig.signal_id,
                        f"{type(exc).__name__}: {exc}",
                    ))
                    if policy == "fail_fast":
                        break
                    continue

                tree = result.condition_trace
                if tree is None:
                    tree = _NO_CONDITION if truth is Truth.TRUE else ConditionTrace(
                        "none", "(no condition trace)", truth)
                outcome = ("matched" if truth is Truth.TRUE else
                           "not_matched" if truth is Truth.FALSE else "unknown")
                trace = RuleTrace(info.rule_id, outcome, tree, depth, entity_id, sig.signal_id)
                rule_traces.append(trace)
                if truth is Truth.UNKNOWN:
                    unknown.append(trace)
                if truth is not Truth.TRUE:
                    continue
                effects.extend(result.effects)
                for derived in result.derived_signals:
                    child_depth = depth + 1
                    if child_depth > max_depth:
                        if policy == "fail_loud":
                            raise MaxDerivedDepthExceededError(
                                signal_id=derived.signal_id, depth=child_depth,
                                max_depth=max_depth,
                            )
                        has_errors = True
                        hops.append((derived.signal_id, derived.entity_id, child_depth,
                                     sig.signal_id, "dropped"))
                        continue
                    queue.append((derived, child_depth, causality, sig.signal_id))

            now = self._clock.now()
            if type(now) is not Decimal or not now.is_finite():
                raise ClockError(
                    "Clock.now() must return a finite Decimal; "
                    f"got {now!r} ({type(now).__name__})"
                )
            if entry.timestamp is not None and now < entry.timestamp:
                raise ClockError(
                    f"non-monotonic clock for entity {entity_id!r}: now() = {now}, "
                    f"earlier than its last known context ({entry.timestamp})"
                )
            entry.values = snapshot
            entry.causality = causality
            entry.timestamp = now

        contexts = [
            FrozenContext(
                entity_id=eid,
                version=entry.base_version + 1,
                values=entry.values,
                causality=entry.causality,
                timestamp=entry.timestamp,
            )
            for eid, entry in working.items()
        ]
        self._context_store.save_all(contexts)
        versions = _FrozenMap((c.entity_id, c.version) for c in contexts)
        hop_traces = tuple(
            HopTrace(sid, eid, d, pid, status,
                     versions.get(eid) if status == "evaluated" else None)
            for sid, eid, d, pid, status in hops
        )
        root_version = versions[signal.entity_id]
        trace_id = self._trace_id(signal.signal_id, versions)
        trace = DecisionTrace(
            trace_id=trace_id,
            signal_id=signal.signal_id,
            entity_id=signal.entity_id,
            rule_traces=tuple(rule_traces),
            hops=hop_traces,
            context_version=root_version,
            evaluation_order=tuple(order),
        )
        return Decision(
            signal_id=signal.signal_id,
            entity_id=signal.entity_id,
            effects=tuple(effects),
            trace=trace,
            context_version=root_version,
            context_versions=versions,
            has_errors=has_errors,
            has_unknowns=bool(unknown),
            unknown_rules=tuple(unknown),
        )

    def _trace_id(self, signal_id: uuid.UUID, versions: Mapping[str, int]) -> uuid.UUID:
        """uuid5(_TRACE_NAMESPACE, text), where text is the format-1 encoding
        of [fingerprint, str(signal_id), [[entity, version], ...]] with the
        entities sorted. The constant prefix of the hashed bytes is hashed
        once at compile(); the rest is written with the JSON string encoder
        that format 1 uses, so the text is the same."""
        rest = (
            _json_str(str(signal_id)) + ",["
            + ",".join("[" + _json_str(eid) + "," + str(versions[eid]) + "]"
                       for eid in sorted(versions))
            + "]]"
        )
        h = self._trace_hash.copy()
        h.update(rest.encode("ascii"))
        return uuid.UUID(bytes=h.digest()[:16], version=5)

    def _load(self, entity_id: str) -> FrozenContext | None:
        """The saved context of an entity, checked: a store that returns
        anything but None or a FrozenContext of that entity is corrupt."""
        base = self._context_store.get_latest(entity_id)
        if base is None:
            return None
        if not isinstance(base, FrozenContext):
            raise ContextCorruptionError(
                f"get_latest({entity_id!r}) returned {type(base).__name__}, "
                "not a FrozenContext or None"
            )
        if base.entity_id != entity_id:
            raise ContextCorruptionError(
                f"get_latest({entity_id!r}) returned the context of entity "
                f"{base.entity_id!r}"
            )
        return base

    def _candidates(self, signal: Signal, fact: Fact | None) -> list[_Info]:
        """The candidate rules of the scope, by priority then registration."""
        ids = self._index.match(fact)
        if fact is not None:
            scoped = self._scoped.get(fact.fact_type)
            if scoped is not None:
                ids |= scoped.match(fact)
        ordered = self._ordered
        position = self._position
        return [info for info in map(ordered.__getitem__, sorted(map(position.__getitem__, ids)))
                if info.in_scope(signal, fact)]

    def _check_result(self, info: _Info, result: Any) -> Truth:
        if not isinstance(result, EvaluationResult):
            raise InvalidEffectError(
                f"rule {info.rule_id!r}: evaluate() must return an EvaluationResult; "
                f"got {type(result).__name__}"
            )
        truth = result.truth
        if not isinstance(truth, Truth):
            raise InvalidEffectError(
                f"rule {info.rule_id!r}: EvaluationResult.truth must be a Truth; "
                f"got {type(truth).__name__}"
            )
        tree = result.condition_trace
        if tree is not None:
            if not isinstance(tree, ConditionTrace):
                raise InvalidEffectError(
                    f"rule {info.rule_id!r}: condition_trace must be a ConditionTrace "
                    f"or None; got {type(tree).__name__}"
                )
            if tree.truth is not truth:
                raise InvalidEffectError(
                    f"rule {info.rule_id!r}: the condition trace says {tree.truth.value} "
                    f"but the result says {truth.value}"
                )
            result.condition_trace = _checked_trace(info.rule_id, tree)
        if truth is not Truth.TRUE:
            if result.effects or result.derived_signals or result.context_delta:
                raise InvalidEffectError(
                    f"rule {info.rule_id!r} produced effects, derived signals or a "
                    f"context delta while its condition is {truth.value}"
                )
        else:
            for effect in result.effects:
                if not isinstance(effect, Effect):
                    raise InvalidEffectError(
                        f"rule {info.rule_id!r} produced a non-Effect: {type(effect).__name__}"
                    )
            for derived in result.derived_signals:
                if not isinstance(derived, Signal):
                    raise InvalidEffectError(
                        f"rule {info.rule_id!r} derived a non-Signal: {type(derived).__name__}"
                    )
            if not isinstance(result.context_delta, Mapping):
                raise InvalidEffectError(
                    f"rule {info.rule_id!r}: context_delta must be a mapping"
                )
        return truth

    def _check_declarations(self, info: _Info, result: EvaluationResult,
                            before: Mapping[Any, Any], after: Mapping[Any, Any]) -> None:
        rid = info.rule_id
        if info.emits is not None:
            for effect in result.effects:
                if effect.effect_type not in info.emits:
                    raise InvalidEffectError(
                        f"rule {rid!r} produced an effect of type {effect.effect_type!r}, "
                        f"outside its declaration emits={sorted(info.emits)}"
                    )
        if info.derives is False and result.derived_signals:
            raise InvalidEffectError(
                f"rule {rid!r} derived a signal, but declares derives=False"
            )
        if info.writes is not None:
            outside = [k for k in _changed_keys(before, after) if k not in info.writes]
            if outside:
                raise InvalidEffectError(
                    f"rule {rid!r} wrote context key(s) {outside!r}, outside its "
                    f"declaration writes={sorted(info.writes)}"
                )
        for derived in result.derived_signals:
            if derived.fact is not None:
                schema = self._schemas.get(derived.fact.fact_type)
                if schema is not None:
                    schema.validate(derived.fact.payload)

    def _ensure_compiled(self, what: str) -> None:
        if not self._compiled:
            raise EngineNotCompiledError(f"{what} called before compile().")
