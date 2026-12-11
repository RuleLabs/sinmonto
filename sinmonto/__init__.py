"""sinmonto: explainable, deterministic event-driven decision engine.

Pure Python, zero dependencies.

Guaranteed public surface: the 45 names listed in `__all__` below, imported
with `from sinmonto import <name>` (``codec`` is a public module:
``from sinmonto import codec``). Everything else (files prefixed with _)
is internal and may change without notice between minor versions; see
docs/core-spec.md.
"""

from ._version import __version__
from ._exceptions import (
    BackendError,
    ClockError,
    ContextCorruptionError,
    DuplicateRuleError,
    EngineAlreadyCompiledError,
    EngineConfigurationError,
    EngineError,
    EngineNotCompiledError,
    EngineRuntimeError,
    FactSchemaError,
    InvalidConditionError,
    InvalidEffectError,
    MaxDerivedDepthExceededError,
    RuleEvaluationError,
    StaleContextError,
)
from ._core import (
    Clock,
    Decision,
    Effect,
    Evaluable,
    EvaluationResult,
    Fact,
    ManualClock,
    Signal,
)
from ._context import (
    ContextStore,
    EvaluationContext,
    FactStore,
    FrozenContext,
    InMemoryContextStore,
    InMemoryFactStore,
)
from ._truth import Truth
from ._trace import ConditionTrace, DecisionTrace, HopTrace, RuleTrace
from ._dsl import CompositeCondition, Field, FieldCondition, Rule, rule
from ._schema import FactSchema
from ._engine import AlphaIndex, DecisionEngine, EngineConfig
from . import codec

__all__ = [
    "__version__",
    # Exceptions
    "EngineError",
    "EngineConfigurationError",
    "EngineNotCompiledError",
    "EngineAlreadyCompiledError",
    "DuplicateRuleError",
    "InvalidConditionError",
    "InvalidEffectError",
    "EngineRuntimeError",
    "RuleEvaluationError",
    "ContextCorruptionError",
    "ClockError",
    "MaxDerivedDepthExceededError",
    "StaleContextError",
    "FactSchemaError",
    "BackendError",
    # Core
    "Truth",
    "Clock",
    "ManualClock",
    "Fact",
    "Signal",
    "Effect",
    "Evaluable",
    "EvaluationResult",
    "Decision",
    # Context
    "EvaluationContext",
    "FrozenContext",
    "FactStore",
    "InMemoryFactStore",
    "ContextStore",
    "InMemoryContextStore",
    # Trace
    "ConditionTrace",
    "RuleTrace",
    "HopTrace",
    "DecisionTrace",
    # DSL
    "Field",
    "FieldCondition",
    "CompositeCondition",
    "Rule",
    "rule",
    "FactSchema",
    # Engine
    "AlphaIndex",
    "EngineConfig",
    "DecisionEngine",
    # Canonical encoding
    "codec",
]
