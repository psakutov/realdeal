"""Billa's weekly brochure, read from its page images with Claude (Haiku, the cheapest model).

Billa does not report prices to КЗП, so its brochure is the only source. The brochure is an image
flipbook on view.publitas.com (linked from billa.bg/promocii/sedmichna-broshura). Each new brochure is
read once (about 65 pages, roughly $0.10) and cached in data/brochures/billa.json; later runs in the
same week cost nothing. Needs the ANTHROPIC_API_KEY secret; without it this does nothing.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from today import SOFIA, get, text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "brochures" / "billa.json"
PAGE = "https://www.billa.bg/promocii/sedmichna-broshura"
VIEW = "https://view.publitas.com"
MODEL = "claude-haiku-5-5"

PROMPT = """This is one page of the weekly brochure of BILLA supermarkets in Bulgaria. List every product offer \
on the page that shows a price. For each one give:
- name: the product as printed, in its own language, with brand and pack size (e.g. "Верея Прясно мляко 3% 1 л")
- price: the price in EUR you pay (a decimal number)
- old: the crossed-out or "предишна цена" price in EUR if shown, else null
- note: any condition, in Bulgarian or English as printed, e.g. "с BILLA Card", "при покупка на 2 бр.", \
"цена за 1 кг", or "" if none
- stores: if the page says the offer is only for certain stores or cities, those as printed, else ""
Leave out offers with no price. If the page has no offers, return an empty list. Do not guess unreadable prices."""

SCHEMA = {
    "type": "object",
    "properties": {"offers": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string"}, "price": {"type": "number"},
            "old": {"anyOf": [{"type": "number"}, {"type": "null"}]},
            "note": {"type": "string"}, "stores": {"type": "string"},
        },
        "required": ["name", "price", "old", "note", "stores"], "additionalProperties": False}}},
    "required": ["offers"], "additionalProperties": False,
}


def current_leaflet() -> tuple[str, str, str]:
    page = text(get(PAGE)).replace("\\u002F", "/")
    m = re.search(r"view\.publitas\.com/billa-bulgaria/(bg_weekly_digital_leaflet_(\d\d)-(\d\d)-(\d\d)-(\d\d)-(\d{4})[^/\"'\\]*)", page)
    if not m:
        raise RuntimeError("no weekly brochure link on billa.bg")
    slug, d1, m1, d2, m2, y = m.groups()
    y1 = int(y) - (1 if int(m1) > int(m2) else 0)
    return slug, dt.date(y1, int(m1), int(d1)).isoformat(), dt.date(int(y), int(m2), int(d2)).isoformat()


def read_page(client, url: str) -> list[dict]:
    r = client.messages.create(
        model=MODEL, max_tokens=8000, thinking={"type": "disabled"},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "url", "url": url}},
            {"type": "text", "text": PROMPT}]}],
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
    )
    if r.stop_reason != "end_turn":
        print(f"  page {url[-50:]}: stopped ({r.stop_reason})")
        return []
    body = next(b.text for b in r.content if b.type == "text")
    read_page.tokens[0] += r.usage.input_tokens
    read_page.tokens[1] += r.usage.output_tokens
    return json.loads(body)["offers"]


read_page.tokens = [0, 0]


def main() -> int:
    slug, start, end = current_leaflet()
    cached = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if any(c.get("slug") == slug for c in cached.get("catalogs", [])):
        print(f"Billa: brochure {start} – {end} already read")
        return 0
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        print("Billa: no ANTHROPIC_API_KEY secret, skipping the brochure")
        return 0
    import anthropic
    client = anthropic.Anthropic(api_key=key)
    spreads = json.loads(get(f"{VIEW}/billa-bulgaria/{slug}/spreads.json"))
    pages = [p for s in spreads for p in s["pages"]]
    items, seen = [], set()
    for p in pages:
        img = p["images"].get("at1600") or p["images"].get("at1200")
        try:
            offers = read_page(client, VIEW + img)
        except Exception as e:  # noqa: BLE001
            print(f"  page {p.get('number')}: {e}")
            continue
        for o in offers:
            if o["stores"] and "Пловдив" not in o["stores"]:
                continue
            if not (0 < o["price"] < 500) or o["name"] in seen:
                continue
            seen.add(o["name"])
            it = {"name": " ".join(o["name"].split()), "price": round(o["price"], 2)}
            if o["old"] and o["old"] > o["price"]:
                it["old"] = round(o["old"], 2)
            if o["note"]:
                it["note"] = o["note"]
            items.append(it)
    tin, tout = read_page.tokens
    cost = tin / 1e6 * 0.10 + tout / 1e6 * 0.50
    print(f"Billa: {len(items)} offers from {len(pages)} pages, {tin} in / {tout} out tokens, about ${cost:.3f}")
    if not items:
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "fetched": dt.datetime.now(SOFIA).strftime("%Y-%m-%d %H:%M"),
        "catalogs": [{"name": "Weekly brochure", "slug": slug, "url": f"{VIEW}/billa-bulgaria/{slug}/",
                      "from": start, "to": end, "items": items}]}, ensure_ascii=False, indent=0),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
