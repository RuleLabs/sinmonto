"""Hiérarchie d'exceptions du moteur.

Racine du graphe de dépendances internes — ce module n'importe rien d'autre
de sinmonto, pour que tous les autres modules puissent l'importer sans
jamais créer de cycle.
"""

from __future__ import annotations

from uuid import UUID


class EngineError(Exception):
    """Base class of all engine exceptions."""


class EngineConfigurationError(EngineError):
    """Errors detected by compile() or add_rule(): always raised (fail loud)."""


class EngineNotCompiledError(EngineConfigurationError):
    """Attempt to evaluate before compile() was called."""


class EngineAlreadyCompiledError(EngineConfigurationError):
    """Attempt to change the configuration after compile()."""


class DuplicateRuleError(EngineConfigurationError):
    """A rule with this rule_id is already registered."""


class InvalidConditionError(EngineConfigurationError):
    """Invalid condition, detected when it is built or when its rule is registered."""


class InvalidEffectError(EngineConfigurationError):
    """Malformed effect or action result.

    Raised during evaluate() when an action returns an unrecognized type
    (neither None, Effect, Signal, dict, nor a list/tuple of these), or when
    a rule produces what its declaration excludes (an effect type outside
    ``emits``, a context key outside ``writes``, a derived signal with
    ``derives=False``, a derived fact that violates its schema). The engine
    handles it like any other rule exception, according to rule_error_policy
    (see EngineRuntimeError and RuleEvaluationError).
    """


class EngineRuntimeError(EngineError):
    """Errors during evaluate(). Rule errors follow rule_error_policy;
    StaleContextError, ClockError and FactSchemaError do not: they always
    reach the caller, and nothing is saved."""


class RuleEvaluationError(EngineRuntimeError):
    """Wraps an exception raised inside a rule's evaluate()."""

    def __init__(self, rule_id: str, original: Exception, signal_id: UUID) -> None:
        self.rule_id = rule_id
        self.signal_id = signal_id
        super().__init__(f"Rule '{rule_id}' crashed on signal {signal_id}: {original}")
        self.__cause__ = original


class ContextCorruptionError(EngineRuntimeError):
    """The context store returned an inconsistent context: get_latest()
    gave something other than None or a FrozenContext of the requested
    entity. Raised whatever rule_error_policy is; nothing is saved."""


class MaxDerivedDepthExceededError(EngineRuntimeError):
    """A derived signal would exceed max_derived_depth (rule_error_policy="fail_loud" only).

    Under rule_error_policy="continue" or "fail_fast", this is never raised:
    the derived signal is dropped, traced explicitly in DecisionTrace.hops
    with the status "dropped", and Decision.has_errors becomes True, the same
    way a failing rule is handled. Only "fail_loud" raises this exception to
    the caller, as with RuleEvaluationError; nothing is saved then.
    """

    def __init__(self, signal_id: UUID, depth: int, max_depth: int) -> None:
        self.signal_id = signal_id
        self.depth = depth
        self.max_depth = max_depth
        super().__init__(
            f"Derived signal {signal_id} at hop {depth} exceeds "
            f"max_derived_depth={max_depth}"
        )


class StaleContextError(EngineRuntimeError):
    """save_all() of a FrozenContext whose version is not strictly greater
    than the stored one: a concurrent update happened.

    Raised by the store, outside the rule loop: it always reaches the caller
    of evaluate(), whatever rule_error_policy is. save_all() is atomic: when
    it raises, none of the contexts of the call is saved."""

    def __init__(self, entity_id: str, stored_version: int, received_version: int) -> None:
        self.entity_id = entity_id
        self.stored_version = stored_version
        self.received_version = received_version
        super().__init__(
            f"Stale context for entity {entity_id!r}: received version "
            f"{received_version} <= stored version {stored_version}"
        )


class ClockError(EngineRuntimeError):
    """Invalid or non-monotonic injected time.

    Raised by evaluate(): Clock.now() must return a finite Decimal that does
    not go back in time compared with the entity's last known context. The
    cascade is not saved at all. Like StaleContextError, it reaches the caller
    whatever rule_error_policy is.
    """


class FactSchemaError(EngineRuntimeError):
    """A fact does not follow the FactSchema declared for its fact_type.

    Raised by evaluate() for the root fact, before any rule runs: nothing is
    evaluated or saved, whatever rule_error_policy is. A derived fact that
    violates its schema is an error of the rule that produced it.
    """

    def __init__(self, fact_type: str, field: str | None, problem: str) -> None:
        self.fact_type = fact_type
        self.field = field
        self.problem = problem
        where = f"field {field!r} of " if field is not None else ""
        super().__init__(f"{where}fact type {fact_type!r}: {problem}")


class BackendError(EngineError):
    """Errors raised by persistence adapters (ContextStore, FactStore).

    Defined in the core so that the contract exists; concrete
    implementations live outside the core, in separate adapters.
    """


