"""Score today's promos against each product's recent price history and build docs/index.html.

Labels (per chain + store + product, then summarised per chain + product):
  real   - promo price is lower than any price in the previous 30 days
  usual  - the product sold at this price or less on at least half of the previous 30 days
  fake   - it was cheaper recently, and this is not its usual price either
  new    - fewer than 7 days of history, can't judge yet
  brochure - Billa only: from its brochure, which has no price history to check against
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import history
from sizes import parse_size

ROOT = Path(__file__).resolve().parent.parent
DAILY = ROOT / "data" / "daily"
OUT = ROOT / "docs"
WINDOW = 30
MIN_HISTORY = 7
EPS = 0.005
BILLA = "Билла"


STORES: dict[str, tuple[str, str]] = {}
PRODUCTS: dict[tuple[str, str], tuple[str, str]] = {}


def load_catalog() -> None:
    root = DAILY.parent
    with open(root / "stores.csv", encoding="utf-8", newline="") as f:
        STORES.update({r["sid"]: (r["chain"], r["store"]) for r in csv.DictReader(f)})
    with gzip.open(root / "products.csv.gz", "rt", encoding="utf-8", newline="") as f:
        PRODUCTS.update({(r["chain"], r["code"]): (r["name"], r["category"]) for r in csv.DictReader(f)})


def load_day(path: Path) -> list[dict]:
    rows = []
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            chain, store = STORES[r["sid"]]
            name, cat = PRODUCTS.get((chain, r["code"]), ("?", ""))
            r.update(chain=chain, store=store, name=name, category=cat)
            rows.append(r)
    return rows


def available_days() -> list[tuple[dt.date, Path]]:
    days = []
    for p in DAILY.glob("*/*.csv.gz"):
        days.append((dt.date.fromisoformat(p.name[:10]), p))
    return sorted(days)


def effective(row: dict) -> float:
    reg = float(row["regular"])
    return float(row["promo"]) if row["promo"] else reg


def before_promo(promo: float, prior: list[float]) -> list[float]:
    """Prices from before the current promo began: drop the most recent days already at this
    price, or a promo that started yesterday counts against itself. A run covering half the
    window or more is kept, since then that price is simply the usual one."""
    run = 0
    while run < len(prior) and abs(prior[-1 - run] - promo) <= EPS:
        run += 1
    return prior[:-run] if 0 < run < len(prior) / 2 else prior


def label_for(promo: float, prior: list[float]) -> str:
    prior = before_promo(promo, prior)
    if len(prior) < MIN_HISTORY:
        return "new"
    if promo < min(prior) - EPS:
        return "real"
    at_or_below = sum(1 for p in prior if p <= promo + EPS)
    if at_or_below / len(prior) >= 0.5:
        return "usual"
    return "fake"


def latest_rows(days: list[tuple[dt.date, Path]]) -> tuple[dt.date, list[dict], dict]:
    """The newest prices: the last archived day, with today's same-day prices laid over it
    for every chain that has published them (see today.py). Returns (date, rows, freshness)."""
    arch_day, arch_path = days[-1]
    rows = load_day(arch_path)
    fresh = {c: {"day": arch_day.isoformat(), "source": "КЗП archive"} for c in {r["chain"] for r in rows}}
    today_dir = DAILY.parent / "today"
    files = sorted(today_dir.glob("*.csv.gz")) if today_dir.exists() else []
    if not files or dt.date.fromisoformat(files[-1].name[:10]) <= arch_day:
        return arch_day, rows, fresh
    tday = dt.date.fromisoformat(files[-1].name[:10])
    with gzip.open(files[-1], "rt", encoding="utf-8", newline="") as f:
        trows = list(csv.DictReader(f))
    status = {}
    sp = today_dir / "status.json"
    if sp.exists():
        status = json.loads(sp.read_text(encoding="utf-8"))
    chains = {r["chain"] for r in trows}
    rows = [r for r in rows if r["chain"] not in chains] + trows
    src = {r["chain"]: r.get("source", "") for r in trows}
    for c in chains:
        st = status.get(c, {})
        fresh[c] = {"day": tday.isoformat(), "source": st.get("source", src[c]), "time": st.get("fetched", "")}
    return tday, rows, fresh


def brochure_rows(day: dt.date, fresh: dict) -> list[dict]:
    """Billa's brochure offers valid on `day` (see billa_ocr.py), one row per Plovdiv Billa store."""
    path = DAILY.parent / "brochures" / "billa.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    stores = sorted({s for c, s in STORES.values() if c == BILLA}) or ["Billa Plovdiv"]
    rows, seen = [], set()
    for cat in data["catalogs"]:
        if (cat["from"] and cat["from"] > day.isoformat()) or (cat["to"] and cat["to"] < day.isoformat()):
            continue
        for it in cat["items"]:
            if it["name"] in seen:
                continue
            seen.add(it["name"])
            promo = it.get("old") is not None
            for st in stores:
                rows.append({"chain": BILLA, "store": st, "code": "b:" + it["name"], "name": it["name"],
                             "category": "", "regular": f'{it["old"] if promo else it["price"]:.2f}',
                             "promo": f'{it["price"]:.2f}' if promo else "", "source": "brochure",
                             "until": cat["to"] or "", "note": it.get("note", "")})
    if rows:
        fresh[BILLA] = {"day": data["fetched"][:10], "time": data["fetched"][11:16], "source": "brochure"}
    return rows


def score(days: list[tuple[dt.date, Path]], latest_day: dt.date, latest: list[dict]) -> tuple[dt.date, list[dict]]:
    start = latest_day - dt.timedelta(days=WINDOW)
    window = [(d, p) for d, p in days if start <= d < latest_day]

    # history[(chain, store, code)] = {date: effective price}
    history: dict[tuple, dict[dt.date, float]] = defaultdict(dict)
    for d, p in window:
        for r in load_day(p):
            history[(r["chain"], r["store"], r["code"])][d] = effective(r)

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in latest:
        if not r["promo"]:
            continue
        promo, regular = float(r["promo"]), float(r["regular"])
        h = history.get((r["chain"], r["store"], r["code"]), {})
        prior = [h[d] for d in sorted(h)]
        groups[(r["chain"], r["code"])].append({
            "row": r, "promo": promo, "regular": regular, "prior": prior,
            "label": "brochure" if r.get("source") == "brochure" else label_for(promo, prior), "hist": h,
        })

    items = []
    for (chain, code), entries in groups.items():
        best = min(entries, key=lambda e: e["promo"])
        label = Counter(e["label"] for e in entries).most_common(1)[0][0]
        prior = before_promo(best["promo"], best["prior"])
        usual = statistics.median(prior) if prior else None
        low = min(prior) if prior else None
        spark = []
        for i in range(WINDOW, 0, -1):
            d = latest_day - dt.timedelta(days=i)
            v = best["hist"].get(d)
            spark.append(round(v, 2) if v is not None else None)
        spark.append(best["promo"])
        items.append({
            "chain": chain,
            "name": best["row"]["name"],
            "code": code,
            "cat": best["row"]["category"],
            "promo": best["promo"],
            "regular": best["regular"],
            "claimed": round(100 * (1 - best["promo"] / best["regular"])),
            "usual": round(usual, 2) if usual else None,
            "low30": round(low, 2) if low else None,
            "real": round(100 * (1 - best["promo"] / usual)) if usual else None,
            "label": label,
            "stores": len(entries),
            "size": list(parse_size(best["row"]["name"])),
            "spark": spark,
            **({"until": best["row"]["until"]} if best["row"].get("until") else {}),
            **({"note": best["row"]["note"]} if best["row"].get("note") else {}),
        })
    items.sort(key=lambda x: (-(x["real"] if x["real"] is not None else -999), x["name"]))
    return latest_day, items


def price_list(latest_rows_: list[dict], latest: dt.date, labels: dict, fresh: dict) -> dict:
    """Today's shelf price per chain + product for the shopping list and product search.
    Row: [chain index, name, price, size, unit, regular price if on promo, promo label, code].

    A chain's price is the most common effective price across its Plovdiv stores
    (ties -> the lower one), because most chains price all stores alike.
    """
    per: dict[tuple, list[float]] = defaultdict(list)
    regular: dict[tuple, float] = {}
    names: dict[tuple, str] = {}
    stores: dict[str, set] = defaultdict(set)
    for r in latest_rows_:
        key = (r["chain"], r["code"])
        per[key].append(effective(r))
        regular[key] = max(regular.get(key, 0), float(r["regular"]))
        names[key] = r["name"]
        stores[r["chain"]].add(r["store"])
    chains = sorted(stores)
    idx = {c: i for i, c in enumerate(chains)}
    rows = []
    for key, prices in per.items():
        counts = Counter(prices)
        price = min(counts, key=lambda p: (-counts[p], p))
        q, u = parse_size(names[key])
        promo = price < regular[key] - EPS
        rows.append([idx[key[0]], names[key], price, q or 0, u or "",
                     regular[key] if promo else None, labels.get(key, "") if promo else "", key[1]])
    rows.sort(key=lambda r: (r[0], r[1]))
    return {"date": latest.isoformat(),
            "chains": [{"name": c, "stores": sorted(stores[c]), "fresh": fresh.get(c, {})} for c in chains],
            "items": rows}


def main() -> int:
    days = available_days()
    if days:
        load_catalog()
    if not days:
        print("no data yet", file=sys.stderr)
        return 1
    latest, rows, fresh = latest_rows(days)
    rows = [r for r in rows if r["chain"] != BILLA] + brochure_rows(dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).date(), fresh)
    latest, items = score(days, latest, rows)
    counts = Counter(i["label"] for i in items)
    print(f"{latest}: {len(items)} promos, {dict(counts)}")
    payload = {
        "date": latest.isoformat(),
        "built": dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M"),
        "history_days": len(days),
        "fresh": fresh,
        "first_day": days[0][0].isoformat(),
        "items": items,
    }
    OUT.mkdir(exist_ok=True)
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    template = (ROOT / "scripts" / "page.html").read_text(encoding="utf-8")
    html = template.replace("/*DATA*/null", data.replace("</", "<\\/"))
    (OUT / "index.html").write_text(html, encoding="utf-8")
    (OUT / ".nojekyll").write_text("")
    labels = {(i["chain"], i["code"]): i["label"] for i in items}
    prices = price_list(rows, latest, labels, fresh)
    (OUT / "prices.json").write_text(
        json.dumps(prices, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"prices.json: {len(prices['items'])} products in {len(prices['chains'])} chains")
    keep = {prices["chains"][r[0]]["name"] + "|" + r[7] for r in prices["items"]}
    n = history.build(days, STORES, keep, OUT / "hist")
    print(f"hist/: price history for {n} products")
    return 0


if __name__ == "__main__":
    sys.exit(main())
