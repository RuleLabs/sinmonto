"""Description de trace mémoïsée sur FieldCondition (optimisation B4).

La description d'une FieldCondition ne dépend que de field_name, operator et
reference. Quand la référence est d'un type exact immuable, elle est mémoïsée
à la première évaluation ; sinon elle reste calculée à chaque évaluation.
Rien n'est calculé ni initialisé à la construction (la suite B4 compile
chronomètre la création des règles) : le cache est un slot hérité, hors des
champs dataclass. Ces tests vérifient que la trace observable et le contrat
dataclass (fields, asdict, repr, égalité, hash, copie, pickle) sont ceux
d'avant 0.1.0.
"""

from __future__ import annotations

import copy
import dataclasses
import pickle
import uuid
from decimal import Decimal

from sinmonto._core import Fact
from sinmonto._dsl import Field, FieldCondition, _is_immutable_reference, _stable_repr


def _fact(payload: dict) -> Fact:
    return Fact(
        fact_id=uuid.uuid4(), entity_id="user_123", fact_type="user_event",
        _payload=payload, timestamp=Decimal("1700000000.0"),
    )


_IMMUTABLE_REFERENCES = [
    0, -1, 10**30, 1.5, float("nan"), float("inf"), True, False, None,
    1 + 2j, "", "abc", "obj at 0xdeadbeef", b"", b"\x00\xff",
    Decimal("1.10"), (1, "a", (2.5, None)), frozenset({"b", "a"}),
    (frozenset({3, 1}), Decimal("2")),
]


def test_immutable_reference_description_is_memoized_and_identical() -> None:
    for reference in _IMMUTABLE_REFERENCES:
        cond = FieldCondition("amount", "eq", reference)
        assert not hasattr(cond, "_description")  # rien à la construction
        expected = f"amount eq {_stable_repr(reference)}"
        assert cond.evaluate(None).description == expected
        assert cond._description == expected, (reference, cond._description)
        assert cond.evaluate(_fact({})).description == expected
        assert cond.evaluate(_fact({"amount": reference})).description == expected


def test_in_with_set_is_memoized_in_canonical_order() -> None:
    cond = Field("tag").in_({"violet", "amber", "cyan"})
    trace = cond.evaluate(_fact({"tag": "cyan"}))
    assert trace.result is True
    assert trace.description == "tag in ('amber', 'cyan', 'violet')"
    assert cond._description == trace.description


def test_mutable_reference_is_rendered_at_each_evaluation() -> None:
    values = [1, 2]
    cond = Field("n").in_(values)  # in_ convertit en tuple : immuable
    values.append(3)
    assert cond.evaluate(None).description == "n in (1, 2)"
    assert cond._description == "n in (1, 2)"

    reference = [1, 2]
    cond = FieldCondition("n", "eq", reference)
    assert cond.evaluate(None).description == "n eq [1, 2]"
    assert cond._description is None
    reference.append(3)
    assert cond.evaluate(None).description == "n eq [1, 2, 3]"

    mapping = {"a": 1}
    cond = FieldCondition("m", "eq", mapping)
    assert cond.evaluate(None).description == "m eq {'a': 1}"
    mapping["b"] = 2
    assert cond.evaluate(None).description == "m eq {'a': 1, 'b': 2}"
    assert cond._description is None

    inner = [1]
    cond = FieldCondition("t", "eq", (inner,))
    assert cond.evaluate(None).description == "t eq ([1],)"
    inner.append(2)
    assert cond.evaluate(None).description == "t eq ([1, 2],)"
    assert cond._description is None


def test_subclasses_of_immutable_types_are_not_precomputed() -> None:
    class Label(str):
        calls = 0

        def __repr__(self) -> str:
            Label.calls += 1
            return f"Label#{Label.calls}"

    cond = FieldCondition("label", "eq", Label("x"))
    first = cond.evaluate(None).description
    second = cond.evaluate(None).description
    assert first != second  # repr utilisateur rappelé à chaque évaluation
    assert cond._description is None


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


def test_immutability_check_is_iterative() -> None:
    nested: tuple = ()
    for _ in range(20000):
        nested = (nested,)
    FieldCondition("deep", "eq", nested)  # aucune analyse à la construction
    assert _is_immutable_reference(nested) is True
    assert _is_immutable_reference((nested, [1])) is False
