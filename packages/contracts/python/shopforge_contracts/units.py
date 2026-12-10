"""Length parsing and normalization.

All model values are millimetres. Input may be a number or a string such as
"5-1/2", "5 1/2", "-3/8", "12.5". Exponent notation, NaN and infinity are
rejected. Conversion is exact (1 in = 25.4 mm by definition) using Fraction,
then rounded to 1e-9 mm for storage.
"""
from __future__ import annotations

import re
from fractions import Fraction

MM_PER_UNIT: dict[str, Fraction] = {
    "mm": Fraction(1),
    "cm": Fraction(10),
    "m": Fraction(1000),
    "in": Fraction(254, 10),
}

_DECIMAL = r"\d+(?:\.\d*)?|\.\d+"
_FRACTION = r"\d+/\d+"
_PATTERN = re.compile(
    rf"^\s*(?P<sign>-)?\s*(?:(?P<whole>\d+)(?:-|\s+)(?P<mixed>{_FRACTION})|(?P<frac>{_FRACTION})|(?P<dec>{_DECIMAL}))\s*$"
)


class UnitError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def parse_magnitude(value: int | float | str) -> Fraction:
    if isinstance(value, bool):
        raise UnitError("INVALID_LENGTH", "boolean is not a length")
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            raise UnitError("INVALID_LENGTH", "non-finite length")
        return Fraction(str(value)) if isinstance(value, float) else Fraction(value)
    if not isinstance(value, str):
        raise UnitError("INVALID_LENGTH", f"unsupported value type {type(value).__name__}")
    m = _PATTERN.match(value)
    if not m:
        raise UnitError("INVALID_LENGTH", f"cannot parse length {value!r}")
    sign = -1 if m.group("sign") else 1
    if m.group("mixed"):
        num, den = m.group("mixed").split("/")
        if int(den) == 0:
            raise UnitError("INVALID_LENGTH", "zero denominator")
        mag = Fraction(int(m.group("whole"))) + Fraction(int(num), int(den))
    elif m.group("frac"):
        num, den = m.group("frac").split("/")
        if int(den) == 0:
            raise UnitError("INVALID_LENGTH", "zero denominator")
        mag = Fraction(int(num), int(den))
    else:
        mag = Fraction(m.group("dec"))
    return sign * mag


def to_mm(value: int | float | str, unit: str) -> float:
    if unit not in MM_PER_UNIT:
        raise UnitError("UNSUPPORTED_UNIT", f"unsupported unit {unit!r}")
    return round(float(parse_magnitude(value) * MM_PER_UNIT[unit]), 9)


def length_to_mm(length: dict) -> float:
    return to_mm(length["value"], length["unit"])
