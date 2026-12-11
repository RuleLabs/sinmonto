"""Truth : les trois valeurs de vérité de la logique de Kleene forte (K3).

Module feuille, sans dépendance interne. `bool()` sur une valeur lève
TypeError : aucun code ne peut rabattre l'inconnu sur vrai ou faux sans le
dire (constat 1 de l'audit mathématique du 2026-12-11).
"""

from __future__ import annotations

import enum


class Truth(enum.Enum):
    """Truth value of a condition: TRUE, FALSE or UNKNOWN (strong Kleene logic).

    UNKNOWN means that the question has no answer on the fact: the field is
    missing, the values cannot be compared, or a NaN is involved. A rule fires
    only when its condition is TRUE.

    A Truth is not a bool: ``bool(Truth.FALSE)`` raises TypeError instead of
    silently returning True. Compare with ``Truth.TRUE`` explicitly. The
    operators ``&``, ``|`` and ``~`` follow the strong Kleene tables.
    """

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"

    def __bool__(self) -> bool:
        raise TypeError(
            "a Truth has three values and is not a bool: compare it with "
            "Truth.TRUE, Truth.FALSE or Truth.UNKNOWN"
        )

    def __invert__(self) -> "Truth":
        return _NOT[self]

    def __and__(self, other: object) -> "Truth":
        if not isinstance(other, Truth):
            return NotImplemented
        if self is Truth.FALSE or other is Truth.FALSE:
            return Truth.FALSE
        if self is Truth.UNKNOWN or other is Truth.UNKNOWN:
            return Truth.UNKNOWN
        return Truth.TRUE

    def __or__(self, other: object) -> "Truth":
        if not isinstance(other, Truth):
            return NotImplemented
        if self is Truth.TRUE or other is Truth.TRUE:
            return Truth.TRUE
        if self is Truth.UNKNOWN or other is Truth.UNKNOWN:
            return Truth.UNKNOWN
        return Truth.FALSE

    @classmethod
    def of(cls, value: bool) -> "Truth":
        """Truth.TRUE for True, Truth.FALSE for False (only an exact bool)."""
        if value is True:
            return cls.TRUE
        if value is False:
            return cls.FALSE
        raise TypeError(f"Truth.of() expects a bool; got {type(value).__name__}")


_NOT = {
    Truth.TRUE: Truth.FALSE,
    Truth.FALSE: Truth.TRUE,
    Truth.UNKNOWN: Truth.UNKNOWN,
}
