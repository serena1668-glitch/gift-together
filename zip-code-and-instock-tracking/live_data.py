"""Part 3: turn fetched Walmart pages into stock status, price and delivery
estimates per ZIP.

Build step (no API calls; reads raw/ and failures.csv):

    python -X utf8 live_data.py

writes
    walmart_live_status.csv   one row per item x ZIP: status, price, rating,
                              reviews, delivery date and text, Walmart link
    fulfillment_by_zip.json   {zip: {product_id: {...}}}, the shape Qian's
                              fulfillment_by_id expects, plus extra fields

Statuses
    in_stock       Walmart page says IN_STOCK at that ZIP
    out_of_stock   page exists but nothing can be bought at that ZIP
    delisted       Scrape.do could not load the page (listing removed)
Out-of-stock and delisted items are written with available=False, so Qian's
engine leaves them out. Delivery fields are filled for in-stock items only.
When an item was only checked at the probe ZIP (94720), its status is copied
to the other ZIPs with inferred=True.

Website / demo step:

    from live_data import recommend_with_live_data
    cards = recommend_with_live_data(DATA_DIR, request, zip_code="94720", limit=5)

The wrapper passes the live data to Qian's engine (out-of-stock items drop
out), then puts the live price, rating and delivery/pickup text on the cards.
"""

import csv
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
# Qian's engine and data/ sit next to this file locally, or one folder up in the repo.
ROOT = HERE if (HERE / "data").exists() else HERE.parent
RAW_DIR = HERE / "raw"
FAILURES = HERE / "failures.csv"
SCOPE = HERE / "demo_scope.json"
CATALOG = ROOT / "data" / "walmart_combined.csv"
EXTRA_ITEMS = HERE / "extra_items.csv"
STATUS_CSV = HERE / "walmart_live_status.csv"
FULFILLMENT_JSON = HERE / "fulfillment_by_zip.json"
SOURCE = "scrapedo_walmart_live"
VALID_FOR = timedelta(hours=24)  # the website ignores an entry after checked_at + 24h
DELISTED_ERROR = "plugin failure"  # Scrape.do's 502 when the listing no longer loads


def walmart_url(product_id):
    return f"https://www.walmart.com/ip/{product_id}"


def load_titles():
    titles = {}
    with CATALOG.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            titles[row["product_id"]] = row["product_name"]
    if EXTRA_ITEMS.exists():
        with EXTRA_ITEMS.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                titles.setdefault(row["product_id"], row["title"])
    return titles


def demo_zips():
    scope = json.loads(SCOPE.read_text(encoding="utf-8"))
    return [z["zip"] for z in scope["zips"]], {z["state"]: z["zip"] for z in scope["zips"]}


def _get(obj, *keys):
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def parse_page(path):
    """Pull the fields we need out of one saved __NEXT_DATA__ file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    product = _get(data, "props", "pageProps", "initialData", "data", "product") or {}
    summary = product.get("fulfillmentSummary") or []
    status = "in_stock" if product.get("availabilityStatus") == "IN_STOCK" else "out_of_stock"
    # Earliest delivery/shipping option, with Walmart's own day count for it.
    options = sorted(
        (s["deliveryDate"][:10], s.get("calculatedSlaDays")) for s in summary
        if s.get("deliveryDate") and s.get("fulfillment") in ("DELIVERY", "SHIPPING")
    )
    if options:
        delivery_date, sla_days = options[0]
    else:
        delivery_date = (_get(product, "shippingOption", "deliveryDate") or "")[:10] or None
        sla_days = None
    pickup_dates = sorted(
        s["deliveryDate"][:10] for s in summary
        if s.get("deliveryDate") and s.get("fulfillment") == "PICKUP"
    )
    # Shopper-facing lines, e.g. "Free shipping, arrives by Tue, Dec 15 to Berkeley, 94706"
    # and "Pickup, today at Helena Supercenter". Skip lines without a time ("Delivery from store").
    labels = {}
    for label in product.get("fulfillmentLabel") or []:
        if label and label.get("message") and label.get("fulfillmentText") and "not available" not in label["message"]:
            labels.setdefault(label.get("fulfillmentMethod"), label["message"])
    in_stock = status == "in_stock"
    return {
        "status": status,
        "walmart_title": product.get("name"),
        "price": _get(product, "priceInfo", "currentPrice", "price"),
        "rating": product.get("averageRating"),
        "review_count": product.get("numberOfReviews"),
        "delivery_date": delivery_date if in_stock else None,
        "sla_days": sla_days if in_stock else None,
        "pickup_date": pickup_dates[0] if in_stock and pickup_dates else None,
        "fulfillment_options": sorted({s.get("fulfillment", "").lower() for s in summary if s.get("fulfillment")}),
        "delivery_text": (labels.get("SHIPPING") or labels.get("DELIVERY")) if in_stock else None,
        "pickup_text": labels.get("PICKUP") if in_stock else None,
        "store_city": _get(product, "location", "city"),
        "store_postal_code": _get(product, "location", "postalCode"),
    }


def _delisted_items():
    if not FAILURES.exists():
        return {}
    with FAILURES.open(encoding="utf-8", newline="") as f:
        return {
            row["item"]: row["logged_at"] for row in csv.DictReader(f)
            if DELISTED_ERROR in row["error"]
        }


def build():
    zips, _ = demo_zips()
    titles = load_titles()
    observed = {}  # (item, zip) -> parsed page
    for zip_code in zips:
        for path in sorted((RAW_DIR / zip_code).glob("*.json")) if (RAW_DIR / zip_code).exists() else []:
            record = parse_page(path)
            checked = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            record["checked_at"] = checked.isoformat(timespec="seconds")
            record["delivery_days"] = record.pop("sla_days")
            if record["delivery_days"] is None and record["delivery_date"]:
                record["delivery_days"] = (date.fromisoformat(record["delivery_date"]) - checked.date()).days
            observed[(path.stem, zip_code)] = record
    delisted = {i: t for i, t in _delisted_items().items() if not any((i, z) in observed for z in zips)}

    items = sorted({i for i, _ in observed} | set(delisted))
    rows = []
    for item in items:
        seen_zips = [z for z in zips if (item, z) in observed]
        for zip_code in zips:
            if item in delisted:
                record, inferred = {"status": "delisted", "checked_at": delisted[item]}, False
            elif (item, zip_code) in observed:
                record, inferred = observed[(item, zip_code)], False
            else:
                # Only checked elsewhere (the probe ZIP): carry its stock status over.
                base = observed[(item, seen_zips[0])]
                record = {"status": base["status"], "checked_at": base["checked_at"],
                          "rating": base["rating"], "review_count": base["review_count"]}
                inferred = True
            title = titles.get(item) or record.get("walmart_title") or ""
            rows.append({
                "product_id": item,
                "zip": zip_code,
                "status": record["status"],
                "inferred": inferred,
                "title": title,
                "price": record.get("price"),
                "rating": record.get("rating"),
                "review_count": record.get("review_count"),
                "delivery_date": record.get("delivery_date"),
                "delivery_days": record.get("delivery_days"),
                "delivery_text": record.get("delivery_text"),
                "pickup_date": record.get("pickup_date"),
                "pickup_text": record.get("pickup_text"),
                "fulfillment_options": ";".join(record.get("fulfillment_options") or []),
                "store": f"{record.get('store_city') or ''} {record.get('store_postal_code') or ''}".strip(),
                "walmart_url": walmart_url(item),
                "checked_at": record.get("checked_at"),
            })

    with STATUS_CSV.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["product_id"])
        writer.writeheader()
        writer.writerows(rows)

    by_zip = {z: {} for z in zips}
    for row in rows:
        # Website format (server.py): methods use its names (shipping/pickup),
        # dates_by_method feeds its delivery-method filter, and entries are
        # ignored after valid_until.
        dates_by_method = {}
        if row["delivery_date"]:
            dates_by_method["shipping"] = row["delivery_date"]
        if row["pickup_date"]:
            dates_by_method["pickup"] = row["pickup_date"]
        checked = datetime.fromisoformat(row["checked_at"])
        by_zip[row["zip"]][row["product_id"]] = {
            "available": row["status"] == "in_stock",
            "valid_until": (checked + VALID_FOR).isoformat(timespec="seconds"),
            "methods": list(dates_by_method),
            "dates_by_method": dates_by_method,
            "delivery_date": row["delivery_date"],
            "delivery_days": row["delivery_days"],
            "delivery_text": row["delivery_text"],
            "pickup_date": row["pickup_date"],
            "pickup_text": row["pickup_text"],
            "source": SOURCE + ("_inferred" if row["inferred"] else ""),
            "status": row["status"],
            "price": row["price"],
            "rating": row["rating"],
            "review_count": row["review_count"],
            "checked_at": row["checked_at"],
        }
    FULFILLMENT_JSON.write_text(json.dumps(by_zip, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def load_fulfillment(zip_code):
    if not FULFILLMENT_JSON.exists():
        return {}
    return json.loads(FULFILLMENT_JSON.read_text(encoding="utf-8")).get(zip_code, {})


def recommend_with_live_data(data_folder, request, *, zip_code=None, limit=5, **kwargs):
    """Qian's recommend_walmart() plus live stock, prices and delivery estimates.

    zip_code picks which ZIP's live data to use; without it, the demo ZIP for
    request["state"] is used (CA->94720, NY->10001, MT->59601); other states
    get no live data. Items never checked stay "unknown", exactly as before.
    """
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from walmart_recommender import recommend_walmart

    if zip_code is None:
        zip_code = demo_zips()[1].get((request.get("state") or "").upper())
    live = load_fulfillment(zip_code) if zip_code else {}
    fulfillment = {
        pid: {"available": rec["available"], "delivery_date": rec["delivery_date"], "source": rec["source"]}
        for pid, rec in live.items()
    }
    # Ask for extra cards because live prices can push some over budget.
    cards = recommend_walmart(data_folder, request, limit=limit * 2, fulfillment_by_id=fulfillment, **kwargs)

    budget = request.get("budget")
    results = []
    for card in cards:
        rec = live.get(card["product_id"])
        card["live_zip"] = zip_code if rec else None
        card["delivery_days"] = card["delivery_text"] = card["pickup_text"] = None
        if rec and rec["status"] == "in_stock":
            card["delivery_days"] = rec.get("delivery_days")
            card["delivery_text"] = rec.get("delivery_text")
            card["pickup_text"] = rec.get("pickup_text")
            if rec.get("price") is not None:
                card["catalog_price"], card["price"] = card.get("price"), rec["price"]
                if budget not in (None, "") and rec["price"] > float(budget):
                    continue  # live price is over budget
            if rec.get("rating") is not None:
                card["rating"], card["review_count"] = rec["rating"], rec.get("review_count")
        results.append(card)  # out-of-stock items never get here; unchecked ones stay "unknown"
    return results[:limit]


def main():
    rows = build()
    counts = {}
    for row in rows:
        key = (row["status"], row["inferred"])
        counts[key] = counts.get(key, 0) + 1
    items = len({r["product_id"] for r in rows})
    print(f"{items} items x ZIPs -> {len(rows)} rows in {STATUS_CSV.name} and {FULFILLMENT_JSON.name}")
    for (status, inferred), n in sorted(counts.items()):
        print(f"  {status:13s} {'(inferred from probe ZIP)' if inferred else '(checked)':27s} {n}")


if __name__ == "__main__":
    main()
