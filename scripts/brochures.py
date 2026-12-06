"""Billa's weekly brochure, read from its text version for blind and partially sighted shoppers
(ssbbilla.site, linked from billa.bg). Billa does not report prices to КЗП, so this is its only source.

Writes data/brochures/billa.json:
  {"fetched": ISO time, "catalogs": [{"name", "url", "from", "to", "items": [{"name", "price", "old"}]}]}
Sections whose offers are limited to named stores outside Plovdiv are left out.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parent))
from today import SOFIA, get, text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "brochures" / "billa.json"
SITE = "https://ssbbilla.site/"
SKIP = re.compile(r"предстояща", re.I)  # next week's brochure: not valid yet

TAG = re.compile(r"<[^>]+>")
PRICE = re.compile(r'<span class="price">\s*([\d.,]+%?)\s*</span>\s*<span class="currency">\s*([^<]*?)\s*</span>')
NOISE = re.compile(r"\s*(Продукт, маркиран с червена звезда|Храна с традиционно специфичен характер|"
                   r"Защитено географско указание|Защитено наименование за произход)\.?", re.I)
VALID = re.compile(r"Валидност:.*?(\d{1,2})\.(\d{1,2})\.(?:(\d{4}))?.*?до.*?(\d{1,2})\.(\d{1,2})\.(\d{4})", re.S)


def clean(s: str) -> str:
    return " ".join(html.unescape(TAG.sub(" ", s)).split())


def parse(page: str, today: dt.date) -> dict:
    cat = {"from": None, "to": None, "items": []}
    section, starred = 0, None  # a heading ending in "*" has its limits in a note after its offers
    for block in page.split('<div class="product">')[1:]:
        m = re.search(r'class="actualProduct"[^>]*>(.*?)</div>', block, re.S)
        if not m:
            continue
        name = clean(m.group(1))
        prices = [(float(v.replace(",", ".")), c) for v, c in PRICE.findall(block) if not v.endswith("%")]
        euros = [v for v, c in prices if "€" in c]
        if not euros:  # a heading or a note
            v = VALID.search(name)
            if v and not cat["to"]:
                y0 = int(v.group(3) or v.group(6))
                cat["from"] = dt.date(y0, int(v.group(2)), int(v.group(1))).isoformat()
                cat["to"] = dt.date(int(v.group(6)), int(v.group(5)), int(v.group(4))).isoformat()
            if re.search(r"валидн\w* само за магазини", name, re.I) and "Пловдив" not in name:
                drop = starred if starred is not None else section
                cat["items"] = [i for i in cat["items"] if i["_s"] != drop]
                starred = None
            elif not name.startswith(("*", "Посочените", "Цените")):
                section += 1
                if name.endswith("*"):
                    starred = section
            continue
        name = NOISE.sub("", name).strip()
        name = re.sub(r"^Сега в Billa\s*-\s*", "", name)
        item = {"name": name, "price": euros[-1], "_s": section}
        if len(euros) > 1 and euros[0] > euros[-1]:
            item["old"] = euros[0]
        cat["items"].append(item)
    for i in cat["items"]:
        del i["_s"]
    return cat


def main() -> int:
    now = dt.datetime.now(SOFIA)
    home = text(get(SITE))
    links = dict.fromkeys(urljoin(SITE, h) for h in re.findall(r'href="((?:https://ssbbilla\.site)?/?catalog/[^"]+)"', home))
    print(f"Billa text brochures: {list(links) or 'none found'}")
    catalogs = []
    for url in links:
        page = text(get(url))
        title = re.search(r'class="button active">.*?class="buttonText"[^>]*>(.*?)</div>', page, re.S)
        name = clean(title.group(1)) if title else url.rsplit("/", 1)[-1]
        if SKIP.search(name) or SKIP.search(url):
            continue
        cat = parse(page, now.date())
        if not cat["items"]:
            print(f"{name}: empty")
            continue
        if cat["to"] and cat["to"] < now.date().isoformat():
            print(f"{name}: expired {cat['to']}")
            continue
        cat.update(name=name, url=url)
        catalogs.append(cat)
        print(f"{name}: {len(cat['items'])} offers, {cat['from']} – {cat['to']}")
    if not catalogs:
        print("Billa: no current brochure offers found")
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"fetched": now.strftime("%Y-%m-%d %H:%M"), "catalogs": catalogs},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
