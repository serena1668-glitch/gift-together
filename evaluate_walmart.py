"""Compare two gift briefs on the supplied Walmart snapshot and check trend and delivery behavior."""

import argparse
from math import log2
from pathlib import Path

from gift_recommender import recommend
from team_tags import TEAM_TAGS_FILENAME, load_team_tags
from walmart_catalog import load_walmart_products
from walmart_recommender import DATA_DIR, recommend_walmart


TOP_K = 5

# Qualitative judgments use product purpose and recipient context. A direct fit
# earns 2, a usable but generic fit earns 1, and an off-brief product earns 0.
# The pool is the union of each method's five picks from the full eligible set.
SCENARIOS = (
    {
        "name": "Birthday gift for an adult camper",
        "request": {
            "interests": ["camping"],
            "occasion": "birthday",
            "budget": 60,
            "state": "CA",
            "month": 12,
        },
        "judgments": {
            "110760419": 0,    # Bike phone mount
            "11934910718": 0,  # Phone case
            "18624804934": 0,  # Tablet case
            "389252295": 0,    # Phone case
            "445135586": 0,    # Another bike phone mount
            "6300319037": 1,   # Camping-themed tee
            "16984353570": 1,  # Insulated lunch tote can carry a meal on an outing
            "810281308": 2,    # Hiking and camping backpack
            "17165310799": 1,  # Outdoor tablecloth can work at a campsite with a picnic table
            "354367263": 0,    # Walkie-talkie toy marketed for children
        },
    },
    {
        "name": "Birthday gift for an adult fitness enthusiast",
        "request": {
            "interests": ["fitness"],
            "occasion": "birthday",
            "budget": 45,
            "state": "NY",
            "month": 6,
        },
        "judgments": {
            "102751354": 0,    # Wisconsin slogan T-shirt
            "103817713": 0,    # Youth fan hoodie
            "1049518582": 0,   # General casual top
            "107185945": 0,    # Waterfall illustration T-shirt
            "1085691149": 0,   # Casual sleeveless blouse
            "197082105": 2,    # Resistance band for exercise
            "209729113": 2,    # Mat for yoga and floor exercises
            "5689024401": 2,   # Jump ropes for cardio workouts
            "5869840474": 1,   # Accessory useful if the recipient runs
            "940325446": 2,    # Wearable fitness tracker
        },
    },
)


def discounted_gain(grades):
    return sum((2 ** grade - 1) / log2(position + 2) for position, grade in enumerate(grades))


def check_catalog_coverage(data_folder):
    tags = load_team_tags(data_folder)
    if tags is None:
        raise FileNotFoundError(Path(data_folder) / TEAM_TAGS_FILENAME)
    categories_by_id = {
        item_id: entry.get("standard_category") or "" for item_id, entry in tags.items()
    }
    products = load_walmart_products(data_folder, month=12, state="CA", categories_by_id=categories_by_id)
    assert {item["product_id"] for item in products} == tags.keys()
    with_scores = sum(item["popularity_score"] is not None for item in products)
    blank = sum(not item["standard_category"] for item in products)
    assert all(
        bool(item["standard_category"]) == (item["popularity_score"] is not None) for item in products
    )
    assert (len(products), with_scores, blank) == (1611, 1352, 259)
    exclusions = sum(entry["gift_suitable"] is False for entry in tags.values())
    assert exclusions == 103
    print(
        f"{len(products):,} Walmart items joined to Person 2 tags. "
        f"{with_scores:,} have category trends for California in December. "
        f"{blank:,} retain blank categories. "
        f"{exclusions:,} explicitly unsuitable items are excluded before ranking."
    )
    return categories_by_id


def evaluate_rankings(data_folder, catalog_size):
    for scenario in SCENARIOS:
        request = scenario["request"]
        judgments = scenario["judgments"]
        baseline_all = recommend_walmart(data_folder, request, limit=catalog_size, strategy="popularity")
        personalized_all = recommend_walmart(data_folder, request, limit=catalog_size)
        assert {item["product_id"] for item in baseline_all} == {
            item["product_id"] for item in personalized_all
        }, "Both strategies must rank the same eligible candidates."
        assert all(
            item["tag_source"] == "team_tags" and item["gift_suitable"] is not False
            for item in baseline_all
        )
        rankings = {"popularity": baseline_all[:TOP_K], "personalized": personalized_all[:TOP_K]}
        judged_ids = {item["product_id"] for ranking in rankings.values() for item in ranking}
        print(
            f"\n{scenario['name']} "
            f"(${request['budget']}, {request['state']}, month {request['month']}, "
            f"{len(baseline_all):,} listings eligible after budget and gift-suitability filters)"
        )
        complete = judged_ids <= judgments.keys() and all(
            len(ranking) == TOP_K for ranking in rankings.values()
        )
        if not complete:
            print("  Rankings include ungraded results. Review the listed product IDs before scoring.")
        for method, ranking in rankings.items():
            print(f"  {method}")
            for item in ranking:
                grade = judgments.get(item["product_id"], "ungraded")
                print(f"    {item['product_id']}  grade={grade}  ${item['price']:.2f}  {item['title'][:150]}")
            if complete:
                grades = [judgments[item["product_id"]] for item in ranking]
                ideal = sorted((judgments[item_id] for item_id in judged_ids), reverse=True)[:TOP_K]
                hits = sum(grade >= 1 for grade in grades)
                max_gain = discounted_gain(ideal)
                ndcg = discounted_gain(grades) / max_gain if max_gain else 0
                print(f"    Relevant in top five: {hits}/{TOP_K}. Pooled nDCG@5: {ndcg:.2f}.")


def check_state_and_month(data_folder, categories_by_id):
    scopes = [(12, "CA"), (6, "CA"), (12, "NY")]
    rows = [
        {
            product["product_id"]: product
            for product in load_walmart_products(
                data_folder, month=month, state=state, categories_by_id=categories_by_id
            )
        }
        for month, state in scopes
    ]
    candidates = [
        product_id for product_id, product in rows[0].items()
        if product.get("category") == "Camping and Outdoor Recreation"
    ]
    for product_id in candidates:
        records = [scope[product_id] for scope in rows]
        values = [record.get("popularity_score") for record in records]
        if None in values:
            continue
        if values[0] != values[1] and values[0] != values[2]:
            assert [
                (record["trend_month"], record["trend_state"]) for record in records
            ] == scopes
            assert all(record["trend_scope"] == "category_state_month" for record in records)
            print(f"\nSame Walmart item's camping category trend (item {product_id})")
            for (month, state), score in zip(scopes, values):
                print(f"  {state}, month {month}: {score:.4f}")
            return
    raise AssertionError("Could not verify state and month differences in the camping trend.")


def check_delivery_rules():
    # Synthetic shipping only, since the supplied catalog has no live ETA.
    item = {"title": "Camping lantern", "price": 30, "interest_tags": ["camping"]}
    products = [
        {**item, "product_id": "confirmed", "available": True, "delivery_date": "2026-12-18"},
        {**item, "product_id": "unverified", "popularity_score": 1.0},
        {**item, "product_id": "late", "available": True, "delivery_date": "2026-12-19"},
        {**item, "product_id": "sold-out", "available": False, "delivery_date": "2026-12-17"},
        {**item, "product_id": "over-budget", "price": 65, "available": True, "delivery_date": "2026-12-17"},
    ]
    request = {"interests": ["camping"], "budget": 60, "delivery_by": "2026-12-18"}
    strict = recommend(products, request)
    preview = recommend(products, request, allow_unknown_delivery=True)
    assert [(product["product_id"], product["delivery_status"]) for product in strict] == [
        ("confirmed", "confirmed")
    ]
    assert [(product["product_id"], product["delivery_status"]) for product in preview] == [
        ("confirmed", "confirmed"),
        ("unverified", "unknown"),
    ]
    print("\nSynthetic checks passed for budget, stock, deadline and unverified delivery.")


def check_snapshot_delivery(data_folder):
    request = {**SCENARIOS[0]["request"], "delivery_by": "2026-12-18"}
    preview = recommend_walmart(data_folder, request, limit=TOP_K)
    strict = recommend_walmart(
        data_folder, request, limit=TOP_K, allow_unknown_delivery=False
    )
    assert preview and all(product["delivery_status"] == "unknown" for product in preview)
    assert all(product["availability_status"] == "unknown" for product in preview)
    assert not strict
    print(f"Catalog preview produced {len(preview)} items with unverified delivery. Strict search produced zero.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "data_folder", nargs="?", type=Path, default=DATA_DIR,
        help="Data folder with the Walmart catalog, category trends and Person 2 full tag JSON",
    )
    arguments = parser.parse_args()
    print("Standalone benchmark with the bundled Walmart snapshot and Person 2 gift tags.")
    categories_by_id = check_catalog_coverage(arguments.data_folder)
    check_delivery_rules()
    check_snapshot_delivery(arguments.data_folder)
    check_state_and_month(arguments.data_folder, categories_by_id)
    evaluate_rankings(arguments.data_folder, catalog_size=len(categories_by_id))
