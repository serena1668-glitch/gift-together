"""Part 3, Step 4: fetch live Walmart stock, delivery, price and rating per ZIP.

Uses Scrape.do's Walmart product plugin with output=html, because one HTML
call has everything (price, rating, reviews, stock, fulfillment, delivery
date). The page's embedded __NEXT_DATA__ JSON is saved as

    raw/{zip}/{item_id}.json

Re-running skips files that already exist, so nothing is paid for twice.
Failures go to failures.csv (item, zip, error); failed calls are not charged
by Scrape.do, and known-dead items are skipped on later runs unless
--retry-failures is given.

The free plan has ~100 calls, so the run happens in two phases:
  1. probe:  walk items in priority order at the first ZIP until
             --live-target items respond (dead/delisted items cost nothing)
  2. fan-out: fetch those live items at every other ZIP
--max-calls caps the number of *successful* (charged) calls in this run.

Usage (PowerShell):
  $env:SCRAPEDO_TOKEN = "..."
  python -X utf8 fetch_walmart_live.py --dry-run          # show the plan, no calls
  python -X utf8 fetch_walmart_live.py                    # 22 in-stock items x 3 ZIPs, <= 75 calls
  python -X utf8 fetch_walmart_live.py --live-target 10 --max-calls 50
"""

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
# Qian's engine and data/ sit next to this file locally, or one folder up in the repo.
ROOT = HERE if (HERE / "data").exists() else HERE.parent
RAW_DIR = HERE / "raw"
FAILURES = HERE / "failures.csv"
SCOPE = HERE / "demo_scope.json"
CATALOG = ROOT / "data" / "walmart_combined.csv"
EXTRA_ITEMS = HERE / "extra_items.csv"
ENDPOINT = "https://api.scrape.do/plugin/walmart/product"
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

# Items the evaluator graded as relevant (grade >= 1) go first.
EVALUATOR_RELEVANT = [
    "810281308", "6300319037", "17165310799", "5701064825",
    "874741590", "18421215143", "11443512718",
]
# Then items whose titles actually fit a demo interest, taken round-robin
# across interests so no single scenario uses up the call budget.
INTEREST_TITLES = {
    name: re.compile(rf"\b(?:{pattern})\b", re.IGNORECASE)
    for name, pattern in {
        "outdoors": r"camping|hiking|backpack|tent|sleeping bag|lantern|fishing|outdoors?|lunch bag",
        "music": r"headphones?|earbuds?|vinyl|speakers?",
        "pets": r"dogs?|cats?|pets?|puppy|bird",
        "fitness": r"yoga|workout|gym|fitness|sports bra|sweatband",
        "kitchen": r"baking|bakeware|pastry|cookware|coffee mug|tumbler|mugs?",
    }.items()
}


class FetchError(Exception):
    pass


def _snapshot_dates():
    with CATALOG.open(encoding="utf-8-sig", newline="") as f:
        return {row["product_id"]: row.get("timestamp") or "" for row in csv.DictReader(f)}


def _extra_items():
    if not EXTRA_ITEMS.exists():
        return []
    with EXTRA_ITEMS.open(encoding="utf-8", newline="") as f:
        return [row["product_id"] for row in csv.DictReader(f)]


def load_scope():
    """Priority: the website's hand-added items (mostly Walmart's own brands,
    so likely in stock), then the evaluator's relevant items, then items whose
    titles fit a demo interest (round-robin across interests, newest catalog
    snapshot first, since 2021 listings are mostly gone), then the rest."""
    scope = json.loads(SCOPE.read_text(encoding="utf-8"))
    zips = [z["zip"] for z in scope["zips"]]
    dates = _snapshot_dates()
    items = sorted(scope["items"], key=lambda i: dates.get(i["product_id"], ""), reverse=True)
    first = [{"product_id": pid} for pid in _extra_items()]
    first += [i for pid in EVALUATOR_RELEVANT for i in items if i["product_id"] == pid]
    seen = {i["product_id"] for i in first}
    groups = []
    for pattern in INTEREST_TITLES.values():
        group = [i for i in items if i["product_id"] not in seen and pattern.search(i["title"] or "")]
        seen |= {i["product_id"] for i in group}
        groups.append(group)
    second = [g[k] for k in range(max(map(len, groups))) for g in groups if k < len(g)]
    rest = [i for i in items if i["product_id"] not in seen]
    return zips, [i["product_id"] for i in first + second + rest]


def load_failures():
    if not FAILURES.exists():
        return {}
    with FAILURES.open(encoding="utf-8", newline="") as f:
        return {(r["item"], r["zip"]): r["error"] for r in csv.DictReader(f)}


def log_failure(item, zip_code, error):
    new = not FAILURES.exists()
    with FAILURES.open("a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if new:
            writer.writerow(["item", "zip", "error", "logged_at"])
        writer.writerow([item, zip_code, error, datetime.now(timezone.utc).isoformat(timespec="seconds")])


def fetch_once(token, item, zip_code, timeout):
    url = ENDPOINT + "?" + urlencode({"item": item, "zipcode": zip_code, "output": "html", "token": token})
    try:
        with urlopen(Request(url), timeout=timeout) as response:
            html = response.read().decode("utf-8", "replace")
    except HTTPError as error:
        body = error.read().decode("utf-8", "replace")[:200].replace("\n", " ")
        raise FetchError(f"HTTP {error.code}: {body}") from None
    except (URLError, TimeoutError, OSError) as error:
        raise FetchError(f"network: {error}") from None
    match = NEXT_DATA.search(html)
    if not match:
        raise FetchError("charged_no_data: page had no __NEXT_DATA__ (blocked or captcha page)")
    data = json.loads(match.group(1))
    product = (((data.get("props") or {}).get("pageProps") or {}).get("initialData") or {}).get("data", {}).get("product")
    if not product:
        raise FetchError("charged_no_data: no product in page data (item may be delisted)")
    return data


def fetch(token, item, zip_code, timeout, pause):
    """One try plus one retry. Returns (data or None, error or None, charged_calls)."""
    last, charged = None, 0
    for attempt in (1, 2):
        try:
            data = fetch_once(token, item, zip_code, timeout)
            return data, None, charged + 1
        except FetchError as error:
            last = str(error)
            if last.startswith("HTTP 401"):
                sys.exit("Scrape.do rejected the token (401). Check $env:SCRAPEDO_TOKEN.")
            charged += last.startswith("charged_no_data")
            if attempt == 1:
                time.sleep(pause * 2)
    return None, last, charged


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live-target", type=int, default=22, help="in-stock items to collect (default 22)")
    parser.add_argument("--max-calls", type=int, default=75, help="cap on charged calls this run (default 75)")
    parser.add_argument("--pause", type=float, default=2.0, help="seconds between calls")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--retry-failures", action="store_true", help="retry items already in failures.csv")
    parser.add_argument("--include-out-of-stock", action="store_true",
                        help="also fan out items that are out of stock at the probe ZIP")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    zips, ordered = load_scope()
    probe_zip, other_zips = zips[0], zips[1:]
    failures = {} if args.retry_failures else load_failures()

    def have(item, zip_code):
        return (RAW_DIR / zip_code / f"{item}.json").exists()

    if args.dry_run:
        live = [i for i in ordered if have(i, probe_zip)]
        print(f"ZIPs: {zips}  (probe at {probe_zip})")
        print(f"{len(ordered)} items in priority order; already live at {probe_zip}: {len(live)}; "
              f"known failures: {len(failures)}")
        print("First 25 in priority order:", ", ".join(ordered[:25]))
        need_probe = max(0, args.live_target - len(live))
        print(f"Worst-case charged calls: {need_probe} probe + "
              f"{args.live_target * len(other_zips)} fan-out (minus files already saved)")
        return

    token = os.environ.get("SCRAPEDO_TOKEN") or sys.exit("Set $env:SCRAPEDO_TOKEN first.")
    charged = 0

    def budget_left():
        return charged < args.max_calls

    def get(item, zip_code):
        nonlocal charged
        out = RAW_DIR / zip_code / f"{item}.json"
        data, error, was_charged = fetch(token, item, zip_code, args.timeout, args.pause)
        charged += was_charged
        if data is not None:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            print(f"  ok    {zip_code} {item}   (charged calls: {charged})")
        else:
            log_failure(item, zip_code, error)
            print(f"  FAIL  {zip_code} {item}   {error[:90]}")
        time.sleep(args.pause)
        return data is not None

    def in_stock(item, zip_code):
        data = json.loads((RAW_DIR / zip_code / f"{item}.json").read_text(encoding="utf-8"))
        product = data["props"]["pageProps"]["initialData"]["data"]["product"]
        return product.get("availabilityStatus") == "IN_STOCK"

    # Phase 1: find live, in-stock items at the probe ZIP. Out-of-stock pages
    # are kept (they are real data) but not fanned out, to save credits.
    print(f"Phase 1: probing at {probe_zip} until {args.live_target} in-stock items")
    live, skipped_oos = [], []
    for item in ordered:
        if len(live) >= args.live_target:
            break
        if not have(item, probe_zip):
            if (item, probe_zip) in failures or not budget_left() or not get(item, probe_zip):
                continue
        if args.include_out_of_stock or in_stock(item, probe_zip):
            live.append(item)
        else:
            skipped_oos.append(item)
            print(f"        {item} is out of stock at {probe_zip}; not fanning out")

    # Phase 2: fetch the live items at every other ZIP.
    print(f"\nPhase 2: {len(live)} live items x {len(other_zips)} other ZIPs")
    for zip_code in other_zips:
        for item in live:
            if not budget_left():
                break
            if have(item, zip_code) or (item, zip_code) in failures:
                continue
            get(item, zip_code)

    saved = sum(1 for z in zips for i in live if have(i, z))
    print(f"\nDone. Charged calls this run: {charged}. In-stock items: {len(live)}. "
          f"Out of stock at {probe_zip}: {len(skipped_oos)}. "
          f"Files saved for in-stock items: {saved}/{len(live) * len(zips)}.")
    if saved < len(live) * len(zips) or len(live) < args.live_target:
        print("Not finished (budget cap or ran out of items); re-run to continue where it left off.")
    (HERE / "live_item_ids.txt").write_text("\n".join(live) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
