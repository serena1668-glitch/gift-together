"""Part 3, Step 2: pick the demo ZIPs and the ~100 Walmart items worth looking up.

Runs Qian's recommender for likely demo scenarios (limit=20 each), adds the
item IDs hardcoded in evaluate_walmart.py, de-duplicates, and writes:

  demo_item_ids.txt   one Walmart product_id per line
  demo_scope.json     ZIPs, scenarios, and which scenarios surfaced each item

Usage:  python -X utf8 build_demo_scope.py
"""

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
# Qian's engine and data/ sit next to this file locally, or one folder up in the repo.
ROOT = HERE if (HERE / "data").exists() else HERE.parent
sys.path.insert(0, str(ROOT))

from walmart_recommender import DATA_DIR, recommend_walmart  # noqa: E402
LIMIT = 20

ZIPS = [
    {"zip": "94720", "place": "Berkeley, CA", "state": "CA", "why": "Home base"},
    {"zip": "10001", "place": "New York, NY", "state": "NY", "why": "Dense, East Coast"},
    {"zip": "59601", "place": "Helena, MT", "state": "MT", "why": "Rural, likely slower delivery"},
]

SCENARIOS = {
    "camping_birthday_60_CA_dec": {"interests": ["camping"], "occasion": "birthday", "budget": 60, "state": "CA", "month": 12},
    "fitness_birthday_45_NY_jun": {"interests": ["fitness"], "occasion": "birthday", "budget": 45, "state": "NY", "month": 6},
    "coffee_holiday_30_IL_dec": {"interests": ["coffee"], "occasion": "holiday", "budget": 30, "state": "IL", "month": 12},
    "gaming_holiday_100_TX_dec": {"interests": ["gaming"], "occasion": "holiday", "budget": 100, "state": "TX", "month": 12},
    "music_holiday_75_NY_dec": {"interests": ["music"], "occasion": "holiday", "budget": 75, "state": "NY", "month": 12},
    "cooking_housewarming_50_CA_dec": {"interests": ["cooking", "baking"], "occasion": "housewarming", "budget": 50, "state": "CA", "month": 12},
    "pets_holiday_25_MT_dec": {"interests": ["pets"], "occasion": "holiday", "budget": 25, "state": "MT", "month": 12},
    "hiking_birthday_150_MT_dec": {"interests": ["hiking", "outdoors"], "occasion": "birthday", "budget": 150, "state": "MT", "month": 12},
}

# Hardcoded in evaluate_walmart.py (graded items for the two README scenarios).
EVALUATOR_IDS = [
    "110760419", "11934910718", "18624804934", "445135586", "5168146860",
    "6300319037", "810281308", "17165310799", "354367263", "146679226",
    "102751354", "103817713", "1049518582", "107185945", "1085691149",
    "17753772748", "5701064825", "874741590", "18421215143", "11443512718",
]


def main():
    sources = {}  # product_id -> list of scenario names (insertion-ordered)
    titles = {}
    for name, request in SCENARIOS.items():
        cards = recommend_walmart(DATA_DIR, request, limit=LIMIT)
        print(f"{name:34s} {len(cards):3d} items")
        for card in cards:
            sources.setdefault(card["product_id"], []).append(name)
            titles[card["product_id"]] = card["title"]
    for product_id in EVALUATOR_IDS:
        sources.setdefault(product_id, []).append("evaluate_walmart.py")

    ids = list(sources)
    (HERE / "demo_item_ids.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
    scope = {
        "zips": ZIPS,
        "scenarios": SCENARIOS,
        "items": [
            {"product_id": pid, "title": titles.get(pid), "sources": sources[pid]}
            for pid in ids
        ],
    }
    (HERE / "demo_scope.json").write_text(json.dumps(scope, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{len(ids)} unique items x {len(ZIPS)} ZIPs = {len(ids) * len(ZIPS)} lookups")


if __name__ == "__main__":
    main()
