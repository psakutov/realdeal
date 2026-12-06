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
PLAIN = re.compile(rf"(?<![\d/-])(?<!\d[.,])({NUM})\s*({U})(?![a-zа-я])", re.I)
PER_KG = re.compile(r"(?:\bна|,|/|\bза)\s*(кг|kg|килограм)\b|\b(кг|kg)\.?\s*$", re.I)


def _num(s: str) -> float:
    s = s.replace(",", ".")
    if len(s) > 1 and s[0] == "0" and s[1].isdigit():  # "075Л" means 0.75 l
        s = "0." + s[1:]
    return float(s)


def _qty(num: str, unit: str) -> tuple[float, str]:
    f, u = UNITS[unit.lower()]
    v = _num(num)
    if f < 1 and v < 1:  # "0,800Г", "0.750МЛ": really kg / l
        f = 1
    return v * f, u


# Items sold by weight from a big tub or with an approximate weight ("~4кг", "кофа 8 кг",
# "насипно") are priced per kg in the КЗП data, not per tub. (Inferred from prices, a guess.)
BY_WEIGHT = re.compile(r"~\s*\d|\bкофа\b|насипн|на тегло|\bнт\b", re.I)


# Deli counter items listed with the size of the whole block ("Краве сирене 8 кг") are also priced per kg.
DELI = re.compile(r"сирене|кашкавал|салам|луканка|шунка|месо|бут|филе|пиле|пилешк|свинск|телешк|кайма|риба|пастърма|суджук|наденица|маслини", re.I)


def parse_size(name: str) -> tuple[float | None, str | None]:
    n = name.lower()
    if BY_WEIGHT.search(n):
        return 1.0, "k"
    m = MULTI.search(n)
    if m:
        f, u = UNITS[m.group(3).lower()]
        q = int(m.group(1)) * _num(m.group(2)) * f
        return (round(q, 4), u) if q > 0 else (None, None)
    # several sizes in one name ("2г.+ ... 800г" = age + weight): take the largest
    found = [_qty(m.group(1), m.group(2)) for m in PLAIN.finditer(n)]
    found = [(q, u) for q, u in found if q > 0]
    if found:
        q, u = max(found, key=lambda x: x[0])
        if u == "k" and q >= 2.5 and DELI.search(n):
            return 1.0, "k"
        return round(q, 4), u
    if PER_KG.search(n):
        return 1.0, "k"
    return None, None
