"""Propriétés de la logique (note de conception 0.2, §1.4) vérifiées sur des
conditions et des faits aléatoires de tout l'univers des valeurs : lois de
Kleene, dualité des opérateurs, totalité (aucune exception), égalité et
ordre bien définis, indépendance de forme, et exactitude de l'index alpha
(constats 1, 2 et 4 de l'audit du 2026-12-11)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from strategies import conditions, field_conditions, hashable_values, payloads, values
from sinmonto import (
    CompositeCondition,
    DecisionEngine,
    Effect,
    Fact,
    FieldCondition,
    Rule,
    Signal,
    Truth,
)
from sinmonto._values import eq3, freeze, is_nan, order3, sort_of, typed_key

T, F, U = Truth.TRUE, Truth.FALSE, Truth.UNKNOWN


def _fact(payload: dict) -> Fact:
    return Fact(uuid.UUID(int=1), "e", "t", payload, Decimal(0))


def _v(condition, fact) -> Truth:
    return condition.evaluate(fact).truth


def _key(node):
    """Forme comparable d'une trace (NaN n'est pas égal à lui-même avec ==)."""
    from sinmonto import codec
    return (node.kind, node.description, node.truth, codec.encode(node.actual_value),
            node.detail, tuple(_key(c) for c in node.children))


def _and(*cs):
    return CompositeCondition("and", cs)


def _or(*cs):
    return CompositeCondition("or", cs)


def _not(c):
    return CompositeCondition("not", (c,))


@given(conditions, payloads)
def test_evaluation_is_total_and_trace_is_consistent(condition, payload) -> None:
    fact = _fact(payload)
    trace = condition.evaluate(fact)
    assert trace.truth in (T, F, U)
    assert _key(condition.evaluate(fact)) == _key(trace)  # déterministe

    def check(node, cond):
        if isinstance(cond, FieldCondition):
            assert node.kind == "field" and node.children == ()
            assert (node.detail is not None) == (node.truth is U)
            return
        if cond.kind == "not":
            (child,) = node.children
            check(child, cond.children[0])
            assert node.truth is ~child.truth
            return
        is_and = cond.kind == "and"
        acc = T if is_and else F
        for child_trace, child in zip(node.children, cond.children):
            check(child_trace, child)
            acc = (acc & child_trace.truth) if is_and else (acc | child_trace.truth)
        assert node.truth is acc
        stop = F if is_and else T
        evaluated = len(node.children)
        if evaluated < len(cond.children):  # court-circuit : seulement sur stop
            assert node.children[-1].truth is stop
        else:
            assert all(c.truth is not stop for c in node.children[:-1])

    check(trace, condition)


@given(conditions, conditions, conditions, payloads)
def test_kleene_laws(a, b, c, payload) -> None:
    f = _fact(payload)
    va, vb = _v(a, f), _v(b, f)
    assert _v(_and(a, b), f) is (va & vb) is _v(_and(b, a), f)
    assert _v(_or(a, b), f) is (va | vb) is _v(_or(b, a), f)
    assert _v(_not(_and(a, b)), f) is _v(_or(_not(a), _not(b)), f)
    assert _v(_not(_or(a, b)), f) is _v(_and(_not(a), _not(b)), f)
    assert _v(_not(_not(a)), f) is va
    assert _v(_and(a, _or(b, c)), f) is _v(_or(_and(a, b), _and(a, c)), f)
    assert _v(_or(a, _and(b, c)), f) is _v(_and(_or(a, b), _or(a, c)), f)
    assert _v(_and(_and(a, b), c), f) is _v(_and(a, _and(b, c)), f)
    assert _v(_or(a, _or(b, c)), f) is _v(_or(_or(a, b), c), f)
    # absorption et identités
    assert _v(_and(a, _or(a, b)), f) is va
    assert _v(_or(a, _and(a, b)), f) is va
    assert _v(_and(a, _and()), f) is va and _v(_or(a, _or()), f) is va


@given(conditions, conditions, conditions)
def test_flattening_gives_one_canonical_form(a, b, c) -> None:
    assert (a & b) & c == a & (b & c)
    assert (a | b) | c == a | (b | c)


@given(st.sampled_from(["a", "b"]), values.filter(lambda v: not is_nan(v)), payloads)
def test_ne_is_the_negation_of_eq(name, reference, payload) -> None:
    from sinmonto._values import contains_nan
    if contains_nan(freeze(reference)):
        return
    f = _fact(payload)
    eq = FieldCondition(name, "eq", reference)
    ne = FieldCondition(name, "ne", reference)
    assert _v(ne, f) is ~_v(eq, f)


@given(field_conditions(), payloads)
def test_exists_is_never_unknown_and_missing_field_is_unknown(leaf, payload) -> None:
    f = _fact(payload)
    present = leaf.field_name in payload
    truth = _v(leaf, f)
    if leaf.operator == "exists":
        assert truth is (T if present else F)
    elif not present:
        assert truth is U


@given(values, values)
def test_equality_is_symmetric_and_reflexive(x, y) -> None:
    a, b = freeze(x), freeze(y)
    assert eq3(a, b) is eq3(b, a)
    from sinmonto._values import contains_nan
    assert eq3(a, a) is (U if contains_nan(a) else T)
    if sort_of(a) != sort_of(b):
        assert eq3(a, b) is (U if is_nan(a) or is_nan(b) else F)


@given(hashable_values, hashable_values)
def test_typed_key_realizes_equality(x, y) -> None:
    a, b = freeze(x, ), freeze(y)
    same = typed_key(a) == typed_key(b)
    assert same is (eq3(a, b) is T)
    if same:
        assert hash(typed_key(a)) == hash(typed_key(b))


@given(values, values, values)
def test_order_is_a_total_preorder_within_a_sort(x, y, z) -> None:
    a, b, c = freeze(x), freeze(y), freeze(z)
    ab, ba = order3(a, b), order3(b, a)
    if ab is None:
        assert ba is None
        return
    assert ab == -ba
    assert (ab == 0) is (eq3(a, b) is T)
    bc, ac = order3(b, c), order3(a, c)
    if bc is not None and ab <= 0 and bc <= 0:
        assert ac is not None and ac <= 0


@given(st.sampled_from(["a", "b"]), values, payloads)
def test_trichotomy_for_order_comparisons(name, reference, payload) -> None:
    from sinmonto._dsl import _ORDER
    from sinmonto._values import ORDERED_SORTS
    ref = freeze(reference)
    if is_nan(ref) or sort_of(ref) not in ORDERED_SORTS:
        return
    f = _fact(payload)
    lt = _v(FieldCondition(name, "lt", ref), f)
    gt = _v(FieldCondition(name, "gt", ref), f)
    le = _v(FieldCondition(name, "le", ref), f)
    ge = _v(FieldCondition(name, "ge", ref), f)
    eq = _v(FieldCondition(name, "eq", ref), f)
    if lt is U:
        assert gt is U and le is U and ge is U
        return
    assert [lt, eq, gt].count(T) == 1
    assert le is (lt | eq) and ge is (gt | eq)
    assert le is ~gt and ge is ~lt
    assert _ORDER  # les quatre relations sont couvertes


def _brute(rules, fact, signal_type):
    """Moteur de référence : évalue toutes les règles de la portée, sans index."""
    def in_scope(r):
        if r.on is not None and (fact is None or fact.fact_type not in r.on):
            return False
        return r.on_signal is None or signal_type in r.on_signal
    scoped = [r for r in rules if in_scope(r)]
    truths = {r.rule_id: (T if r.condition is None else r.condition.evaluate(fact).truth)
              for r in scoped}
    order = [r.rule_id for r in sorted(scoped, key=lambda r: (-r.priority, rules.index(r)))]
    return ([rid for rid in order if truths[rid] is T],
            [rid for rid in order if truths[rid] is U],
            {r.rule_id for r in scoped})


_ON = st.sampled_from([None, ("t",), ("u",), ("t", "u")])
_ON_SIGNAL = st.sampled_from([None, ("s",), ("x",), ("s", "x")])


@given(st.lists(st.tuples(st.one_of(st.none(), conditions), st.integers(-2, 2), _ON, _ON_SIGNAL),
                min_size=1, max_size=6),
       payloads, st.sampled_from(["t", "u", None]), st.sampled_from(["s", "x"]))
def test_alpha_index_is_exact(specs, payload, fact_type, signal_type) -> None:
    """Les candidates d'un fait sont exactement les règles de sa portée qui
    peuvent valoir TRUE ou UNKNOWN, plus des règles qui valent FALSE ; avec
    on= et on_signal= (index par type de fait) et pour un signal sans fait."""
    rules = [Rule(f"r{i}", priority=p, condition=c, on=on, on_signal=on_signal,
                  action=lambda ctx, fact, i=i: Effect("hit", {"i": i}, f"r{i}"))
             for i, (c, p, on, on_signal) in enumerate(specs)]
    engine = DecisionEngine()
    for r in rules:
        engine.add_rule(r)
    engine.compile()
    if fact_type is None:  # signal de minuterie : aucun fait
        fact = None
        signal = Signal(uuid.uuid4(), None, signal_type, Decimal(0), entity_id="e")
    else:
        fact = Fact(uuid.uuid4(), "e", fact_type, payload, Decimal(0))
        signal = Signal(uuid.uuid4(), fact, signal_type, Decimal(0))
    decision = engine.evaluate(signal)
    fired, unknown, scoped = _brute(rules, fact, signal_type)
    assert [e.rule_id for e in decision.effects] == fired
    assert [t.rule_id for t in decision.unknown_rules] == unknown
    assert decision.has_unknowns is bool(unknown)
    # hors portée : jamais candidate ; dans la portée et non candidate : F
    candidates = set(decision.trace.evaluation_order)
    assert candidates <= scoped
    for r in rules:
        if r.rule_id in scoped and r.rule_id not in candidates:
            assert r.condition is not None and r.condition.evaluate(fact).truth is F
