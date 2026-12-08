"""Load the authoritative Walmart gift tags supplied by Person 2."""

import json
from pathlib import Path


TEAM_TAGS_FILENAME = "walmart_full_tags_by_id.json"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key {key!r} in {TEAM_TAGS_FILENAME}")
        result[key] = value
    return result


def load_team_tags(data_folder):
    """Return tags keyed by Walmart product ID, or None if no file exists."""
    path = Path(data_folder) / TEAM_TAGS_FILENAME
    try:
        with path.open(encoding="utf-8-sig") as handle:
            records = json.load(handle, object_pairs_hook=_unique_object)
    except FileNotFoundError:
        return None

    if not isinstance(records, dict):
        raise ValueError(f"{path.name} must contain an object keyed by product ID")

    for product_id, tags in records.items():
        if not product_id or product_id != product_id.strip() or not isinstance(tags, dict):
            raise ValueError(f"Invalid gift-tag record for product ID {product_id!r}")
        for name in ("interest_tags", "occasion_tags"):
            values = tags.get(name)
            if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.strip() for value in values
            ):
                raise ValueError(f"{name} for product ID {product_id!r} must be an array of tags")
        if "gift_suitable" not in tags or (
            tags["gift_suitable"] is not None and not isinstance(tags["gift_suitable"], bool)
        ):
            raise ValueError(f"gift_suitable for product ID {product_id!r} must be true, false, or null")
        if "standard_category" in tags and not isinstance(tags["standard_category"], str):
            raise ValueError(f"standard_category for product ID {product_id!r} must be a string when present")

    return records
