"""Load the group's historical Walmart catalog and Nisha's trend scores."""

import csv
import json
from math import isfinite
from pathlib import Path
import re


TREND_WEIGHTS = {
    "historical": 0.40,
    "seasonal": 0.25,
    "regional": 0.15,
    "current": 0.20,
}

NARROW_WALMART_ROOTS = {
    "arts crafts sewing": "Arts and Crafts",
    "auto tires": "Automotive Accessories",
    "baby": "Baby Products",
    "books": "Books",
    "clothing": "Clothing",
    "collectibles": "Collectibles",
    "home improvement": "Tools and Home Improvement",
    "household essentials": "Household Supplies",
    "jewelry": "Jewelry",
    "movies tv shows": "Movies and TV",
    "music": "Music",
    "office supplies": "Office and School Supplies",
    "pets": "Pet Supplies",
    "toys": "Toys and Dolls",
}

# Match product-type phrases in Walmart's category names or titles. Specific
# accessories precede product families to avoid giving a case a handset score.
CATEGORY_PATTERNS = {
    "Phone Accessories": r"phone cases?|cell phone accessories|phone mounts?|screen protectors?|iphone skins?|iphone cases?|galaxy cases?|mobile phone chargers?",
    "Gaming Accessories": r"gaming controllers?|gaming headsets?|gamepad|joy con|racing wheels?|xbox controllers?|playstation controllers?",
    "Computer Accessories": r"keyboards?|mouse pads?|computer mouse|wireless mouse|desk mats?|webcams?|laptop stands?|computer cables|laptop bags?|cooling fans?|heatsinks?",
    "Electronic Accessories": r"usb cables?|power adapters?|usb adapters?|hdmi cables?|rechargeable batteries|surge protectors?|ac adapters?|ring lights?",
    "Pet Supplies": r"pet supplies|dog bowls?|cat bowls?|dog beds?|cat beds?|pet mats?|pet warm jackets?|dog toys|dog collars?|dog potty|hamster cages?|dog crates?|cat doors?|bird supplies",
    "Baby Products": r"baby products|baby bibs?|baby bottles?|toddler feeding|breastfeeding|baby sensory toys|infant (?:bodysuits?|creepers?)|burp cloths?",
    "Automotive Accessories": r"replacement auto parts|brake (?:pads?|rotors?)|oil filters?|car tires?|season tires|atv tires?|car audio|car headlights?|auto parts|seat covers?|car audio|side view mirrors|car floor mats?",
    "Tools and Home Improvement": r"replacement (?:dryer|drum|motor)? ?(?:parts?|pulleys?)|idler pulleys?|drum slides?|push rods?|led holders?|dryer idler|plumbing tools|toilet seats?|power drills?|pvc pipes?|tool sets?|door hardware|wall plates|electrical boxes|screw hooks?|hand saws?",
    "Gift Cards": r"gift cards?",
    "Headphones and Earbuds": r"headphones?|earbuds?|bluetooth headsets?|bluetooth earpieces?|earphones?",
    "Speakers and Audio": r"bluetooth speakers?|portable speakers?|soundbars?|stereo receivers?",
    "Cameras and Photography": r"digital cameras?|security cameras?|camera lenses?|photo studio|photo studio backgrounds|camera tripods?",
    "Smartwatches and Wearables": r"smart ?watches?|fitness trackers?|apple watch|fitbit",
    "Gaming Consoles": r"gaming consoles?|nintendo switch consoles?|playstation consoles?|xbox consoles?",
    "Video Games": r"video games?|nintendo switch games?|xbox games?|playstation games?",
    "Computers and Tablets": r"laptops?|macbook|ipads?|tablet computers?|desktop pcs?|desktop computers?|chromebooks?",
    "Smartphones": r"smartphones?|unlocked phones?|unlocked cell phones?",
    "TVs and Home Entertainment": r"smart tvs?|televisions?|media streamers?|home theaters?|projector screens?",
    "Bags and Wallets": r"handbags?|purses?|backpacks?|wallets?|crossbody bags?|tote bags?",
    "Eyewear": r"sunglasses|reading glasses|eye glasses|eyeglasses",
    "Watches": r"wristwatches|wrist watches?|sport watches|quartz watches|analog watches",
    "Jewelry": r"necklaces?|pendants?|earrings?|jewelry(?! (?:box|organizer|organization))|(?:engagement|wedding|birthday|promise|birthstone|signet|anniversary) rings?",
    "Footwear": r"sandals?|slippers?|sneakers?|boots?|shoes?|clogs?|flip flops?",
    "Fashion Accessories": r"baseball caps?|dad hats?|golf hats?|beanies?|scarves|fashion accessories|hair headbands|scrunchies",
    "Clothing": r"t shirts?|tshirts?|sweatshirts?|hoodies?|blouses?|dresses|dress|leggings|(?:tank|womens?|women s|men s|buckle cropped) tops?|tank top|sweaters?|bodysuits?|clothing|jeans|shorts|sports bras?|swimwear|tunics?|rain pants|crewnecks?|(?:mens?|womens?|work|golf|button down) shirts?",
    "Fragrances": r"perfumes?|eau de (?:parfum|toilette)|cologne|body mist",
    "Beauty Tools": r"makeup brushes|makeup tools|nail clippers?|beauty sponges?|makeup mirror|makeup applicators?",
    "Makeup": r"eyeliners?|makeup|mascara|lipsticks?|press on nails|nail polish|holographic glitter flakes",
    "Skincare": r"skincare|sunscreens?|facial moisturizers?|face creams?|face serums?|facial cleansers?",
    "Haircare": r"shampoos?|hair conditioners?|hair dryers?|hair serums?|hair masks?",
    "Personal Care": r"deodorants?|antiperspirants?|toothbrush(?:es)?|toothpaste|incontinence",
    "Bath and Body": r"body oils?|bath bombs?|body lotion|body creams?|bath salts|body wash|bar soap",
    "Bedding and Blankets": r"duvet covers?|comforter sets?|bedding|pillow ?cases?|bed sheets?|mattress sheets?|throw blankets?",
    "Candles and Home Fragrance": r"candles?|tea lights?|reed diffusers?|wax warmers?",
    "Home Organization": r"jewelry (?:organization|organizers?|boxes)|storage (?:bins?|racks?|baskets?)|closet organizers?|drawer organizers?",
    "Furniture": r"outdoor furniture|patio furniture|patio dining sets?|patio conversation sets?|bed frames?|arm ?chairs?|accent chairs?|bar stools?|night stands?|sofas?|bookshelves|dining tables?|mattresses|pouf",
    "Home Lighting": r"desk lamps?|floor lamps?|table lamps?|ceiling lamps?|light fixtures?|wall sconces?",
    "Home Decor": r"wall (?:art|decor|decals?)|framed (?:posters?|prints?)|canvas prints?|poster prints?|art prints?|area rugs?|tapestries|decorative pillows?|window curtains?|wall stickers?|moon wallpaper|wallpaper",
    "Kitchen Appliances": r"coffee makers?|espresso machines?|air fryers?|blenders?|slow cookers?|stand mixers?|rice cookers?|toasters?|electric kettles?",
    "Cookware and Bakeware": r"cookware|bakeware|baking sheets?|baking pans?|cake pans?|frying pans?|skillets?|dutch ovens?|grill tool sets?",
    "Drinkware": r"water bottles?|tumblers?|wine glasses|coffee mugs?|travel mugs?|drinkware",
    "Kitchen and Dining Accessories": r"kitchen towels?|tablecloths?|table linens?|stainless steel spoons?|cutting boards?|cutlery|flatware|stoneware bowls?|serving bowls?|dinnerware|kitchen utensils?",
    "Household Supplies": r"laundry detergents?|laundry pods|pest control|fabric softener|paper towels?|shoe polish|household essentials|shower curtains?|cleaning towels?",
    "Fitness Equipment": r"resistance bands?|yoga mats?|dumbbells?|kettlebells?|workout benches|foam rollers?|exercise bikes?",
    "Camping and Outdoor Recreation": r"camping (?:chairs?|tents?|lanterns?|stoves?|hammocks?|sleeping bags?)|sleeping bags?|hiking poles?|headlamps?|portable lanterns?|backpacking stoves?|hand warmers?",
    "Sports Equipment": r"baseball (?:gloves?|bats?|gear)|golf clubs?|golf balls?|sports equipment|tennis rackets?|basketballs?|soccer balls?|gymnastics grips?|wrist sweatbands?",
    "Gardening Supplies": r"gardening tools?|garden gloves?|flower pots?|plant pots?|potting soils?|garden hoses?|lawn mower blades?|fertili[sz]er",
    "Board Games": r"board games?|family party games?|tabletop games?",
    "Puzzles": r"jigsaw puzzles?|piece puzzles?|puzzle games?|rubik s cube",
    "Building Sets": r"building sets?|building blocks?|lego",
    "Collectibles": r"collectible (?:plush|figures?|toys?)|funko pop|trading cards?",
    "Science and Educational Kits": r"science kits?|science experiments?|stem kits?|educational kits?",
    "Toys and Dolls": r"action figures?|dolls?|sensory toys?|sand toys?|blind bag toys?|toddler toys?|magnetic drawing boards?",
    "Arts and Crafts": r"arts? (?:and )?crafts|acrylic paint|sketch ?books?|watercolou?r|paint markers?|drawing pencils?|doodle pads?|art supplies|sewing kits?|scrapbooks?|craft (?:kits?|supplies)|junk journals?|fabric|stamping|leather crafting",
    "Musical Instruments": r"acoustic guitars?|electric guitars?|ukuleles?|guitar strings?|digital pianos?|drum sets?|musical instruments",
    "Books": r"hardcovers?|paperbacks?|pre owned books|short story books|audiobooks?|novels?|(?:kids|all) books",
    "Movies and TV": r"blu ray|tv shows on dvd|dvd|complete series",
    "Music": r"audio cd|music cd|vinyl records?",
    "Coffee and Tea": r"ground coffee|coffee beans|tea bags?|green tea|coffee pods?",
    "Chocolates and Candy": r"chocolates?|gummy candy|candies|candy|truffles",
    "Food Gift Baskets": r"food gift baskets?|gourmet gift baskets?|fruit baskets?|assorted snack baskets?",
    "Snacks and Food": r"protein bars?|granola bars?|vanilla extract|food coloring|cookies|potato chips|snack packs?",
    "Other Beverages": r"energy drinks?|sparkling water|soft drinks?|soda cans?|fruit juice",
    "Office and School Supplies": r"notebooks?|(?:weekly|daily|monthly) planners?|calendars?|ballpoint pens?|folders?|label makers?",
    "Health and Wellness": r"vitamin supplements?|probiotics?|protein powders?|blood pressure monitors?|daily living aids|sleep masks?",
    "Seasonal Decorations": r"christmas (?:ornaments?|decorations?)|string lights?|character ornaments?|holiday decorations|halloween decorations",
    "Party Supplies": r"party (?:decorations?|tableware|treat bags?)|wedding favo[u]?rs|card packs?|wrapping paper",
    "Flowers and Floral Gifts": r"flower bouquets?|floral bouquets?|fresh roses",
}

COMPILED_CATEGORY_PATTERNS = tuple(
    (category, re.compile(r"\b(?:" + pattern + r")\b"))
    for category, pattern in CATEGORY_PATTERNS.items()
)


def _normalized(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def _float(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if isfinite(result) and result >= 0 else None


def _read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)


def _month(value):
    if value in (None, ""):
        return None
    try:
        month = int(str(value).strip())
    except ValueError as exc:
        raise ValueError("month must be an integer between 1 and 12") from exc
    if not 1 <= month <= 12:
        raise ValueError("month must be an integer between 1 and 12")
    return month


def _state(value):
    if value in (None, ""):
        return None
    state = str(value).strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", state):
        raise ValueError("state must be a two-letter code such as CA")
    return state


def _taxonomy(path):
    with path.open(encoding="utf-8-sig") as handle:
        taxonomy = json.load(handle)
    return {
        _normalized(category): category
        for categories in taxonomy.values()
        for category in categories
    }


def _keyword_category(value, canonical_categories):
    normalized = _normalized(value)
    if not normalized:
        return ""
    for category, pattern in COMPILED_CATEGORY_PATTERNS:
        if pattern.search(normalized) and _normalized(category) in canonical_categories:
            return category
    return ""


def _classify(row, override, canonical_categories):
    if override is not None:
        if not override:
            return "", "teammate_unclassified"
        category = canonical_categories.get(_normalized(override))
        if category:
            return category, "teammate"
        raise ValueError(f"Unknown standard_category {override!r} for Walmart item {row['product_id']!r}")

    leaf = row.get("category_name", "")
    category = canonical_categories.get(_normalized(leaf)) or _keyword_category(leaf, canonical_categories)
    if category:
        return category, "walmart_category"

    root = _normalized(row.get("root_category_name", ""))
    category = NARROW_WALMART_ROOTS.get(root)
    if category and _normalized(category) in canonical_categories:
        return category, "walmart_root"

    short_title = row["product_name"].split("|", 1)[0]
    category = _keyword_category(short_title, canonical_categories)
    if category:
        return category, "title_keyword"
    return "", "unmapped"


class _CategoryTrends:
    """Keep the published joins and each independent aggregation dimension."""

    def __init__(self, path):
        self.exact = {}
        self.base = {}
        self.seasonal = {}
        self.regional = {}
        for row in _read_csv(path):
            category = row["standard_category"]
            month = int(row["month"])
            state = row["state"]
            signals = {
                name: _float(row[f"{name}_score"])
                for name in TREND_WEIGHTS
            }
            score = _float(row.get("popularity_score"))
            if score is not None:
                self.exact[(category, month, state)] = (
                    score,
                    _float(row.get("available_weight")),
                    tuple(name for name, value in signals.items() if value is not None),
                )
            for name in ("historical", "current"):
                if signals[name] is not None:
                    self.base.setdefault(category, {})[name] = signals[name]
            if signals["seasonal"] is not None:
                self.seasonal[(category, month)] = signals["seasonal"]
            if signals["regional"] is not None:
                self.regional[(category, state)] = signals["regional"]

    def lookup(self, category, month, state):
        scope = "unavailable"
        used_month, used_state = None, None
        exact = self.exact.get((category, month, state))
        if exact is not None:
            score, weight, signals = exact
            scope = "category_state_month"
            used_month, used_state = month, state
        else:
            available = self.base.get(category, {}).copy()
            seasonal = self.seasonal.get((category, month))
            regional = self.regional.get((category, state))
            if seasonal is not None:
                available["seasonal"] = seasonal
                used_month = month
            if regional is not None:
                available["regional"] = regional
                used_state = state
            signals = tuple(name for name in TREND_WEIGHTS if name in available)
            weight = sum(TREND_WEIGHTS[name] for name in signals)
            score = sum(available[name] * TREND_WEIGHTS[name] for name in signals) / weight if weight else None
            if used_month is not None and used_state is not None:
                scope = "category_state_month"
            elif used_month is not None:
                scope = "category_month"
            elif used_state is not None:
                scope = "category_state"
            elif score is not None:
                scope = "category_national"

        return {
            "popularity_score": min(score / 100, 1.0) if score is not None else None,
            "trend_scope": scope,
            "trend_available_weight": min(weight, 1.0) if weight is not None and score is not None else None,
            "trend_month": used_month,
            "trend_state": used_state,
            "trend_signals": list(signals),
        }


def load_walmart_products(data_folder, *, month=None, state=None, categories_by_id=None):
    """Adapt the group's supplied product rows for the recommendation engine.

    `data_folder` contains the trend and taxonomy files and the Walmart CSV.
    The Walmart CSV can also live in the original Optional_Walmart_Data folder.
    `categories_by_id` optionally supplies reviewed taxonomy labels. Month and
    state can be omitted to use only available dimensions in the trend scores.
    """
    folder = Path(data_folder)
    month, state = _month(month), _state(state)
    categories_by_id = categories_by_id or {}
    taxonomy = _taxonomy(folder / "gift_taxonomy.json")
    trends = _CategoryTrends(folder / "product_trend_scores.csv")
    walmart_file = folder / "walmart_combined.csv"
    if not walmart_file.exists():
        walmart_file = folder / "Optional_Walmart_Data" / "walmart_combined.csv"

    products = []
    seen = set()
    for row in _read_csv(walmart_file):
        product_id = row["product_id"].strip()
        title = row["product_name"].strip()
        if not product_id or not title or product_id in seen:
            continue
        seen.add(product_id)
        category, provenance = _classify(row, categories_by_id.get(product_id), taxonomy)
        rating = _float(row.get("rating_stars"))
        reviews = _float(row.get("review_count"))
        products.append({
            "product_id": product_id,
            "title": title,
            "category": category,
            "standard_category": category,
            "category_provenance": provenance,
            "price": _float(row.get("final_price")),
            "rating": rating if rating is not None and rating <= 5 else None,
            "review_count": int(reviews) if reviews is not None else None,
            "source": row.get("source"),
            "timestamp": row.get("timestamp") or None,
            "brand": row.get("brand") or None,
            "description": row.get("description") or "",
            "url": row.get("url") or None,
            "image_url": row.get("main_image") or None,
            "walmart_category": row.get("category_name") or None,
            "walmart_root_category": row.get("root_category_name") or None,
            **trends.lookup(category, month, state),
        })
    return products
