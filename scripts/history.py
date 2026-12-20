"""Long price history per chain + product, for the chart in a product's detail view.

Writes docs/hist/NN.json (NN = shard 00..63, see shard()). Each file:
  {"d0": "2025-10-16", "items": {"<chain>|<code>": [[day, price, promo], ...]}}
`day` counts days from d0. An entry is written only when the chain's price changes, so a product
whose price never moved has one entry. price is null on days the chain reported but left this
product out. Days with no archive file at all are skipped (the last price carries on).

A chain's price on a day is the price most of its Plovdiv stores charged (ties -> the lower one),
the same rule the shopping list uses. promo is 1 when that price was a promo in any store.
"""
from __future__ import annotations

import datetime as dt
import gzip
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

SHARDS = 64


def shard(key: str) -> int:
    """Must match shard() in page.html."""
    h = 0
    for ch in key:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return h % SHARDS


def chain_prices(path: Path, stores: dict[str, tuple[str, str]], keep: set[str] | None):
    """{"chain|code": (price, promo)} for one archived day; also the set of chains that reported."""
    per: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    chains = set()
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        rd = csv.reader(f)
        next(rd)
        for sid, code, regular, promo in rd:
            chain = stores[sid][0]
            chains.add(chain)
            key = chain + "|" + code
            if keep is not None and key not in keep:
                continue
            per[key].append((float(promo), True) if promo else (float(regular), False))
    out = {}
    for key, vals in per.items():
        counts = Counter(p for p, _ in vals)
        price = min(counts, key=lambda p: (-counts[p], p))
        out[key] = (round(price, 2), any(pr and p == price for p, pr in vals))
    return out, chains


def build(days: list[tuple[dt.date, Path]], stores: dict[str, tuple[str, str]], keep: set[str] | None,
          out_dir: Path) -> int:
    if not days:
        return 0
    d0 = days[0][0]
    series: dict[str, list[list]] = defaultdict(list)
    for day, path in days:
        idx = (day - d0).days
        prices, chains = chain_prices(path, stores, keep)
        for key, (price, promo) in prices.items():
            s = series[key]
            if not s or s[-1][1] != price or s[-1][2] != int(promo):
                s.append([idx, price, int(promo)])
        # products the chain reported before but not today
        for key, s in series.items():
            if key not in prices and s[-1][1] is not None and key.split("|", 1)[0] in chains:
                s.append([idx, None, 0])
    shards: dict[int, dict] = defaultdict(dict)
    for key, s in series.items():
        shards[shard(key)][key] = s
    out_dir.mkdir(parents=True, exist_ok=True)
    for n in range(SHARDS):
        (out_dir / f"{n:02d}.json").write_text(json.dumps(
            {"d0": d0.isoformat(), "items": shards.get(n, {})}, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8")
    return len(series)
