"""Read Nisha's optional item-level data without treating matches as purchases."""

from collections import defaultdict
import csv
from html import unescape
from pathlib import Path
import re
from unicodedata import normalize


AMAZON_ID = "ASIN/ISBN (Product Code)"


def _tokens(value):
    normalized = normalize("NFKC", unescape(str(value or ""))).casefold()
    return " ".join(re.findall(r"[^\W_]+", normalized))


def _key(value):
    return str(value or "").strip()


def _score(value):
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    return number if 0 <= number <= 100 else None


def _amazon_signal(row, verified):
    score = _score(row["amazon_product_score"])
    if score is None:
        return None
    return {
        "asin": row[AMAZON_ID].strip().upper(),
        "matched_name": row["product_name"],
        "standard_category": row["standard_category"],
        "source_score": score,
        "unique_customers": int(row["unique_customers"]),
        "verified": verified,
    }


def _google_signal(row):
    score = _score(row["google_product_score"])
    if score is None:
        return None
    return {
        "search_query": row["search_query"],
        "standard_category": row["standard_category"],
        "source_score": score,
        "verified": True,
    }


def _lookup(path, field, transform, requested):
    if path is None or not requested:
        return {}
    found = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            key = transform(row[field])
            if key in requested:
                # Withhold ambiguous rows after seeing more than one distinct record.
                if key not in found:
                    found[key] = row
                elif row != found[key]:
                    found[key] = None
    return {key: row for key, row in found.items() if row is not None}


def load_product_signals(products, *, amazon_path=None, google_path=None, verified_matches=None):
    """Look up independently verified links keyed by Walmart product_id.

    Each crosswalk value can provide an ``amazon_asin`` and/or a
    ``google_query``. A verified Google link must refer to that specific item.
    Returns per-item evidence with separate 0–100 source scores. Only
    unambiguous rows within the supplied source tables are included.
    """
    product_ids = {_key(product.get("product_id")) for product in products} - {""}
    crosswalk = {
        _key(product_id): reference
        for product_id, reference in (verified_matches or {}).items()
        if _key(product_id) in product_ids
    }
    amazon_keys = {_key(link.get("amazon_asin")).upper() for link in crosswalk.values()} - {""}
    google_keys = {_tokens(link.get("google_query")) for link in crosswalk.values()} - {""}
    amazon = _lookup(amazon_path, AMAZON_ID, lambda value: _key(value).upper(), amazon_keys)
    google = _lookup(google_path, "search_query", _tokens, google_keys)

    matched = {}
    for product_id, link in crosswalk.items():
        results = {}
        amazon_row = amazon.get(_key(link.get("amazon_asin")).upper())
        if amazon_row is not None:
            signal = _amazon_signal(amazon_row, verified=True)
            if signal is not None:
                results["amazon"] = signal
        google_row = google.get(_tokens(link.get("google_query")))
        if google_row is not None:
            signal = _google_signal(google_row)
            if signal is not None:
                results["google"] = signal
        if results:
            matched[product_id] = results
    return matched


def find_exact_amazon_candidates(products, amazon_path):
    """Find unique full-title matches for review, with verified=False.

    Both catalogs must have just one product for an exact normalized title.
    Keep the results separate from the verified crosswalk until reviewed.
    """
    walmart_titles = defaultdict(set)
    for product in products:
        name = _tokens(product.get("title"))
        product_id = _key(product.get("product_id"))
        if product_id and len(name.split()) >= 4:
            walmart_titles[name].add(product_id)

    unique_titles = {
        name: next(iter(product_ids))
        for name, product_ids in walmart_titles.items()
        if len(product_ids) == 1
    }
    candidates = _lookup(amazon_path, "product_name", _tokens, unique_titles)
    found = {}
    for name, row in candidates.items():
        signal = _amazon_signal(row, verified=False)
        if signal is not None:
            found[unique_titles[name]] = {"amazon": signal}
    return found
