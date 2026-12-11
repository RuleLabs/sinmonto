"""ConditionTrace (arbre), RuleTrace, HopTrace, DecisionTrace : explicabilité
native. Dataclasses pures."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from ._truth import Truth

OUTCOMES = ("matched", "not_matched", "unknown", "error")


@dataclass(frozen=True, slots=True)
class ConditionTrace:
    """Evaluation tree of a condition.

    kind is "field", "and", "or", "not", or "none" (rule without condition).
    truth is the Truth of this node. actual_value is the frozen value read
    from the fact (field nodes only; None when the field is missing). detail
    explains an UNKNOWN field node (missing field, values that cannot be
    compared, NaN); it is None otherwise. children holds the nodes actually
    evaluated: a child skipped by short-circuit does not appear.
    """

    kind: str
    description: str
    truth: Truth
    actual_value: Any = None
    children: tuple["ConditionTrace", ...] = ()
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class RuleTrace:
    """Evaluation of one candidate rule at one hop of the cascade.

    outcome is "matched" (condition TRUE, action run), "not_matched"
    (condition FALSE), "unknown" (condition UNKNOWN) or "error" (the rule
    raised; error holds the message and condition_tree is None).
    """

    rule_id: str
    outcome: str
    condition_tree: ConditionTrace | None
    hop: int
    entity_id: str
    trigger_signal_id: UUID
    error: str | None = None


@dataclass(frozen=True, slots=True)
class HopTrace:
    """One signal of the cascade: the root (depth 0) or a derived signal.

    status is "evaluated", or "dropped" when the signal would have exceeded
    max_derived_depth. context_version is the version written for the hop's
    entity by this evaluation (None for a dropped signal).
    """

    signal_id: UUID
    entity_id: str
    depth: int
    parent_signal_id: UUID | None
    status: str
    context_version: int | None


@dataclass(frozen=True, slots=True)
class DecisionTrace:
    """Trace of a whole evaluation.

    trace_id is deterministic: a UUID version 5 computed from the engine
    fingerprint, the root signal_id and the versions written. rule_traces and
    evaluation_order list the candidate rules in evaluation order, across all
    hops; hops lists every signal of the cascade, in processing order.
    """

    trace_id: UUID
    signal_id: UUID
    entity_id: str
    rule_traces: tuple[RuleTrace, ...]
    hops: tuple[HopTrace, ...]
    context_version: int
    evaluation_order: tuple[str, ...]
