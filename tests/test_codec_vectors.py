"""Vecteurs de test du codec (docs/codec-vectors.json), vérifiés dans les deux
sens : encode(valeur) donne exactement le texte, decode(texte) redonne la
valeur exacte ; chaque texte invalide est refusé par CodecError."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sinmonto import codec

_VECTORS = Path(__file__).resolve().parents[1] / "docs" / "codec-vectors.json"
_NS = {"Decimal": Decimal, "UUID": UUID, "date": date, "datetime": datetime,
       "timezone": timezone, "timedelta": timedelta, "float": float}


def _same(a, b) -> bool:
    if type(a) is not type(b):
        return False
    if type(a) is float:
        if math.isnan(a):
            return math.isnan(b)
        return a == b and math.copysign(1, a) == math.copysign(1, b)
    if type(a) is Decimal:
        return a.as_tuple() == b.as_tuple() or (a.is_nan() and str(a) == str(b))
    if type(a) is datetime:
        return a == b and a.utcoffset() == b.utcoffset()
    if type(a) is dict:
        return list(a) == list(b) and all(_same(a[k], b[k]) for k in a)
    if type(a) in (list, tuple):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _load() -> dict:
    data = json.loads(_VECTORS.read_text(encoding="ascii"))
    assert data["format"] == codec.FORMAT_VERSION == 1
    return data


def test_valid_vectors_encode_and_decode_exactly() -> None:
    data = _load()
    assert len(data["valid"]) >= 40
    for vector in data["valid"]:
        value = eval(vector["python"], dict(_NS))  # noqa: S307 (fichier du dépôt)
        assert codec.encode(value) == vector["text"], vector["name"]
        assert _same(codec.decode(vector["text"]), value), vector["name"]


def test_invalid_vectors_are_refused() -> None:
    data = _load()
    assert len(data["invalid"]) >= 20
    for vector in data["invalid"]:
        try:
            codec.decode(vector["text"])
        except codec.CodecError:
            continue
        raise AssertionError(f"texte invalide accepté : {vector['name']}")


def test_every_tag_is_covered() -> None:
    texts = " ".join(v["text"] for v in _load()["valid"])
    for tag in ("float", "decimal", "uuid", "bytes", "tuple", "dict", "set",
                "frozenset", "date", "datetime"):
        assert f'"t":"{tag}"' in texts, tag
