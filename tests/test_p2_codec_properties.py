"""Propriétés du codec canonique (format 1, docs/codec-format.md) : fidélité
exacte de l'aller-retour, forme canonique unique, refus de tout texte non
canonique, et décodage total (seule CodecError peut sortir de decode())."""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from strategies import values
from sinmonto import codec
from sinmonto._values import freeze


def typed_equal(a, b) -> bool:
    """Égalité exacte : mêmes types, même forme d'un Decimal, même signe d'un
    zéro, même NaN, même décalage UTC, même ordre des clés."""
    if type(a) is not type(b):
        return False
    if type(a) is float:
        if math.isnan(a) or math.isnan(b):
            return math.isnan(a) and math.isnan(b)
        return a == b and math.copysign(1, a) == math.copysign(1, b)
    if type(a) is Decimal:
        return a.as_tuple() == b.as_tuple()
    if type(a) is datetime:
        return a == b and a.utcoffset() == b.utcoffset() and a.isoformat() == b.isoformat()
    if type(a) is dict:
        return list(a) == list(b) and all(typed_equal(a[k], b[k]) for k in a) and all(
            typed_equal(x, y) for x, y in zip(a, b))
    if type(a) in (list, tuple):
        return len(a) == len(b) and all(typed_equal(x, y) for x, y in zip(a, b))
    if type(a) in (set, frozenset):
        return codec.encode(a) == codec.encode(b)
    return a == b


def _thawed(value):
    from sinmonto._values import thaw
    return thaw(freeze(value))


@given(values)
def test_roundtrip_is_exact(value) -> None:
    text = codec.encode(value)
    assert text.isascii()
    back = codec.decode(text)
    assert typed_equal(back, _thawed(value)), (value, back)
    assert codec.encode(back) == text


@given(st.lists(st.integers(-5, 5), max_size=6), st.randoms(use_true_random=False))
def test_sets_have_one_encoding_whatever_the_insertion_order(items, rnd) -> None:
    shuffled = list(items)
    rnd.shuffle(shuffled)
    assert codec.encode(set(items)) == codec.encode(set(shuffled))
    assert codec.encode(frozenset(items)) == codec.encode(frozenset(shuffled))


@given(values, st.data())
def test_decode_refuses_non_canonical_whitespace(value, data) -> None:
    text = codec.encode(value)
    positions = [i for i, ch in enumerate(text) if ch in ",:[]{}"]
    if not positions:
        return
    i = data.draw(st.sampled_from(positions))
    altered = text[: i + 1] + " " + text[i + 1:]
    try:
        codec.decode(altered)
    except codec.CodecError:
        return
    raise AssertionError(f"texte non canonique accepté : {altered!r}")


@given(st.text(max_size=40))
def test_decode_is_total_on_arbitrary_text(text) -> None:
    try:
        codec.decode(text)
    except codec.CodecError:
        pass


_JSONISH = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=False),
              st.text(max_size=5),
              st.sampled_from(["dict", "set", "tuple", "frozenset", "decimal", "uuid",
                               "bytes", "float", "date", "datetime", "nan", "inf"])),
    lambda inner: st.one_of(
        st.lists(inner, max_size=3),
        st.fixed_dictionaries({"t": inner, "v": inner}),
        st.dictionaries(st.sampled_from(["t", "v", "x"]), inner, max_size=3),
    ),
    max_leaves=10,
)


@given(_JSONISH)
def test_decode_is_total_on_arbitrary_json(data) -> None:
    import json
    text = json.dumps(data, separators=(",", ":"))
    try:
        value = codec.decode(text)
    except codec.CodecError:
        return
    assert codec.encode(value) == text


@given(values)
def test_encoding_does_not_depend_on_the_decimal_context_of_the_thread(value) -> None:
    # str(Decimal) suit getcontext().capitals : l'encodage passe par un
    # contexte fixe (trouvé pendant la 0.2).
    import decimal

    text = codec.encode(value)
    with decimal.localcontext() as ctx:
        ctx.capitals = 0
        ctx.prec = 1
        ctx.rounding = decimal.ROUND_FLOOR
        ctx.clear_traps()
        assert codec.encode(value) == text
        assert codec.encode(codec.decode(text)) == text
