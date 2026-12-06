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

## Layout

- `scripts/fetch.py` downloads missing days (from 2025-10-16, newest first) and writes
  `data/daily/YYYY/YYYY-MM-DD.csv.gz` with `sid, code, regular, promo` (about 230 KB a day).
  `sid` points to `data/stores.csv`; product names live once in `data/products.csv.gz`.
- `scripts/build_site.py` scores the latest day and writes `docs/index.html` (one self-contained page).
- `.github/workflows/daily.yml` runs both every night at 04:30 Bulgarian time. Run it by hand with a
  larger `max_days` to backfill history.
- Tests: `python -m unittest discover tests`

## Known gaps

- Billa has not reported to КЗП since at least November 2026.
- Only the КЗП "large consumer basket" (101 product groups) is covered, not every item in a store.
- Some chains report only some of their Plovdiv stores (Lexi: 3, Fantastico: 1 in December 2026).
