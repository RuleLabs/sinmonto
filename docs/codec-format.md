# Sinmonto canonical encoding, format 1

*[Version française](./fr/codec-format.md)*

This document specifies, independently of the Python code, the text encoding
of the values of the Sinmonto value universe. `sinmonto.codec.encode()` and
`sinmonto.codec.decode()` implement it; `sinmonto-sqlite` stores its values
with it, `sinmonto-mcp` writes its audit log with it and `sinmonto-cli`
prints with it. An auditor, or a connector written in another language, can
check compatibility from this document and the test vectors in
[`codec-vectors.json`](./codec-vectors.json), without reading Python.

## 1. Values

The universe is closed. Leaves: null, booleans, integers (at most 2000 bits:
`-(2**2000) < n < 2**2000`), binary floating-point numbers (IEEE 754 double,
including `-0.0`, NaN and the infinities), decimal numbers (Python `Decimal`:
sign, coefficient, exponent, and the special values NaN, sNaN and the
infinities), text (a sequence of Unicode code points), bytes, UUIDs, days
(calendar dates, years 1 to 9999) and instants (date and time with a fixed
UTC offset, microsecond precision). Containers: mappings (ordered), lists,
tuples, sets and frozensets. A mapping key or a set element is a hashable
value (no mapping, list or set, except a frozenset) and is never NaN.
Containers nest at most 100 levels deep.

## 2. Grammar

The encoding of a value is one JSON text (RFC 8259):

| Value | Encoding |
|---|---|
| null | `null` |
| boolean | `true`, `false` |
| integer | JSON number without fraction or exponent, `-` for negative values, no leading zero |
| finite float | JSON number, written as described in section 3 |
| float NaN, +infinity, -infinity | `{"t":"float","v":"nan"}`, `{"t":"float","v":"inf"}`, `{"t":"float","v":"-inf"}` |
| decimal | `{"t":"decimal","v":TEXT}`, TEXT as described in section 3 |
| text | JSON string |
| bytes | `{"t":"bytes","v":BASE64}` |
| UUID | `{"t":"uuid","v":"xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"}`, lowercase hexadecimal |
| day | `{"t":"date","v":"YYYY-MM-DD"}` |
| instant | `{"t":"datetime","v":"YYYY-MM-DDTHH:MM:SS.ffffff+HH:MM"}` |
| list | JSON array of the encodings of its elements, in order |
| tuple | `{"t":"tuple","v":[...]}`, elements in order |
| mapping | `{"t":"dict","v":[[KEY,VALUE],...]}`, pairs in the order of the mapping |
| set | `{"t":"set","v":[...]}`, elements sorted as described in section 3 |
| frozenset | `{"t":"frozenset","v":[...]}`, elements sorted as described in section 3 |

A JSON object is always a tag object: exactly the two members `"t"` then
`"v"`. There is no other use of JSON objects.

## 3. Writing rules

The encoding is canonical: every value has exactly one encoding.

- **Text form**: ASCII only. No whitespace anywhere: separators are `,` and
  `:` without spaces.
- **Strings**: the characters `"` and `\` are written `\"` and `\\`; the
  control characters U+0008, U+0009, U+000A, U+000C and U+000D are written
  `\b`, `\t`, `\n`, `\f`, `\r`; every other character below U+0020 and every
  character above U+007E is written `\uxxxx` with four lowercase hexadecimal
  digits (a character above U+FFFF as its UTF-16 surrogate pair). Every other
  ASCII character, `/` included, is written as is.
- **Finite floats**: the shortest decimal digit string that reads back as
  exactly the same double (round-trip), in the format of Python's `repr`:
  positional notation with at least one digit after the point (`2.0`,
  `0.1`, `-0.0`) when the decimal exponent of the number is at least -4 and
  below 16; otherwise scientific notation, mantissa without a trailing `.0`,
  `e`, a sign and at least two exponent digits (`1e+16`, `1e-05`,
  `1.5e+300`).
- **Decimals**: the "to-scientific-string" conversion of the General Decimal
  Arithmetic specification, exponent letter in upper case (Python
  `str(Decimal)` under the default decimal context): the exact coefficient,
  sign and exponent are kept (`1.20`, `-0`, `1E+400`, `0E-7`); special values
  are `NaN`, `-NaN`, `sNaN`, `Infinity`, `-Infinity`, with any diagnostic
  digits of a NaN kept (`NaN123`).
- **Bytes**: standard Base64 (RFC 4648, section 4), with padding, without
  line breaks.
- **Days**: four-digit year, two-digit month and day.
- **Instants**: local date and time at the UTC offset of the value, always
  with six digits of microseconds, followed by the offset `+HH:MM` or
  `-HH:MM`, extended with `:SS` and then `.ffffff` only when the offset has
  seconds or microseconds; UTC is written `+00:00`, never `Z`.
- **Sets and frozensets**: elements sorted by their own encoding, compared as
  strings of ASCII characters (byte order).
- **Mappings**: pairs in the insertion order of the mapping.

## 4. Reading rules

`decode` reads a JSON text and rebuilds the value: mappings as `dict`, lists
as `list`, tuples as `tuple`, sets as `set` and frozensets as `frozenset`.
It refuses (`CodecError`, a subclass of `ValueError`):

- a text that is not JSON, or that uses the constants `NaN`, `Infinity` or
  `-Infinity`;
- a JSON object that is not a tag object, an unknown tag, or a tag whose
  `"v"` does not have the expected form;
- an integer of more than 2000 bits, or more than 100 levels of containers;
- a NaN as a set element or a mapping key, or an unhashable mapping key;
- any text that `encode` would not write identically: after decoding, the
  value is encoded again and the result must be the input text. This one
  rule refuses whitespace, a different spelling of a number, an unsorted set,
  a duplicated set element or mapping key, upper-case hexadecimal, a
  datetime written with `Z` or without microseconds, and every other
  non-canonical form.

Reading never executes code: it parses JSON and calls the constructors of the
known types.

## 5. Properties

- **Fidelity**: for every value `v` of the universe, `decode(encode(v))` is
  equal to `v` in the exact sense: same types, same exact form of a decimal
  (`Decimal("1.20")` stays `1.20`), same sign of a zero, same NaN, same UTC
  offset of an instant, same key order of a mapping. A set comes back as a
  `set` and a frozenset as a `frozenset`, whatever their content.
- **Uniqueness**: two values equal in that exact sense have the same
  encoding; `decode` accepts exactly the texts that `encode` writes.
- **Determinism**: the encoding depends neither on `PYTHONHASHSEED`, nor on
  the platform, nor on the decimal context of the thread.

Two values that the engine considers equal are not always equal in the exact
sense: `1`, `1.0` and `Decimal("1.00")` are equal for the engine and have
three encodings; `12:00+01:00` and `11:00+00:00` designate the same instant
and have two encodings.

## 6. Versioning

This document specifies format 1 (`sinmonto.codec.FORMAT_VERSION`). Format 1
extends the format of `sinmonto-sqlite` 0.1 with the `date` and `datetime`
tags: a text written by `sinmonto-sqlite` 0.1 is read unchanged. A change to
the writing or reading rules would define a new format number.

## 7. Test vectors

[`codec-vectors.json`](./codec-vectors.json) lists, under `"valid"`, values
(as Python expressions) with their exact encoding, covering every tag and
the edge cases (`-0.0`, NaN, sNaN, `Decimal("1.20")`, integers at the bound,
UTC offsets with seconds, non-text keys, set order); and under `"invalid"`,
texts that `decode` must refuse. The tests of the Core check both lists in
both directions (`tests/test_codec_vectors.py`).
