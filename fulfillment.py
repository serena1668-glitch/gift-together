"""Validated, expiring ZIP-level offers from the team's Part 3 JSON."""
from datetime import datetime, date, timezone
import json
from math import isfinite

DEMO_ZIPS = {"94720":"CA", "10001":"NY", "59601":"MT"}

def fresh_offers(path, zip_code, now=None):
    now = now or datetime.now(timezone.utc)
    if not zip_code or not path.is_file():
        return {}
    try:
        records = json.loads(path.read_text(encoding="utf-8-sig")).get(zip_code, {})
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(records, dict):
        return {}
    result = {}
    for key, offer in records.items():
        if not isinstance(offer, dict):
            continue
        # Do not claim destination-specific availability from a different ZIP.
        if offer.get("inferred") or str(offer.get("source","")).endswith("_inferred"):
            continue
        try:
            until = datetime.fromisoformat(offer["valid_until"].replace("Z","+00:00"))
            if until.tzinfo is None or until <= now:
                continue
            if offer.get("checked_at"):
                checked = datetime.fromisoformat(offer["checked_at"].replace("Z","+00:00"))
                if checked.tzinfo is None or checked > now:
                    continue
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        result[key] = {**offer, "methods": [m for m in (offer.get("methods") or [])
                    if m in ("shipping","pickup","digital")]}
    return result

def valid_number(value, upper=float("inf")):
    if isinstance(value,bool):
        return None
    try:
        x = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return x if isfinite(x) and 0 <= x <= upper else None

def metrics(offer):
    result = {}
    for name, upper in (("price",float("inf")),("rating",5),("review_count",float("inf"))):
        value = valid_number(offer.get(name),upper)
        if value is not None:
            result[name] = int(value) if name == "review_count" else value
    return result

def estimate(offer, method, today=None):
    # Compare dates only for the chosen method; any uses the earliest estimate.
    today = today or date.today()
    dates = offer.get("dates_by_method") or {}
    if not isinstance(dates,dict):
        dates = {}
    if not dates and offer.get("delivery_date") and (not offer.get("methods") or "shipping" in offer["methods"]):
        dates = {"shipping":offer["delivery_date"]}
    options = []
    for m, value in dates.items():
        if m not in ("shipping","pickup","digital") or (offer.get("methods") and m not in offer["methods"]) or (method != "any" and m != method):
            continue
        try:
            d = date.fromisoformat(value)
            if d >= today:
                options.append((d.isoformat(),m))
        except (TypeError,ValueError):
            pass
    return min(options) if options else (None,None)

def offer_fields(offer, zip_code, method="any"):
    if not offer:
        return {"live_zip":None,"live_price":False,"availability_status":"unknown",
                "fulfillment_checked_at":None,"fulfillment_methods":[]}
    arrival, arrival_method = estimate(offer,method)
    # Text comes from the provider. It is shown with the observed time.
    return {"live_zip":zip_code,"live_price":metrics(offer).get("price") is not None,
            "availability_status": "in_stock" if offer.get("available") is True else
                "out_of_stock" if offer.get("available") is False else "unknown",
            "fulfillment_checked_at":offer.get("checked_at"),
            "fulfillment_expires_at":offer.get("valid_until"),
            "fulfillment_methods":offer.get("methods",[]),
            "estimated_date":arrival,"estimated_method":arrival_method,
            "delivery_text":offer.get("delivery_text") if method in ("any","shipping") and estimate(offer,"shipping")[0] else None,
            "pickup_text":offer.get("pickup_text") if method in ("any","pickup") and estimate(offer,"pickup")[0] else None,
            "delivery_days":offer.get("delivery_days") if method in ("any","shipping") and estimate(offer,"shipping")[0] else None,
            "fulfillment_source":offer.get("source")}
