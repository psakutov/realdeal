"""Fetch TODAY's Plovdiv shelf prices, published by the chains each morning by law.

The КЗП archive (fetch.py) only has yesterday. These sources have today's prices:
  - own daily files (same CSV layout as КЗП): Kaufland, Fantastico, T Market
  - the КЗП portal pages, for chains whose own file we haven't found: Lidl, Lexi
    (one Plovdiv store per chain; the other Plovdiv stores are assumed to charge the same)

Output: data/today/YYYY-MM-DD.csv.gz (chain, store, code, name, category, regular, promo, source)
and data/today/status.json (per chain: source and when it was fetched).
Prices are fixed for the whole day once published, so a source already fetched today is skipped.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import html
import io
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch import PLOVDIV_EKATTE, parse_csv  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TODAY_DIR = ROOT / "data" / "today"
STATUS = TODAY_DIR / "status.json"
DAILY = ROOT / "data" / "daily"
UA = {"User-Agent": "realdeal-price-archiver/1.0 (personal price comparison)"}
SOFIA = dt.timezone(dt.timedelta(hours=2))  # EET; good enough to name the day (DST shifts it by an hour)
COLUMNS = ["chain", "store", "code", "name", "category", "regular", "promo", "source"]


def get(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"{url}: {err}")


def text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251", errors="replace")


# ---------- chains' own daily files ----------

def kaufland(day: dt.date) -> str:
    page = text(get("https://www.kaufland.bg/moyat-kaufland/uslugi/spravki-zverb.html"))
    m = re.search(r'href="([^"]*KZP_\d+_(\d{8})\.csv)"', page)
    if not m or m.group(2) != day.strftime("%Y%m%d"):
        raise RuntimeError("today's Kaufland file is not up yet")
    return text(get("https://www.kaufland.bg" + m.group(1) if m.group(1).startswith("/") else m.group(1)))


def fantastico(day: dt.date) -> str:
    return text(get(f"https://www.fantastico.bg/files/kzp/fantastico.csv?d={day.isoformat()}"))


def tmarket(day: dt.date) -> str:
    req = urllib.request.Request("https://ftp.cloudcart.com/tmarket_kzp/viewer.php?embed=1&clean=1&download=1",
                                 headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        disp = r.headers.get("content-disposition", "")
        data = r.read()
    if day.isoformat() not in disp:
        raise RuntimeError(f"T Market file is for another day ({disp})")
    return text(data)


OWN_FILES = {  # chain name as in the КЗП archive -> fetcher
    "Кауфланд България": kaufland,
    "ФАНТАСТИКО": fantastico,
    "T Market": tmarket,
}


# ---------- КЗП portal (today's price per product, one store) ----------

PORTAL = "https://kolkostruva.bg/compare?city={city}&set={set}&account={acc}"
PORTAL_CHAINS = {"Лидл България": 2, "СУПЕРМАРКЕТИ ЛЕКСИ": 106}  # portal account ids
ITEM = re.compile(
    r'href="/products\?products%5B0%5D=(\d+)".*?price-list__name">\s*(.*?)\s*</p>.*?'
    r'Днес\s*</p>\s*<p class="price( price--promotion)?">\s*([\d.]+) EUR', re.S)


def portal(chain: str, acc: int, archive: list[dict]) -> list[list[str]]:
    first = text(get(PORTAL.format(city=PLOVDIV_EKATTE, set=1, acc=acc)))
    store = re.search(r"&amp;store=(\d+)", first) or re.search(r"&store=(\d+)", first)
    if not store:
        raise RuntimeError(f"no Plovdiv store found for {chain}")
    known = {r["name"]: r for r in archive if r["chain"] == chain}
    stores = sorted({r["store"] for r in archive if r["chain"] == chain})
    rows = []
    for s in range(1, 102):
        page = text(get(PORTAL.format(city=PLOVDIV_EKATTE, set=s, acc=acc) + f"&store={store.group(1)}"))
        for pid, name, promo_cls, price in ITEM.findall(page):
            name = " ".join(html.unescape(name).split())
            p = float(price)
            old = known.get(name)
            code = old["code"] if old else f"kzp{pid}"
            regular = float(old["regular"]) if old else p
            if promo_cls and regular > p + 0.005:
                reg, promo = f"{regular:.2f}", f"{p:.2f}"
            else:
                reg, promo = f"{p:.2f}", ""
            for st in stores:
                rows.append([chain, st, code, name, str(s), reg, promo])
        time.sleep(1)
    if not rows:
        raise RuntimeError(f"portal returned no products for {chain}")
    return rows


# ---------- main ----------

def latest_archive() -> list[dict]:
    files = sorted(DAILY.glob("*/*.csv.gz"))
    if not files:
        return []
    import build_site  # lazy: reuses the store/product lookups
    build_site.load_catalog()
    return build_site.load_day(files[-1])


def main() -> int:
    day = dt.datetime.now(SOFIA).date()
    TODAY_DIR.mkdir(parents=True, exist_ok=True)
    path = TODAY_DIR / f"{day.isoformat()}.csv.gz"
    status = json.loads(STATUS.read_text()) if STATUS.exists() else {}
    if status.get("_day") != day.isoformat():
        status = {"_day": day.isoformat()}
        for old in TODAY_DIR.glob("*.csv.gz"):
            old.unlink()
    rows: list[list[str]] = []
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
            rows = [list(r.values()) for r in csv.DictReader(f)]
    have = {r[0] for r in rows}
    now = dt.datetime.now(SOFIA).strftime("%H:%M")

    for chain, fetcher in OWN_FILES.items():
        if chain in have:
            continue
        try:
            got = parse_csv(fetcher(day), chain, PLOVDIV_EKATTE)
        except Exception as e:  # noqa: BLE001
            print(f"{chain}: {e}")
            continue
        rows += [r + ["own file"] for r in got]
        status[chain] = {"source": "own daily file", "fetched": now}
        print(f"{chain}: {len(got)} Plovdiv rows from its own file")

    archive = None
    for chain, acc in PORTAL_CHAINS.items():
        if chain in have:
            continue
        if archive is None:
            archive = latest_archive()
        try:
            got = portal(chain, acc, archive)
        except Exception as e:  # noqa: BLE001
            print(f"{chain}: {e}")
            continue
        rows += [r + ["КЗП portal"] for r in got]
        status[chain] = {"source": "КЗП portal", "fetched": now}
        print(f"{chain}: {len(got)} Plovdiv rows from the КЗП portal")

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    w.writerows(rows)
    with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, compresslevel=9) as gz:
        gz.write(buf.getvalue().encode("utf-8"))
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
