"""Download KZP (kolkostruva.bg) daily price archives and keep only one town's rows.

Each day's ZIP (~20 MB, all of Bulgaria) is reduced to a small gzipped CSV in
data/daily/YYYY/YYYY-MM-DD.csv.gz with the columns:
    sid, code, regular, promo
sid points into data/stores.csv (sid, chain, store). Product names and categories
are kept once in data/products.csv.gz (chain, code, name, category) to keep the
archive small (~230 KB a day).

Usage:
    python scripts/fetch.py                 # fetch missing days, newest first
    python scripts/fetch.py --max 30        # at most 30 downloads this run
    python scripts/fetch.py --zip file.zip --date 2026-12-05   # parse a local file
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import io
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAILY = ROOT / "data" / "daily"
MISSING = ROOT / "data" / "missing_days.txt"
STORES = ROOT / "data" / "stores.csv"
PRODUCTS = ROOT / "data" / "products.csv.gz"
URL = "https://kolkostruva.bg/opendata_files/{d}.zip"
FIRST_DAY = dt.date(2025, 10, 16)
PLOVDIV_EKATTE = "56784"
COLUMNS = ["sid", "code", "regular", "promo"]

# header keyword -> field (matched on the lower-cased header text)
HEADER_KEYS = [
    ("населено", "ekatte"),
    ("обект", "store"),
    ("код", "code"),
    ("наименование", "name"),
    ("категор", "category"),
    ("дребно", "regular"),
    ("промоц", "promo"),
]


def day_path(day: dt.date) -> Path:
    return DAILY / f"{day.year}" / f"{day.isoformat()}.csv.gz"


def fix_member_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    raw = name.encode("cp437", errors="replace")
    for enc in ("utf-8", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


def chain_from_filename(name: str) -> str:
    base = Path(name).stem
    if "_" in base:
        base = base.rsplit("_", 1)[0]
    if " (" in base:
        base = base.split(" (", 1)[0]
    return base.strip()


def decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251", errors="replace")


def parse_price(value: str) -> float | None:
    v = (value or "").strip().replace(" ", "").replace(",", ".")
    if not v:
        return None
    try:
        p = float(v)
    except ValueError:
        return None
    return p if 0 < p < 100000 else None


def map_header(header: list[str]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for i, h in enumerate(header):
        h = h.strip().strip('"').lower()
        for key, field in HEADER_KEYS:
            if key in h and field not in cols:
                # "Код на продукта" vs "Наименование на продукта"
                if field == "name" and "код" in h:
                    continue
                cols[field] = i
                break
    return cols


def parse_csv(text: str, chain: str, ekatte: str) -> list[list[str]]:
    first = text.split("\n", 1)[0]
    delim = max((",", ";", "\t"), key=first.count)
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    try:
        header = next(reader)
    except StopIteration:
        return []
    cols = map_header(header)
    need = {"ekatte", "store", "code", "name", "regular"}
    if not need <= cols.keys():
        print(f"  skip {chain}: header not recognised {header}", file=sys.stderr)
        return []
    out = []
    width = max(cols.values()) + 1
    for row in reader:
        if len(row) < width - 1:
            continue
        row = row + [""] * (width - len(row))
        if not row[cols["ekatte"]].strip().strip('"').startswith(ekatte):
            continue
        regular = parse_price(row[cols["regular"]])
        if regular is None:
            continue
        promo = parse_price(row[cols["promo"]]) if "promo" in cols else None
        if promo is not None and promo >= regular:
            promo = None
        cat = row[cols["category"]].strip() if "category" in cols else ""
        cat = "".join(ch for ch in cat.split(".")[0] if ch.isdigit())
        out.append([
            chain,
            " ".join(row[cols["store"]].split()),
            row[cols["code"]].strip(),
            " ".join(row[cols["name"]].split()),
            cat,
            f"{regular:.2f}",
            f"{promo:.2f}" if promo is not None else "",
        ])
    return out


def extract(zip_bytes: bytes, ekatte: str = PLOVDIV_EKATTE) -> list[list[str]]:
    rows: list[list[str]] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            name = fix_member_name(info)
            if not name.lower().endswith(".csv"):
                continue
            chain = chain_from_filename(name)
            try:
                text = decode(zf.read(info))
            except Exception as e:  # damaged member: keep the rest of the day
                print(f"  skip {name}: {e}", file=sys.stderr)
                continue
            rows.extend(parse_csv(text, chain, ekatte))
    # drop exact duplicate (chain, store, code) rows, keep the first
    seen, unique = set(), []
    for r in rows:
        k = (r[0], r[1], r[2])
        if k not in seen:
            seen.add(k)
            unique.append(r)
    unique.sort(key=lambda r: (r[0], r[1], r[2]))
    return unique


def load_stores() -> dict[tuple[str, str], int]:
    if not STORES.exists():
        return {}
    with open(STORES, encoding="utf-8", newline="") as f:
        return {(r["chain"], r["store"]): int(r["sid"]) for r in csv.DictReader(f)}


def load_products() -> dict[tuple[str, str], tuple[str, str]]:
    if not PRODUCTS.exists():
        return {}
    with gzip.open(PRODUCTS, "rt", encoding="utf-8", newline="") as f:
        return {(r["chain"], r["code"]): (r["name"], r["category"]) for r in csv.DictReader(f)}


def write_gz_csv(path: Path, header: list[str], rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, compresslevel=9) as gz:
        gz.write(buf.getvalue().encode("utf-8"))


def save(day: dt.date, rows: list[list[str]], update_names: bool = True) -> Path:
    """rows: chain, store, code, name, category, regular, promo"""
    stores = load_stores()
    products = load_products()
    new_stores = []
    out = []
    for chain, store, code, name, cat, regular, promo in rows:
        sid = stores.get((chain, store))
        if sid is None:
            sid = stores[(chain, store)] = len(stores)
            new_stores.append((sid, chain, store))
        if update_names or (chain, code) not in products:
            products[(chain, code)] = (name, cat)
        out.append([sid, code, regular, promo])
    if new_stores:
        STORES.parent.mkdir(parents=True, exist_ok=True)
        fresh = not STORES.exists()
        with open(STORES, "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            if fresh:
                w.writerow(["sid", "chain", "store"])
            w.writerows(new_stores)
    write_gz_csv(PRODUCTS, ["chain", "code", "name", "category"],
                 sorted([c, k, n, cat] for (c, k), (n, cat) in products.items()))
    path = day_path(day)
    write_gz_csv(path, COLUMNS, sorted(out, key=lambda r: (r[0], r[1])))
    return path


def download(day: dt.date) -> bytes | None:
    req = urllib.request.Request(URL.format(d=day.isoformat()),
                                 headers={"User-Agent": "realdeal-price-archiver/1.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = r.read()
            zipfile.ZipFile(io.BytesIO(data)).testzip()
            return data
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            err = e
        except Exception as e:  # network hiccup or truncated zip
            err = e
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"download failed for {day}: {err}")


def missing_days(today: dt.date) -> list[dt.date]:
    known_missing = set(MISSING.read_text().split()) if MISSING.exists() else set()
    days = []
    d = today - dt.timedelta(days=1)  # day D is published just after midnight on D+1
    while d >= FIRST_DAY:
        if not day_path(d).exists() and d.isoformat() not in known_missing:
            days.append(d)
        d -= dt.timedelta(days=1)
    return days  # newest first


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=400)
    ap.add_argument("--zip", type=Path)
    ap.add_argument("--date")
    args = ap.parse_args()

    if args.zip:
        day = dt.date.fromisoformat(args.date)
        rows = extract(args.zip.read_bytes())
        print(f"{day}: {len(rows)} rows -> {save(day, rows)}")
        return 0

    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).date()
    todo = missing_days(today)[: args.max]
    print(f"{len(todo)} day(s) to fetch")
    failures = 0
    for day in todo:
        try:
            data = download(day)
        except RuntimeError as e:
            print(f"  {e}", file=sys.stderr)
            failures += 1
            continue
        if data is None:
            # not published (yet). Only remember it as missing once it is old.
            print(f"{day}: not available")
            if (today - day).days > 3:
                with open(MISSING, "a") as f:
                    f.write(day.isoformat() + "\n")
            continue
        rows = extract(data)
        newest = not any(day_path(d).exists() for d in
                         (day + dt.timedelta(days=i) for i in range(1, 8)))
        save(day, rows, update_names=newest)
        chains = len({r[0] for r in rows})
        print(f"{day}: {len(rows)} Plovdiv rows from {chains} chains")
    return 1 if failures and failures == len(todo) else 0


if __name__ == "__main__":
    sys.exit(main())
