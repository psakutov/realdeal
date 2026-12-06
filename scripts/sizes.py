"""Read the package size out of a product name, e.g. "Сирене краве 400 гр" -> (0.4, "k").

Units: "k" = kilogram, "l" = litre, "p" = piece. Returns (None, None) when no size is written.
"""
from __future__ import annotations

import re

UNITS = {
    "кг": (1, "k"), "kg": (1, "k"), "килограм": (1, "k"),
    "г": (0.001, "k"), "гр": (0.001, "k"), "g": (0.001, "k"), "gr": (0.001, "k"), "грама": (0.001, "k"),
    "л": (1, "l"), "l": (1, "l"), "литра": (1, "l"), "литър": (1, "l"),
    "мл": (0.001, "l"), "ml": (0.001, "l"), "cl": (0.01, "l"),
    "бр": (1, "p"), "br": (1, "p"), "pcs": (1, "p"), "броя": (1, "p"),
}
U = "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True))
NUM = r"\d+(?:[.,]\d+)?"
MULTI = re.compile(rf"(\d+)\s*[xх*]\s*({NUM})\s*({U})(?![a-zа-я])", re.I)
PLAIN = re.compile(rf"(?<!\d)(?<!\d[.,])({NUM})\s*({U})(?![a-zа-я])", re.I)
PER_KG = re.compile(r"(?:\bна|,|/|\bза)\s*(кг|kg|килограм)\b|\b(кг|kg)\.?\s*$", re.I)


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def parse_size(name: str) -> tuple[float | None, str | None]:
    n = name.lower()
    m = MULTI.search(n)
    if m:
        f, u = UNITS[m.group(3).lower()]
        q = int(m.group(1)) * _num(m.group(2)) * f
        return (round(q, 4), u) if q > 0 else (None, None)
    for m in PLAIN.finditer(n):
        f, u = UNITS[m.group(2).lower()]
        q = _num(m.group(1)) * f
        if q > 0:
            return round(q, 4), u
    if PER_KG.search(n):
        return 1.0, "k"
    return None, None
