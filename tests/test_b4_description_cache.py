"""Description de trace mémoïsée sur FieldCondition (optimisation B4).

La description d'une FieldCondition ne dépend que de field_name, operator et
reference. Depuis 0.2, la référence est validée et gelée à la construction
(univers de valeurs fermé) : la description est donc toujours mémoïsée à la
première évaluation, et une mutation de l'objet d'origine après la
construction ne change plus rien. Rien n'est calculé à la construction : le
cache est un slot hérité, hors des champs dataclass. Ces tests vérifient la
trace observable et le contrat dataclass (fields, asdict, repr, égalité,
hash, copie, pickle).
"""

from __future__ import annotations

import copy
import dataclasses
import pickle
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sinmonto._core import Fact
from sinmonto._dsl import Field, FieldCondition
from sinmonto._exceptions import InvalidConditionError
from sinmonto._truth import Truth
from sinmonto._values import freeze, stable_repr


def _fact(payload: dict) -> Fact:
    return Fact(
        fact_id=uuid.uuid4(), entity_id="user_123", fact_type="user_event",
        _payload=payload, timestamp=Decimal("1700000000.0"),
    )


_REFERENCES = [
    0, -1, 10**30, 1.5, float("inf"), True, False, None,
    "", "abc", "obj at 0xdeadbeef", b"", b"\x00\xff",
    Decimal("1.10"), (1, "a", (2.5, None)), frozenset({"b", "a"}),
    (frozenset({3, 1}), Decimal("2")), [1, [2]], {"k": [1]}, {3, 1},
    uuid.UUID(int=7), date(2026, 12, 11),
    datetime(2026, 12, 11, 10, 30, tzinfo=timezone(timedelta(hours=1))),
]


def test_reference_description_is_memoized_and_identical() -> None:
    for reference in _REFERENCES:
        cond = FieldCondition("amount", "eq", reference)
        assert not hasattr(cond, "_description")  # rien à la construction
        expected = f"amount eq {stable_repr(freeze(reference))}"
        assert cond.evaluate(None).description == expected
        assert cond._description == expected, (reference, cond._description)
        assert cond.evaluate(_fact({})).description == expected
        assert cond.evaluate(_fact({"amount": reference})).description == expected


def test_in_with_set_is_memoized_in_canonical_order() -> None:
    cond = Field("tag").in_({"violet", "amber", "cyan"})
    trace = cond.evaluate(_fact({"tag": "cyan"}))
    assert trace.truth is Truth.TRUE
    assert trace.description == "tag in ('amber', 'cyan', 'violet')"
    assert cond._description == trace.description


def test_mutable_reference_is_copied_at_construction() -> None:
    values = [1, 2]
    cond = Field("n").in_(values)
    values.append(3)
    assert cond.evaluate(None).description == "n in (1, 2)"
    assert cond._description == "n in (1, 2)"

    reference = [1, 2]
    cond = FieldCondition("n", "eq", reference)
    reference.append(3)
    assert cond.evaluate(None).description == "n eq [1, 2]"
    assert cond.evaluate(_fact({"n": [1, 2]})).truth is Truth.TRUE

    mapping = {"b": 2, "a": 1}
    cond = FieldCondition("m", "eq", mapping)
    mapping["c"] = 3
    assert cond.evaluate(None).description == "m eq {'a': 1, 'b': 2}"

    inner = [1]
    cond = FieldCondition("t", "eq", (inner,))
    inner.append(2)
    assert cond.evaluate(None).description == "t eq ([1],)"
    try:
        cond.reference[0].append(3)
    except TypeError:
        pass
    else:
        raise AssertionError("la référence gelée doit refuser la mutation")


def test_subclasses_and_unsupported_references_are_refused() -> None:
    class Label(str):
        def __repr__(self) -> str:
            return "Label#1"

    for bad in (Label("x"), 1 + 2j, object(), bytearray(b"x"), float("nan"),
                [Decimal("NaN")], datetime(2026, 1, 1)):
        try:
            FieldCondition("label", "eq", bad)
        except InvalidConditionError:
            pass
        else:
            raise AssertionError(f"référence acceptée à tort : {bad!r}")


def test_repr_equality_and_hash_are_unchanged() -> None:
    a = FieldCondition("age", "ge", 18)
    b = FieldCondition("age", "ge", 18)
    assert repr(a) == "FieldCondition(field_name='age', operator='ge', reference=18)"
    assert a == b and hash(a) == hash(b)
    assert a != FieldCondition("age", "ge", 19)
    a.evaluate(None)  # le cache rempli ne change ni égalité, ni hash, ni repr
    assert a == b and hash(a) == hash(b)
    assert repr(a) == "FieldCondition(field_name='age', operator='ge', reference=18)"
    lazy = FieldCondition("tags", "eq", ["x"])
    assert lazy == FieldCondition("tags", "eq", ["x"])
    field_names = [f.name for f in dataclasses.fields(FieldCondition)]
    assert field_names == ["field_name", "operator", "reference"]
    assert dataclasses.asdict(a) == {
        "field_name": "age", "operator": "ge", "reference": 18,
    }
    assert not hasattr(a, "__dict__")
    # Les alias d'opérateurs sont normalisés : une seule forme par condition.
    assert FieldCondition("age", "gte", 18) == a


def test_copy_pickle_and_replace_keep_description_consistent() -> None:
    cond = FieldCondition("amount", "gt", Decimal("10.5"))
    cond.evaluate(None)
    for clone in (copy.copy(cond), copy.deepcopy(cond), pickle.loads(pickle.dumps(cond))):
        assert clone == cond and hash(clone) == hash(cond)
        assert not hasattr(clone, "_description")  # le cache ne voyage pas
        assert clone.evaluate(None).description == "amount gt Decimal('10.5')"
        assert clone._description == cond._description
    replaced = dataclasses.replace(cond, reference=3)
    assert not hasattr(replaced, "_description")
    assert replaced.evaluate(None).description == "amount gt 3"


def test_too_deep_reference_is_refused_without_recursion_error() -> None:
    nested: tuple = ()
    for _ in range(20000):
        nested = (nested,)
    try:
        FieldCondition("deep", "eq", nested)
    except InvalidConditionError as exc:
        assert "too deep" in str(exc)
    else:
        raise AssertionError("référence trop profonde acceptée")
    ok: tuple = ()
    for _ in range(99):
        ok = (ok,)
    FieldCondition("deep", "eq", ok)  # 100 niveaux : accepté
