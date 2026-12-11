"""Canonical text encoding of sinmonto values (format 1).

``encode(value)`` turns any value of the sinmonto value universe into ASCII
JSON text; ``decode(text)`` reads it back. The format is specified, with test
vectors, in ``docs/codec-format.md``. Reading never executes code: it only
runs ``json.loads`` and the constructors of the known types.

Properties:

- fidelity: ``decode(encode(v))`` equals ``v`` exactly (types, exact form of
  a ``Decimal``, sign of zero, UTC offset of a datetime, key order of a
  mapping);
- canonical form: two values that are equal in that exact sense have the same
  encoding, and ``decode`` refuses any text that ``encode`` would not write
  identically (``CodecError``).
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from ._values import (
    MAX_DEPTH,
    MAX_INT_BITS,
    _FrozenList,
    _FrozenMap,
    _FrozenSet,
    decimal_text,
    freeze,
)

__all__ = ["FORMAT_VERSION", "CodecError", "encode", "decode"]

FORMAT_VERSION = 1

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATETIME_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}[+-]\d{2}:\d{2}(:\d{2}(\.\d{6})?)?"
)


class CodecError(ValueError):
    """Text that is not a valid, canonical format-1 encoding."""


def encode(value: Any) -> str:
    """Encode a value of the universe as canonical format-1 ASCII JSON text.

    Raises TypeError for a value outside the universe and ValueError for an
    invalid value of a supported type (see ``docs/codec-format.md``).
    """
    return _dumps(_enc(freeze(value, "value")))


def decode(text: str) -> Any:
    """Decode canonical format-1 text. Mappings come back as ``dict``, lists
    as ``list``, sets as ``set``. Raises ``CodecError`` on invalid or
    non-canonical text."""
    if type(text) is not str:
        raise TypeError(f"decode() expects a str; got {type(text).__name__}")
    try:
        data = json.loads(text, parse_constant=_reject_constant)
        value = _dec(data, 0)
    except CodecError:
        raise
    except (ValueError, TypeError, KeyError, IndexError, RecursionError,
            InvalidOperation, binascii.Error, OverflowError) as exc:
        raise CodecError(f"invalid format-1 text: {exc}") from None
    try:
        canonical = encode(value)
    except (TypeError, ValueError) as exc:
        raise CodecError(f"invalid format-1 text: {exc}") from None
    if canonical != text:
        raise CodecError("format-1 text is not in canonical form")
    return value


# Same output as json.dumps(data, ensure_ascii=True, separators=(",", ":"),
# allow_nan=False), without building an encoder at each call.
_dumps = json.JSONEncoder(ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode


def _enc(v: Any) -> Any:
    t = type(v)
    if v is None or t is bool or t is str or t is int:
        return v
    if t is float:
        if math.isfinite(v):
            return v
        if v != v:
            return {"t": "float", "v": "nan"}
        return {"t": "float", "v": "inf" if v > 0 else "-inf"}
    if t is Decimal:
        return {"t": "decimal", "v": decimal_text(v)}
    if t is UUID:
        return {"t": "uuid", "v": str(v)}
    if t is bytes:
        return {"t": "bytes", "v": base64.b64encode(v).decode("ascii")}
    if t is date:
        return {"t": "date", "v": v.isoformat()}
    if t is datetime:
        return {"t": "datetime", "v": v.isoformat(timespec="microseconds")}
    if t is _FrozenMap:
        return {"t": "dict", "v": [[_enc(k), _enc(x)] for k, x in v.items()]}
    if t is _FrozenList or t is list:  # list : structures internes du moteur
        return [_enc(x) for x in v]
    if t is tuple:
        return {"t": "tuple", "v": [_enc(x) for x in v]}
    if t is _FrozenSet or t is frozenset:
        items = sorted((_enc(x) for x in v), key=_dumps)
        return {"t": "set" if t is _FrozenSet else "frozenset", "v": items}
    raise TypeError(f"cannot encode {t.__module__}.{t.__qualname__}")  # pragma: no cover


def _reject_constant(name: str) -> Any:
    raise CodecError(f"invalid format-1 text: unexpected JSON constant {name}")


def _dec(o: Any, depth: int) -> Any:
    t = type(o)
    if o is None or t is bool or t is str or t is float:
        return o
    if t is int:
        if o.bit_length() > MAX_INT_BITS:
            raise CodecError(f"invalid format-1 text: integer of more than {MAX_INT_BITS} bits")
        return o
    if depth >= MAX_DEPTH:
        raise CodecError(f"invalid format-1 text: more than {MAX_DEPTH} nested containers")
    if t is list:
        return [_dec(x, depth + 1) for x in o]
    if t is not dict or set(o) != {"t", "v"}:
        raise CodecError("invalid format-1 text: malformed tag")
    tag, v = o["t"], o["v"]
    if tag == "dict":
        result = {}
        for pair in _as_list(v):
            if type(pair) is not list or len(pair) != 2:
                raise CodecError("invalid format-1 text: malformed mapping")
            result[_dec(pair[0], depth + 1)] = _dec(pair[1], depth + 1)
        return result
    if tag == "tuple":
        return tuple(_dec(x, depth + 1) for x in _as_list(v))
    if tag == "set":
        return {_dec(x, depth + 1) for x in _as_list(v)}
    if tag == "frozenset":
        return frozenset(_dec(x, depth + 1) for x in _as_list(v))
    if tag == "decimal":
        return Decimal(_as_str(v))
    if tag == "uuid":
        return UUID(_as_str(v))
    if tag == "bytes":
        return base64.b64decode(_as_str(v), validate=True)
    if tag == "float":
        special = {"nan": math.nan, "inf": math.inf, "-inf": -math.inf}
        if v not in special:
            raise CodecError("invalid format-1 text: malformed float")
        return special[v]
    if tag == "date":
        s = _as_str(v)
        if not _DATE_RE.fullmatch(s):
            raise CodecError("invalid format-1 text: malformed date")
        return date.fromisoformat(s)
    if tag == "datetime":
        s = _as_str(v)
        if not _DATETIME_RE.fullmatch(s):
            raise CodecError("invalid format-1 text: malformed datetime")
        return datetime.fromisoformat(s)
    raise CodecError(f"invalid format-1 text: unknown tag {tag!r}")


def _as_list(v: Any) -> list:
    if type(v) is not list:
        raise CodecError("invalid format-1 text: expected a list")
    return v


def _as_str(v: Any) -> str:
    if type(v) is not str:
        raise CodecError("invalid format-1 text: expected a string")
    return v


# Pour les autres modules du cœur : encodage d'une valeur déjà gelée.
def _encode_frozen(value: Any) -> str:
    """Texte de format 1 d'une valeur déjà gelée, ou d'une structure de
    listes ordinaires construite par le moteur à partir de valeurs gelées,
    sans nouvelle validation ni borne de profondeur (la description d'un
    moteur peut dépasser les 100 niveaux que decode() accepte ; elle n'est
    jamais relue). Même texte qu'encode() pour une valeur de l'univers."""
    return _dumps(_enc(value))

