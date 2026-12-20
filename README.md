# RealDeal Plovdiv

Checks whether supermarket promos in Plovdiv are real deals.

Every night a GitHub Action downloads the previous day's prices that the big chains must report to
the Consumer Protection Commission (КЗП, [kolkostruva.bg open data](https://kolkostruva.bg/opendata)),
keeps only Plovdiv stores, and compares each promo with the same product's price in the same store over
the previous 30 days.

| Label | Meaning |
| --- | --- |
| Real deal | Cheaper than at any time in the last 30 days |
| Usual price | It sold at this price or less on at least half of the last 30 days |
| Fake | It was cheaper recently, and this isn't its usual price either |
| New | Fewer than 7 days of history |

## The page

- **Deals**: today's promos with the label above. Tap a card for its full price history.
- **All products**: search every product the chains report for Plovdiv (not only promos), cheapest per
  kg / l / piece first. Filters for promos, real deals and watched products, barcode scan where the
  browser supports it (Chrome on Android; only Kaufland and Metro report barcodes). Each product opens a
  chart of its price since October 2025 with promo days marked, 90-day low / usual / high, and the same
  pack in other chains.
- **Watch** (☆): the page remembers watched products in your browser and shows a banner when one got
  cheaper since you last looked. There is no server, so there are no push notifications.
- **My shopping list**: the cheapest way to buy a list in 1, 2 or 3 shops. "+ List" on a product adds
  that exact product.

## Layout

- `scripts/fetch.py` downloads missing days (from 2025-10-16, newest first) and writes
  `data/daily/YYYY/YYYY-MM-DD.csv.gz` with `sid, code, regular, promo` (about 230 KB a day).
  `sid` points to `data/stores.csv`; product names live once in `data/products.csv.gz`.
- `scripts/build_site.py` scores the latest day and writes `docs/index.html` (one self-contained page).
- `scripts/history.py` (called by `build_site.py`) writes `docs/hist/NN.json`, 64 shards of each
  chain + product's daily price since the first archived day, stored only where the price changes.
  The page loads one shard when you open a product's price chart.
- `.github/workflows/daily.yml` runs both every night at 04:30 Bulgarian time. Run it by hand with a
  larger `max_days` to backfill history.
- Tests: `python -m unittest discover tests`

## Known gaps

- Billa has not reported to КЗП since at least November 2026.
- Only the КЗП "large consumer basket" (101 product groups) is covered, not every item in a store.
- Some chains report only some of their Plovdiv stores (Lexi: 3, Fantastico: 1 in December 2026).
