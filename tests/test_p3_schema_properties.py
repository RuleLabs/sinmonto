"""Propriétés des schémas de faits (note de conception 0.2, §3.9) : l'analyse
des valeurs de vérité est sûre. Sur des schémas, des conditions et des faits
valides aléatoires, la valeur observée d'une condition est toujours annoncée
par l'analyse ; une feuille refusée à la compilation (jamais vraie, ou
jamais fausse) ne prend effectivement jamais cette valeur ; un fait produit
selon le schéma est accepté par validate()."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from hypothesis import assume, given
from hypothesis import strategies as st

from strategies import (
    FIELDS,
    conditions,
    days,
    finite_decimals,
    finite_floats,
    hashable_values,
    instants,
    small_ints,
    texts,
    values,
)
from sinmonto import (
    DecisionEngine,
    Fact,
    FactSchema,
    InvalidConditionError,
    Rule,
    Signal,
    Truth,
)
from sinmonto._dsl import leaves
from sinmonto._schema import SORTS, condition_truths, field_states, leaf_truths

_SORT_VALUES = {
    "null": st.none(),
    "bool": st.booleans(),
    "number": st.one_of(small_ints, finite_floats, finite_decimals),
    "integer": st.one_of(small_ints, small_ints.map(float), small_ints.map(Decimal),
                         st.sampled_from([Decimal("1.000"), Decimal("-0"), -0.0])),
    "text": texts,
    "bytes": st.binary(max_size=3),
    "uuid": st.uuids(),
    "day": days,
    "instant": instants,
    "sequence": st.one_of(st.lists(values, max_size=2), st.lists(values, max_size=2).map(tuple)),
    "set": st.one_of(st.sets(hashable_values, max_size=2),
                     st.frozensets(hashable_values, max_size=2)),
    "mapping": st.dictionaries(hashable_values, values, max_size=2),
    "any": values,
}
assert set(_SORT_VALUES) == set(SORTS)

sort_specs = st.lists(st.sampled_from(SORTS), min_size=1, max_size=3, unique=True)


@st.composite
def schemas(draw):
    required, optional = {}, {}
    for name in FIELDS:
        kind = draw(st.sampled_from(["required", "optional", "undeclared"]))
        if kind == "required":
            required[name] = tuple(draw(sort_specs))
        elif kind == "optional":
            optional[name] = tuple(draw(sort_specs))
    extra = draw(st.sampled_from(["forbid", "allow"]))
    return FactSchema("t", required=required, optional=optional, extra=extra)


@st.composite
def valid_payloads(draw, schema):
    payload = {}
    for name in FIELDS:
        spec = schema.field_spec(name)
        if spec is None:
            if schema.extra == "allow" and draw(st.booleans()):
                payload[name] = draw(values)
            continue
        sorts, required = spec
        if not required and draw(st.booleans()):
            continue
        sort = draw(st.sampled_from(sorts))
        payload[name] = draw(_SORT_VALUES[sort])
    return payload


@given(schemas(), conditions, st.data())
def test_analysis_is_sound(schema, condition, data) -> None:
    payload = data.draw(valid_payloads(schema))
    schema.validate(Fact(uuid.uuid4(), "e", "t", payload, Decimal(0)).payload)
    leaf_list = list(leaves(condition))
    states = {leaf.field_name: field_states(leaf.field_name, [schema]) for leaf in leaf_list}
    possible = condition_truths(condition, leaf_list, states)
    fact = Fact(uuid.uuid4(), "e", "t", payload, Decimal(0))
    assert condition.evaluate(fact).truth in possible
    for leaf in leaf_list:
        observed = leaf.evaluate(fact).truth
        allowed = set()
        for state in field_states(leaf.field_name, [schema]):
            allowed |= leaf_truths(leaf, state)
        assert observed in allowed, (leaf, payload)


@given(schemas(), conditions, st.data())
def test_compile_refusals_are_never_false_alarms(schema, condition, data) -> None:
    engine = DecisionEngine(schemas=[schema])
    engine.add_rule(Rule("r", on="t", condition=condition))
    try:
        engine.compile()
    except InvalidConditionError as exc:
        message = str(exc)
        if "is not declared" in message:
            return
        bad = [leaf for leaf in leaves(condition) if repr(leaf.description) in message]
        assume(bad)
        forbidden = Truth.TRUE if "never be true" in message else Truth.FALSE
        for _ in range(5):
            payload = data.draw(valid_payloads(schema))
            fact = Fact(uuid.uuid4(), "e", "t", payload, Decimal(0))
            assert bad[0].evaluate(fact).truth is not forbidden
        return
    payload = data.draw(valid_payloads(schema))
    fact = Fact(uuid.uuid4(), "e", "t", payload, Decimal(0))
    decision = engine.evaluate(Signal(uuid.uuid4(), fact, "s", Decimal(0)))
    if decision.trace.rule_traces:
        (trace,) = decision.trace.rule_traces
        truth = {"matched": Truth.TRUE, "not_matched": Truth.FALSE,
                 "unknown": Truth.UNKNOWN}[trace.outcome]
    else:  # non candidate : l'index l'a écartée parce qu'elle vaut F
        truth = condition.evaluate(fact).truth
        assert truth is Truth.FALSE
    assert truth in engine.analysis()["r"]


@given(schemas(), st.data())
def test_values_of_the_right_sort_are_accepted(schema, data) -> None:
    payload = data.draw(valid_payloads(schema))
    schema.validate(Fact(uuid.uuid4(), "e", "t", payload, Decimal(0)).payload)


def test_sort_examples() -> None:
    schema = FactSchema("t", required={"d": "day", "i": "instant", "n": "integer"})
    from datetime import timezone
    ok = {"d": date(2026, 1, 1), "i": datetime(2026, 1, 1, tzinfo=timezone.utc), "n": 2.0}
    schema.validate(Fact(uuid.uuid4(), "e", "t", ok, Decimal(0)).payload)
    for bad in ({**ok, "d": ok["i"]}, {**ok, "i": ok["d"]}, {**ok, "n": 2.5},
                {**ok, "n": True}, {**ok, "n": float("inf")}):
        try:
            schema.validate(Fact(uuid.uuid4(), "e", "t", bad, Decimal(0)).payload)
        except Exception as exc:  # noqa: BLE001
            assert type(exc).__name__ == "FactSchemaError"
        else:
            raise AssertionError(f"accepté à tort : {bad}")
