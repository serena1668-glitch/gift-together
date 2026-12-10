# ZIP code and in-stock tracking (Part 3)

Live Walmart stock, price and delivery estimates for demo items at three ZIP codes, in the `fulfillment_by_zip.json` format that `server.py` already reads.

| ZIP | Place | Why |
| --- | --- | --- |
| 94720 | Berkeley, CA | Home base |
| 10001 | New York, NY | East Coast; slower shipping and pickup-only items in the trial |
| 59601 | Helena, MT | Rural contrast |

## Hooking it up to the site

`server.py` reads `data/fulfillment_by_zip.json`. To switch live data on, copy the file there:

```bash
cp zip-code-and-instock-tracking/fulfillment_by_zip.json data/
```

Each entry looks like this:

```json
"10001": {"252420504": {
  "available": true,
  "valid_until": "2026-12-09T06:18:11+00:00",
  "methods": ["shipping", "pickup"],
  "dates_by_method": {"shipping": "2026-12-10", "pickup": "2026-12-08"},
  "delivery_date": "2026-12-10", "delivery_days": 2,
  "delivery_text": "Shipping, arrives by Thu, Dec 10 to New York, 10001",
  "pickup_text": "Pickup, today at Secaucus Supercenter",
  "price": 14.97, "rating": 4.5, "review_count": 2738,
  "status": "in_stock", "source": "scrapedo_walmart_live",
  "checked_at": "2026-12-08T06:18:11+00:00"}}
```

- **Expires after 24 hours.** The server ignores an entry after `valid_until`, which is 24 hours after the check. Re-run the fetch within a day of the demo.
- **Out of stock or delisted** items are written with `available: false`, so the engine leaves them out. Delivery and pickup fields are filled for in-stock items only.
- **Exact ZIP match.** The server only uses live data when the shopper types one of the three ZIPs above.
- The extra fields (`delivery_text`, `pickup_text`, `delivery_days`, live `price` and `rating`) aren't shown by `server.py` yet. `live_data.recommend_with_live_data()` shows how to put them on the cards.

## Current data

The current data comes from the full run on the evening of Dec 9 (Pacific time). **It's valid until about 10 PM Pacific on Dec 10**, and after that the site ignores it. The same file is also copied to `data/fulfillment_by_zip.json`, which is the one the site reads.

- 22 items are in stock at Berkeley (94720). 21 of them are also in stock at New York (10001) and Helena (59601); each of those ZIPs is missing a different one.
- 39 catalog items are delisted on Walmart and 7 were out of stock at the probe ZIP.
- The run used 73 calls. About 5 calls of credit are left this month.

Good examples to show:
- The Ozark Trail headlamp is out of stock in New York but in stock in Berkeley and Helena.
- The Mainstays stoneware mug is out of stock in Helena only.
- Starbucks Holiday Blend costs $17.13 in Berkeley and $14.97 in New York and Helena.
- New York gets same-day delivery on most of the coffee items.
- The Ozark Trail backpack and the Frankford coffee gift set are pickup-only in New York.

Use ZIP 94720, 10001 or 59601 in the demo. Other ZIPs have no live data.

## Refreshing the data

The data comes from the Scrape.do Walmart plugin (free plan, about 100 calls).

**Leonard has the Scrape.do API key, and it isn't in this repo.** Ask Leonard to run the fetch. If you need to run it yourself, ask Leonard for the key, set it in your terminal as below, and never commit it. Each successful call uses free credits that are needed for the final run before the presentation.

```powershell
$env:SCRAPEDO_TOKEN = "..."
python -X utf8 fetch_walmart_live.py --dry-run   # show the plan, no calls
python -X utf8 fetch_walmart_live.py             # up to 22 in-stock items x 3 ZIPs, max 75 calls
python -X utf8 live_data.py                      # rebuild fulfillment_by_zip.json and walmart_live_status.csv
```

`fetch_walmart_live.py`:
- **Probes 94720 first** and only fetches the other ZIPs for items that are in stock there. Delisted items fail at no charge.
- **Priority order:** the site's hand-added items (mostly Walmart's own brands), then the evaluator's relevant items, then items matching the demo interests, newest catalog snapshot first.
- **Saves each page** to `raw/{zip}/{item}.json` and skips anything already saved, so re-runs never pay twice. Failures are logged in `failures.csv`.
- `raw/` isn't committed. Run the fetch before `live_data.py`, which builds from it.

## Files

| File | What it is |
| --- | --- |
| `fulfillment_by_zip.json` | Output for the site, keyed by ZIP and then Walmart item ID |
| `walmart_live_status.csv` | The same data as a table, one row per item and ZIP |
| `fetch_walmart_live.py` | Fetches live pages (uses API credits) |
| `live_data.py` | Builds the outputs from saved pages, plus `recommend_with_live_data()` |
| `build_demo_scope.py` | Picks the demo items by running the engine on 8 demo scenarios |
| `test_walmart_api.py` | Tests one item at one ZIP |
| `demo_scope.json`, `demo_item_ids.txt` | The ZIPs, scenarios and 110 demo items |
| `extra_items.csv` | The site's 15 hand-added Walmart items |
| `failures.csv` | Items that failed to load (delisted), so they aren't retried |

The scripts use Qian's engine and `data/` from the folder above.
