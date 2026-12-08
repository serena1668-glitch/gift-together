"""Evidence-backed exact Walmart links. Inventory freshness is handled separately."""
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime, timezone
import json
import re

HOSTS={"www.walmart.com","walmart.com","business.walmart.com"}

def walmart_product_url(url, item_id=None):
    if not isinstance(url,str):
        return None
    try:
        parsed=urlsplit(url)
        parts=parsed.path.strip("/").split("/")
        if parsed.scheme!="https" or parsed.netloc not in HOSTS or len(parts)<2 or parts[0]!="ip":
            return None
        key=parts[-1]
        if not re.fullmatch(r"[A-Za-z0-9]+",key) or (item_id is not None and key!=str(item_id)):
            return None
        return parsed._replace(query="",fragment="").geturl()
    except ValueError:
        return None

@lru_cache(maxsize=12)
def _read(path, modified, size):
    try:
        data=json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return data if isinstance(data,dict) else {}
    except (ValueError,OSError):
        return {}

def read_map(path):
    try:
        stat=path.stat()
        return _read(str(path),stat.st_mtime_ns,stat.st_size)
    except OSError:
        return {}

def timestamp(value):
    try:
        dt=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError,TypeError):
        return datetime.min.replace(tzinfo=timezone.utc)

@lru_cache(maxsize=8)
def _observed(path,modified,size):
    records=_read(path,modified,size)
    result={}
    for zip_code,offers in records.items():
        if not isinstance(offers,dict):
            continue
        for pid,offer in offers.items():
            if not isinstance(offer,dict) or offer.get("inferred") or str(offer.get("source","")).endswith("_inferred"):
                continue
            status=offer.get("status")
            if status not in ("in_stock","out_of_stock","delisted"):
                continue
            checked=timestamp(offer.get("checked_at"))
            if checked==datetime.min.replace(tzinfo=timezone.utc) or checked>datetime.now(timezone.utc):
                continue
            # A real product page (including out of stock) is stronger than a
            # provider miss at the same timestamp.
            candidate=(checked,status!="delisted",status)
            if pid not in result or candidate>result[pid]:
                result[pid]=candidate
    return result

def observed(data):
    path=data/"fulfillment_by_zip.json"
    try:
        stat=path.stat()
        return _observed(str(path),stat.st_mtime_ns,stat.st_size)
    except OSError:
        return {}

def decision(data,item):
    pid=str(item["product_id"])
    manual=read_map(data/"walmart_product_links.json")
    checks=read_map(data/"walmart_listing_checks.json")
    record=checks.get(pid,{})
    if not isinstance(record,dict): record={}
    proof=observed(data).get(pid)
    if pid in manual:
        if manual[pid] is None:
            return None,"unavailable","Not available on Walmart · marked unavailable by the team"
        verified=walmart_product_url(manual[pid],pid)
        if verified:
            return verified,"found","Walmart product link supplied by the team · confirm at retailer"
    # A successful Part 3 product page is evidence of the listing, not
    # a guarantee of current inventory. A failed/delisted check suppresses
    # the stale snapshot direct link even after inventory expiry.
    if proof and not (record.get("evidence_type") in ("storefront","detail_page") and proof[0].date().isoformat() < record.get("checked_on","")):
        if proof[2]=="delisted":
            return None,"unavailable","Not available on Walmart · latest provider check could not load the listing"
        found=walmart_product_url(record.get("url"),pid) or walmart_product_url(item.get("url"),pid)
        if found:
            return found,"found","Walmart listing observed "+proof[0].date().isoformat()+" · confirm current availability"
    if record.get("status")=="found":
        found=walmart_product_url(record.get("url"),pid)
        if found:
            if record.get("evidence_type") in ("storefront","detail_page"):
                return found,"found","Walmart listing found "+record.get("checked_on","")+" · check current stock and options"
            return found,"found","Exact Walmart listing found in search · stock and page may change"
    if record.get("status")=="not_found":
        return None,"unavailable","Not available on Walmart · exact listing not found in search"
    return None,"unverified","Walmart listing not yet verified · search for the product or similar gifts"

def similar_listing(data,item):
    rec=read_map(data/"walmart_listing_checks.json").get(str(item["product_id"]),{})
    if not isinstance(rec,dict): return None
    alt=rec.get("similar")
    if not isinstance(alt,dict): return None
    url=walmart_product_url(alt.get("url"))
    if not url or url.endswith("/"+str(item["product_id"])) or not alt.get("title"): return None
    return {"url":url,"title":alt["title"]}
