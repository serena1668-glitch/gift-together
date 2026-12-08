"""Part 3, Step 3: test ONE Walmart item at ONE ZIP against a data API.

Prints a checklist of the five things we need (price, rating + review count,
stock status, fulfillment options, delivery-date text) and saves the raw
response to responses/ so we can write the parser against real data.

Credentials come from environment variables, never from the command line:
  Oxylabs:   OXYLABS_USERNAME, OXYLABS_PASSWORD
  Scrape.do: SCRAPEDO_TOKEN

Usage (PowerShell):
  $env:OXYLABS_USERNAME = "..."; $env:OXYLABS_PASSWORD = "..."
  python -X utf8 test_walmart_api.py oxylabs
  python -X utf8 test_walmart_api.py oxylabs --fulfillment shipping
  python -X utf8 test_walmart_api.py scrapedo
  python -X utf8 test_walmart_api.py scrapedo --html     # look for "Arrives ..." in the page
Defaults: item 810281308 (the $38.47 hiking backpack), ZIP 94720.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "responses"
DATE_TEXT = re.compile(
    r"(?:Arrives|Arriving|Delivery|Get it|Pickup)[^\"<>{}]{0,40}?"
    r"(?:today|tomorrow|(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.? \d{1,2})",
    re.IGNORECASE,
)


def _env(name):
    value = os.environ.get(name)
    if not value:
        sys.exit(f"Set the {name} environment variable first (see the docstring).")
    return value


def _call(request):
    try:
        with urlopen(request, timeout=180) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


def fetch_oxylabs(item, zip_code, fulfillment=None):
    auth = base64.b64encode(
        f"{_env('OXYLABS_USERNAME')}:{_env('OXYLABS_PASSWORD')}".encode()
    ).decode()
    body = {"source": "walmart_product", "product_id": item, "delivery_zip": zip_code, "parse": True}
    if fulfillment:
        body["fulfillment_type"] = fulfillment
    request = Request(
        "https://realtime.oxylabs.io/v1/queries",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Basic {auth}"},
        method="POST",
    )
    return _call(request)


def fetch_scrapedo(item, zip_code, html=False):
    params = {"item": item, "zipcode": zip_code, "token": _env("SCRAPEDO_TOKEN")}
    if html:
        params["output"] = "html"
    return _call(Request("https://api.scrape.do/plugin/walmart/product?" + urlencode(params)))


def check_oxylabs(data):
    content = (data.get("results") or [{}])[0].get("content") or {}
    price = content.get("price") or {}
    rating = content.get("rating") or {}
    ful = content.get("fulfillment") or {}
    states = sorted({v.get("state") for v in content.get("variations") or [] if v.get("state")})
    stock = (
        "OUT_OF_STOCK" if ful.get("out_of_stock") is True
        else "IN_STOCK" if ful.get("out_of_stock") is False else None
    )
    texts = {k: ful.get(k) for k in ("delivery_information", "shipping_information", "pickup_information") if ful.get(k)}
    return {
        "price": price.get("price"),
        "rating": rating.get("rating"),
        "review_count": rating.get("count"),
        "stock_status": stock or (", ".join(states) or None),
        "fulfillment_options": [k for k in ("delivery", "pickup", "shipping") if ful.get(k)] or None,
        "delivery_date_text": texts or None,
        "store/location": content.get("location"),
    }


def check_scrapedo(data):
    product = data.get("product") or {}
    return {
        "price": product.get("price"),
        "rating": product.get("rating"),
        "review_count": product.get("reviews_count"),
        "stock_status": product.get("availability"),
        "fulfillment_options": product.get("fulfillment"),
        "delivery_date_text": None,  # not a documented field; filled by text search below
        "store/location": data.get("store"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("provider", choices=("oxylabs", "scrapedo"))
    parser.add_argument("--item", default="810281308")
    parser.add_argument("--zip", dest="zip_code", default="94720")
    parser.add_argument("--fulfillment", choices=("delivery", "pickup", "shipping"), help="Oxylabs only")
    parser.add_argument("--html", action="store_true", help="Scrape.do only: fetch the rendered page")
    args = parser.parse_args()

    if args.provider == "oxylabs":
        status, text = fetch_oxylabs(args.item, args.zip_code, args.fulfillment)
    else:
        status, text = fetch_scrapedo(args.item, args.zip_code, args.html)

    OUT_DIR.mkdir(exist_ok=True)
    suffix = "html" if args.html else "json"
    tag = f"_{args.fulfillment}" if args.fulfillment else ""
    out = OUT_DIR / f"{args.provider}_{args.item}_{args.zip_code}{tag}.{suffix}"
    out.write_text(text, encoding="utf-8")
    print(f"HTTP {status}. Raw response saved to {out}")
    if status != 200:
        print(text[:1000])
        sys.exit(1)

    found = {}
    if not args.html:
        data = json.loads(text)
        found = check_oxylabs(data) if args.provider == "oxylabs" else check_scrapedo(data)
    # Wherever the date lives, look for "Arrives Dec 12"-style text anywhere in the response.
    date_hits = sorted(set(m.group(0).strip() for m in DATE_TEXT.finditer(text)))[:10]
    if not found.get("delivery_date_text") and date_hits:
        found["delivery_date_text"] = date_hits

    print(f"\n{args.provider}: item {args.item} at ZIP {args.zip_code}")
    for key in ("price", "rating", "review_count", "stock_status", "fulfillment_options", "delivery_date_text"):
        value = found.get(key)
        mark = "OK     " if value not in (None, [], {}) else "MISSING"
        print(f"  [{mark}] {key:20s} {value}")
    if found.get("store/location"):
        print(f"  store/location: {found['store/location']}")
    if date_hits:
        print(f"  date-like text in response: {date_hits}")


if __name__ == "__main__":
    main()
