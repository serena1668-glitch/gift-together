"""Rank eligible gifts for one recipient and shopping occasion."""

from datetime import date
from math import isfinite
import re


WEIGHTS = {"interests": 0.50, "occasion": 0.25, "popularity": 0.15, "rating": 0.10}


def _tags(values):
    if isinstance(values, str):
        values = re.split(r"[,;]", values)
    return {
        " ".join(value.casefold().split())
        for value in values or ()
        if isinstance(value, str) and value.strip()
    }


def _number(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if isfinite(result) and result >= 0 else None


def _date(value):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.isoformat() == value else None


def _out_of_stock(value):
    if isinstance(value, str):
        normalized = " ".join(value.casefold().replace("_", " ").replace("-", " ").split())
        return normalized in {"false", "0", "no", "unavailable", "out of stock", "sold out"}
    return value == 0


def _delivery_status(estimate, deadline):
    if deadline is None:
        return "not_requested"
    if estimate is None:
        return "unknown"
    return "confirmed" if estimate <= deadline else "late"


def recommend(products, request, *, limit=5, strategy="personalized", allow_unknown_delivery=False):
    """Return ranked product copies with a score, reason list, and delivery status.

    Products accept ``product_id``, ``title``, ``category``, ``interest_tags``,
    ``occasion_tags``, ``price``, ``rating`` (0–5), ``popularity_score`` (0–1),
    ``available`` (a Boolean or CSV equivalent when known) and ``delivery_date``
    (YYYY-MM-DD).
    Requests accept ``interests``, ``occasion``, ``budget`` and ``delivery_by``.
    Tags may be lists or comma-separated strings. Extra product fields are kept.

    Both strategies use the same eligibility rules. The ``popularity`` baseline
    ranks by popularity alone within each delivery-status group. When a delivery
    deadline is specified, products need an on-time estimate unless unknown
    delivery is explicitly allowed. Known late arrivals are always excluded.
    Missing popularity and ratings contribute zero. An omitted preference does
    not contribute to the score, with its weight redistributed proportionally.
    """
    if strategy not in {"personalized", "popularity"}:
        raise ValueError("strategy must be 'personalized' or 'popularity'")
    if not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a nonnegative integer")

    budget_input = request.get("budget")
    budget = _number(budget_input)
    if budget_input not in (None, "") and budget is None:
        raise ValueError("budget must be a nonnegative number")
    delivery_input = request.get("delivery_by")
    deadline = _date(delivery_input)
    if delivery_input not in (None, "") and deadline is None:
        raise ValueError("delivery_by must use YYYY-MM-DD")

    interests = _tags(request.get("interests"))
    occasions = _tags(request.get("occasion"))
    active_weights = {"popularity": WEIGHTS["popularity"], "rating": WEIGHTS["rating"]}
    if interests:
        active_weights["interests"] = WEIGHTS["interests"]
    if occasions:
        active_weights["occasion"] = WEIGHTS["occasion"]
    total_weight = sum(active_weights.values())
    ranked = []

    for product in products:
        price = _number(product.get("price"))
        if _out_of_stock(product.get("available")):
            continue
        if budget is not None and (price is None or price > budget):
            continue

        delivery_date = _date(product.get("delivery_date"))
        delivery_status = _delivery_status(delivery_date, deadline)
        if delivery_status == "late" or (delivery_status == "unknown" and not allow_unknown_delivery):
            continue

        product_interests = _tags(product.get("interest_tags")) | _tags(product.get("category"))
        matching_interests = interests & product_interests
        matching_occasions = occasions & _tags(product.get("occasion_tags"))
        rating = _number(product.get("rating"))
        signals = {
            "interests": len(matching_interests) / len(interests) if interests else 0,
            "occasion": float(bool(matching_occasions)),
            "popularity": min(_number(product.get("popularity_score")) or 0, 1),
            "rating": min(rating or 0, 5) / 5,
        }
        if strategy == "personalized":
            score = sum(signals[key] * weight for key, weight in active_weights.items()) / total_weight
        else:
            score = signals["popularity"]

        reasons = []
        if strategy == "personalized" and matching_interests:
            reasons.append(f"Matches interests: {', '.join(sorted(matching_interests))}.")
        if strategy == "personalized" and matching_occasions:
            reasons.append(f"Fits the occasion: {', '.join(sorted(matching_occasions))}.")
        if signals["popularity"]:
            reasons.append(f"Popularity score: {signals['popularity']:.2f} out of 1.")
        if strategy == "personalized" and rating is not None:
            reasons.append(f"Rated {min(rating, 5):.1f} out of 5.")
        if budget is not None:
            reasons.append(f"Within the ${budget:,.2f} budget.")
        if delivery_status == "confirmed":
            reasons.append(f"Estimated delivery on {delivery_date.isoformat()}, by the requested deadline.")
        if delivery_status == "unknown":
            reasons.append("Delivery by the requested date is unverified.")

        ranked.append({**product, "score": round(score, 4), "reasons": reasons, "delivery_status": delivery_status})

    ranked.sort(key=lambda product: (
        product["delivery_status"] == "unknown",
        -product["score"],
        str(product.get("product_id", "")),
        str(product.get("title", "")),
    ))
    return ranked[:limit]
