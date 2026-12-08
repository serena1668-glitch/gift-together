"""Connect the gift ranker to Team 9's Walmart catalog and category trends."""

import argparse
from datetime import date
import json
from pathlib import Path
import re

from gift_recommender import recommend
from team_tags import load_team_tags
from walmart_catalog import load_walmart_products


DATA_DIR = Path(__file__).resolve().parent / "data"

CATEGORY_INTERESTS = {
    "Arts and Crafts": ("art", "crafts"),
    "Board Games": ("board games",),
    "Books": ("reading", "books"),
    "Building Sets": ("building",),
    "Cameras and Photography": ("photography",),
    "Camping and Outdoor Recreation": ("camping", "outdoors", "hiking"),
    "Coffee and Tea": ("coffee", "tea"),
    "Collectibles": ("collecting",),
    "Cookware and Bakeware": ("cooking", "baking"),
    "Fitness Equipment": ("fitness",),
    "Gardening Supplies": ("gardening",),
    "Gaming Accessories": ("gaming",),
    "Gaming Consoles": ("gaming",),
    "Headphones and Earbuds": ("music", "tech"),
    "Home Decor": ("home decor",),
    "Kitchen Appliances": ("cooking",),
    "Music": ("music",),
    "Musical Instruments": ("music",),
    "Pet Supplies": ("pets",),
    "Puzzles": ("puzzles",),
    "Science and Educational Kits": ("science",),
    "Speakers and Audio": ("music", "tech"),
    "Sports Equipment": ("sports", "fitness"),
    "Video Games": ("gaming",),
}

TITLE_INTERESTS = {
    "art": r"sketchbook|sketching kit|paintbrush|paint marker|watercolor set|drawing set",
    "baking": r"cake pan|cookie cutter|baking set|bakeware|stand mixer",
    "camping": r"camping|sleeping bag|headlamp|tent stakes|camp stove|portable camp grill",
    "coffee": r"coffee mugs?|coffee beans?|ground coffee|coffee makers?|espresso machine|milk frother",
    "fitness": r"fitness|workout|weightlifting|dumbbells?|kettlebell|exercise bands?|yoga|pilates|resistance band",
    "gardening": r"gardening|garden tool|plant seeds|seed starter",
    "hiking": r"hiking|trekking poles|trail shoes",
    "pets": r"dog toy|cat toy|pet bed|pet carrier",
    "reading": r"bookmark|reading light|book stand",
    "travel": r"luggage|packing cubes|travel pillow|passport holder",
    "yoga": r"yoga|pilates",
}

TITLE_OCCASIONS = {
    "birthday": r"birthday",
    "holiday": r"christmas|stocking stuffers?|holiday gifts?",
    "anniversary": r"anniversary",
    "graduation": r"graduation",
    "housewarming": r"housewarming",
    "wedding": r"wedding gifts?",
    "valentine's day": r"valentine",
}


def _title_tags(title, rules):
    return [
        tag for tag, terms in rules.items()
        if re.search(rf"\b(?:{terms})\b", title, flags=re.IGNORECASE)
    ]


def recommend_walmart(
    data_folder, request, *, limit=5, strategy="personalized",
    tags_by_id=None, fulfillment_by_id=None, product_signals_by_id=None,
    allow_unknown_delivery=True, product_overrides_by_id=None,
):
    """Return ranked Walmart catalog items with provenance and eligibility status.

    Request fields are interests, occasion, budget, delivery_by, month (1–12)
    and state (two-letter postal code). If month is omitted, derive it from the
    requested delivery date when present. Fulfillment estimates are supplied
    separately per product ID and should already apply to the requested ZIP.

    The data folder's full teammate tag file is loaded by default. An explicit
    tags_by_id mapping replaces it. Verified product-level trend signals are
    optional metadata.
    """
    use_bundled_tags = tags_by_id is None
    if use_bundled_tags:
        tags_by_id = load_team_tags(data_folder) or {}
    if request.get("occasion") in ("thank you", "thank-you"):
        request = {**request, "occasion": "thank_you"}
    fulfillment_by_id = fulfillment_by_id or {}
    product_signals_by_id = product_signals_by_id or {}
    categories_by_id = {
        item_id: tags.get("standard_category") or ""
        for item_id, tags in tags_by_id.items()
        if use_bundled_tags or "standard_category" in tags
    }

    month = request.get("month")
    if month in (None, "") and request.get("delivery_by"):
        try:
            month = date.fromisoformat(request["delivery_by"]).month
        except (TypeError, ValueError) as error:
            raise ValueError("delivery_by must use YYYY-MM-DD") from error

    products = load_walmart_products(
        data_folder,
        month=month,
        state=request.get("state"),
        categories_by_id=categories_by_id,
    )
    candidates = []
    for product in products:
        product_id = product["product_id"]
        # Destination-specific observed metrics must apply before budget and scoring.
        if product_overrides_by_id and product_id in product_overrides_by_id:
            product.update({k:v for k,v in product_overrides_by_id[product_id].items()
                            if k in ("price","rating","review_count")})
        tags = tags_by_id.get(product_id, {})
        if tags.get("gift_suitable") is False:
            continue
        product["gift_suitable"] = tags.get("gift_suitable")
        stock = fulfillment_by_id.get(product_id, {})
        title = product["title"]
        interest_tags = tags.get("interest_tags")
        occasion_tags = tags.get("occasion_tags")
        if interest_tags is None:
            category_interests = CATEGORY_INTERESTS.get(product["category"], ())
            product["interest_tags"] = sorted(
                set(category_interests) | set(_title_tags(title, TITLE_INTERESTS))
            )
        else:
            product["interest_tags"] = interest_tags
        product["occasion_tags"] = (
            occasion_tags if occasion_tags is not None else _title_tags(title, TITLE_OCCASIONS)
        )
        if interest_tags is not None and occasion_tags is not None:
            product["tag_source"] = "team_tags"
        elif interest_tags is not None or occasion_tags is not None:
            product["tag_source"] = "mixed"
        else:
            product["tag_source"] = "catalog_and_title_rules"
        availability = stock.get("available")
        product["available"] = availability
        product["availability_status"] = {True: "in_stock", False: "out_of_stock"}.get(availability, "unknown")
        product["delivery_date"] = stock.get("delivery_date")
        product["fulfillment_source"] = stock.get("source", "provided" if stock else "unavailable")
        if product_id in product_signals_by_id:
            product["matched_product_trends"] = product_signals_by_id[product_id]
        candidates.append(product)

    ranked = recommend(
        candidates, request, limit=limit, strategy=strategy,
        allow_unknown_delivery=allow_unknown_delivery,
    )
    for product in ranked:
        product["reasons"] = [
            f"Category popularity: {product['popularity_score'] * 100:.1f} out of 100."
            if reason.startswith("Popularity score:") else reason
            for reason in product["reasons"]
        ]
    return ranked


def _main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-folder", type=Path, default=DATA_DIR)
    parser.add_argument("--interest", dest="interests", action="append")
    parser.add_argument("--occasion")
    parser.add_argument("--budget", type=float)
    parser.add_argument("--state")
    parser.add_argument("--month", type=int, choices=range(1, 13), metavar="1–12")
    parser.add_argument("--delivery-by", metavar="YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--strategy", choices=("personalized", "popularity"), default="personalized")
    parser.add_argument("--require-delivery-estimate", action="store_true")
    arguments = vars(parser.parse_args())
    data_folder = arguments.pop("data_folder")
    limit = arguments.pop("limit")
    strategy = arguments.pop("strategy")
    require_estimate = arguments.pop("require_delivery_estimate")
    if require_estimate and not arguments.get("delivery_by"):
        parser.error("--require-delivery-estimate requires --delivery-by")
    try:
        ranked = recommend_walmart(
            data_folder, arguments, limit=limit, strategy=strategy,
            allow_unknown_delivery=not require_estimate,
        )
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(ranked, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _main()
