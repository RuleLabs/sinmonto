"""Stratégies Hypothesis partagées par les tests de propriétés (test_p*_*.py).

Profils : "ci" (par défaut : exemples dérandomisés, donc une CI
reproductible) et "thorough" (aléatoire, beaucoup plus d'exemples), choisi
par SINMONTO_HYPOTHESIS_PROFILE. Aucune base d'exemples n'est écrite sur
le disque.
"""

from __future__ import annotations

import math
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st

from sinmonto import CompositeCondition, FieldCondition

settings.register_profile(
    "ci", max_examples=300, derandomize=True, deadline=None, database=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
settings.register_profile(
    "thorough", max_examples=5000, deadline=None, database=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
settings.load_profile(os.environ.get("SINMONTO_HYPOTHESIS_PROFILE", "ci"))

FIELDS = ("a", "b", "c")

offsets = st.integers(min_value=-23 * 60, max_value=23 * 60).map(
    lambda minutes: timezone(timedelta(minutes=minutes)))
instants = st.datetimes(
    min_value=datetime(1900, 1, 1), max_value=datetime(2200, 1, 1), timezones=offsets)
days = st.dates(min_value=date(1, 1, 1), max_value=date(9999, 12, 31))

small_ints = st.integers(min_value=-1000, max_value=1000)
big_ints = st.integers(min_value=-(2**200), max_value=2**200)
floats = st.floats(allow_nan=True, allow_infinity=True)
finite_floats = st.floats(allow_nan=False, allow_infinity=True)
decimals = st.decimals(allow_nan=True, allow_infinity=True, places=None)
finite_decimals = st.decimals(allow_nan=False, allow_infinity=True)
# des nombres proches les uns des autres, pour que les égalités croisées
# (1, 1.0, Decimal("1.00")) arrivent souvent
near_numbers = st.sampled_from([
    0, 1, -1, 2, 0.0, -0.0, 1.0, 0.5, 0.1, 2.5, Decimal("0"), Decimal("-0"),
    Decimal("1"), Decimal("1.00"), Decimal("0.1"), Decimal("0.5"), Decimal("2.5"),
    float("inf"), float("-inf"), Decimal("Infinity"), Decimal("-Infinity"),
    float("nan"), Decimal("NaN"), Decimal("sNaN"), True, False,
])
texts = st.text(alphabet="abcxyz01é", max_size=4)


def _hashable_leaves(allow_nan: bool):
    fl = floats if allow_nan else finite_floats
    dc = decimals if allow_nan else finite_decimals
    return st.one_of(
        st.none(), st.booleans(), small_ints, big_ints, fl, dc, texts,
        st.binary(max_size=4), st.uuids(), days, instants,
        near_numbers.filter(lambda v: allow_nan or not _is_nan(v)),
    )


def _is_nan(v) -> bool:
    if isinstance(v, float):
        return math.isnan(v)
    if isinstance(v, Decimal):
        return v.is_nan()
    return False


def _frozen_set(items: frozenset):
    """Un ensemble gelé tel qu'une règle le lit dans un payload ou un contexte
    (hachable), pour qu'il apparaisse aussi comme clé ou élément d'ensemble."""
    from sinmonto._values import freeze
    return freeze(set(items))


hashable_values = st.recursive(
    _hashable_leaves(allow_nan=False),
    lambda inner: st.one_of(
        st.tuples(inner, inner),
        st.frozensets(inner, max_size=3),
        st.frozensets(inner, max_size=3).map(_frozen_set),
        st.lists(inner, max_size=3).map(tuple),
    ),
    max_leaves=6,
)

values = st.recursive(
    _hashable_leaves(allow_nan=True),
    lambda inner: st.one_of(
        st.lists(inner, max_size=3),
        st.lists(inner, max_size=3).map(tuple),
        st.dictionaries(hashable_values, inner, max_size=3),
        st.sets(hashable_values, max_size=3),
        st.frozensets(hashable_values, max_size=3),
    ),
    max_leaves=8,
)

payloads = st.dictionaries(st.sampled_from(FIELDS), values, max_size=3)

orderable_refs = st.one_of(
    small_ints, finite_floats, finite_decimals, texts, st.binary(max_size=3), days, instants,
    near_numbers.filter(lambda v: not _is_nan(v) and type(v) is not bool),
)


def _no_nan(value) -> bool:
    from sinmonto._values import contains_nan, freeze
    return not contains_nan(freeze(value))


references = values.filter(_no_nan)


@st.composite
def field_conditions(draw):
    name = draw(st.sampled_from(FIELDS))
    op = draw(st.sampled_from(["eq", "ne", "lt", "le", "gt", "ge", "in", "exists"]))
    if op == "exists":
        return FieldCondition(name, "exists")
    if op == "in":
        items = draw(st.lists(references, max_size=3))
        return FieldCondition(name, "in", items)
    if op in ("eq", "ne"):
        return FieldCondition(name, op, draw(references))
    return FieldCondition(name, op, draw(orderable_refs))


conditions = st.recursive(
    field_conditions(),
    lambda inner: st.one_of(
        st.lists(inner, max_size=3).map(lambda cs: CompositeCondition("and", tuple(cs))),
        st.lists(inner, max_size=3).map(lambda cs: CompositeCondition("or", tuple(cs))),
        inner.map(lambda c: CompositeCondition("not", (c,))),
    ),
    max_leaves=6,
)
