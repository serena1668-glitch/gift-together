"""Local Gift Together application. Run with Python 3.10 or later."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from gift_recommender import _number, _tags
from product_matches import load_product_signals
from walmart_catalog import load_walmart_products
from team_tags import load_team_tags
from fulfillment import fresh_offers, metrics, estimate, offer_fields, DEMO_ZIPS
from walmart_recommender import recommend_walmart
from walmart_links import decision, similar_listing

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
CATALOG_DATA = ROOT / "app_catalog"
WEB = ROOT / "web"
DB = ROOT / "gift_together.sqlite3"
OCCASIONS = ("birthday", "holiday", "anniversary", "graduation", "housewarming", "wedding", "thank you", "just because")
STYLES = ("curious hobbyist", "everyday upgrader", "better together")
US_STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
METHODS = ("shipping","pickup","digital")
RETAILERS = {
    "www.walmart.com":("Walmart","/ip/"),"walmart.com":("Walmart","/ip/"),
    "business.walmart.com":("Walmart","/ip/"),"www.starbucks.com":("Starbucks","/gift/"),
    "www.nike.com":("Nike","/t/"),
}
BEAUTY_CATEGORIES = {"Makeup","Skincare","Fragrances","Bath and Body","Haircare","Beauty Tools"}
FASHION_CATEGORIES = {"Clothing","Footwear","Bags and Wallets","Jewelry","Fashion Accessories"}
THIRD_PARTY_PRODUCTS = {
    "Amazon":("www.amazon.com",r"/(?:dp|gp/product)/[A-Z0-9]{10}/?"),
    "Sephora":("www.sephora.com",r"/product/[^/]+-P[0-9]+/?"),
    "SHEIN":("us.shein.com",r"/[^/]+-p-[0-9]+\.html"),
}
MATCHED_OFFERS = {"164530785":{"Amazon":"https://www.amazon.com/dp/B00FFLY64U"}}

ASSETS = {"/":("index.html","text/html; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8"),
          "/app.js":("app.js","text/javascript; charset=utf-8"),"/shop.js":("shop.js","text/javascript; charset=utf-8"),
          "/brunch.webp":("brunch.webp","image/webp")}


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


@contextmanager
def database():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize():
    with database() as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, invite TEXT UNIQUE NOT NULL, details TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS members (
            token_hash TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id),
            role TEXT NOT NULL CHECK(role IN ('host','guest')), name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS gifts (
            event_id TEXT NOT NULL REFERENCES events(id), product_id TEXT NOT NULL,
            guest TEXT NOT NULL REFERENCES members(token_hash),
            status TEXT NOT NULL CHECK(status IN ('reserved','bought')), expires TEXT,
            PRIMARY KEY(event_id,product_id)
        );
        CREATE TABLE IF NOT EXISTS gift_notes (
            event_id TEXT NOT NULL, product_id TEXT NOT NULL, note TEXT NOT NULL,
            PRIMARY KEY(event_id,product_id),
            FOREIGN KEY(event_id,product_id) REFERENCES gifts(event_id,product_id) ON DELETE CASCADE
        );""")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue_member(db, event_id, role, name):
    token = secrets.token_urlsafe(24)
    db.execute("INSERT INTO members VALUES (?,?,?,?)",(token_hash(token),event_id,role,name))
    return token


def optional_json(name):
    file = DATA / name
    return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}


def retailer_for(url):
    if not isinstance(url,str):
        return None
    try:
        parsed = urlsplit(url)
        merchant = RETAILERS.get(parsed.netloc)
        if parsed.scheme == "https" and merchant and parsed.path.startswith(merchant[1]) and parsed.path != merchant[1]:
            return merchant[0]
    except ValueError:
        pass
    return None


@lru_cache(maxsize=1)
def walmart_link_overrides():
    return optional_json("walmart_product_links.json")


@lru_cache(maxsize=1)
def retailer_link_overrides():
    configured = optional_json("retailer_product_links.json")
    return configured if isinstance(configured,dict) else {}


def third_party_product_url(name, url):
    if not isinstance(url,str):
        return None
    host, path_pattern = THIRD_PARTY_PRODUCTS[name]
    try:
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.netloc == host and re.fullmatch(path_pattern,parsed.path):
            return parsed._replace(query="",fragment="").geturl()
    except ValueError:
        pass
    return None


def retailer_alternatives(item, query):
    key = item["product_id"]
    category = item.get("category") or catalog().get(key,{}).get("category")
    options = {"Amazon":"https://www.amazon.com/s?" + urlencode({"k":query})}
    if category in BEAUTY_CATEGORIES:
        options["Sephora"] = "https://www.sephora.com/search?" + urlencode({"keyword":query})
    if category in FASHION_CATEGORIES:
        words = " ".join(re.findall(r"[\w'-]+",query)) or category
        options["SHEIN"] = "https://us.shein.com/pdsearch/" + quote(words,safe="") + "/"

    saved = retailer_link_overrides().get(key,{})
    reviewed = MATCHED_OFFERS.get(key,{}) | (saved if isinstance(saved,dict) else {})
    links = []
    for name in THIRD_PARTY_PRODUCTS:
        if name in reviewed and reviewed[name] is None:
            continue
        direct = third_party_product_url(name,reviewed.get(name))
        url = direct or options.get(name)
        if url:
            links.append({"retailer":name,"url":url,"kind":"listing" if direct else "search"})
    return links


def shopping_links(item):
    source = item.get("url")
    retailer = retailer_for(source)
    if retailer != "Walmart":
        return {"url":source,"retailer":retailer,"search_url":None,"alternatives":[],
                "walmart_listing_status":"not_applicable"}
    listing,status,note = decision(DATA,item)

    # Keep model names in the first part of the title and drop long catalog suffixes.
    title = re.split(r"\s*\|\s*|\s+[–—]\s+",item["title"],maxsplit=1)[0]
    query = " ".join(title.split()[:12])[:140].strip(" ,;:-") or item["title"][:140]
    search_url = "https://www.walmart.com/search?" + urlencode({"q":query})
    return {"url":listing,"retailer":retailer,"search_url":search_url,
            "alternatives":retailer_alternatives(item,query),
            "walmart_listing_status":status,"walmart_listing_note":note,
            "walmart_similar_listing":similar_listing(DATA,item)}


def link_priority(item):
    if retailer_for(item.get("url"))!="Walmart":
        return 1
    return {"found":0,"unverified":2,"unavailable":3}[decision(DATA,item)[1]]


@lru_cache(maxsize=1)
def active_tags():
    """The full team tags take precedence over supplemental demo tags."""
    team = load_team_tags(CATALOG_DATA)
    if team is None:
        raise FileNotFoundError("Missing full-catalog team tags; rerun the notebook data cells.")
    extras = optional_json("catalog_tags.json")
    return {**extras, **{key: {**value, "standard_category": value.get("standard_category") or ""}
                          for key, value in team.items()}}


def category_overrides():
    # Missing/blank team category is intentional, not an invitation to infer one.
    return {key: value.get("standard_category") or "" for key, value in active_tags().items()
            if "standard_category" in value}


def gift_eligible(product_id):
    return product_id in catalog() and active_tags().get(product_id, {}).get("gift_suitable") is not False


@lru_cache(maxsize=1)
def catalog():
    return {
        item["product_id"]:item for item in load_walmart_products(CATALOG_DATA, categories_by_id=category_overrides())
        if retailer_for(item["url"]) and _number(item["price"]) is not None
    }


def authorized_cart_url(url):
    if not isinstance(url,str):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https":
            return None
        if parsed.netloc == "goto.walmart.com" and parsed.path.startswith("/c/"):
            destination = parse_qs(parsed.query).get("u",[""])[0]
        else:
            destination = url
        target = urlsplit(destination)
        if target.scheme == "https" and target.netloc == "affil.walmart.com" and target.path == "/cart/addToCart":
            if parse_qs(target.query).get("items"):
                return url
    except ValueError:
        pass
    return None


def shop_item(item):
    keys = ("product_id","title","price","url","category","rating","review_count",
            "popularity_score","trend_scope","trend_signals","category_provenance")
    result = {key:item.get(key) for key in keys}
    result["gift_suitable"] = active_tags().get(item["product_id"],{}).get("gift_suitable")
    result.update(shopping_links(item))
    try:
        image = urlsplit(item.get("image_url") or "")
        if image.scheme == "https" and image.netloc == "i5.walmartimages.com":
            result["image_url"] = image.geturl()
    except ValueError:
        pass
    return result


@lru_cache(maxsize=48)
def popular_catalog(state, month):
    items = [item for item in load_walmart_products(CATALOG_DATA,state=state,month=month,categories_by_id=category_overrides())
             if gift_eligible(item["product_id"])]
    items.sort(key=lambda row: (row["popularity_score"] is None,-(row["popularity_score"] or 0),
        -(row["rating"] or 0),-(row["review_count"] or 0),row["title"].casefold(),row["product_id"]))
    return items


def zip_field(data):
    zip_code = required_text(data,"zip",5)
    if zip_code and not re.fullmatch(r"\d{5}",zip_code):
        raise APIError(400,"Enter a five-digit ZIP code.")
    return zip_code


def zip_offers(zip_code):
    return fresh_offers(DATA / "fulfillment_by_zip.json", zip_code)


def fulfillment_summary(zip_code, offers):
    return {"zip":zip_code,"checked_count":len(offers),
            "demo_zip":zip_code in DEMO_ZIPS}


def shop_results(data):
    state = required_text(data,"state",2).upper()
    month, offset = data.get("month"), data.get("offset",0)
    if state not in US_STATES or type(month) is not int or not 1 <= month <= 12:
        raise APIError(400,"Choose a destination state and shopping month.")
    if type(offset) is not int or offset < 0:
        raise APIError(400,"Choose a valid page of products.")
    category = required_text(data,"category",100)
    search = required_text(data,"search",100).casefold()
    zip_code = zip_field(data)
    offers = zip_offers(zip_code)
    items = [dict(item, **metrics(offers.get(item["product_id"],{})))
             for item in popular_catalog(state,month)
             if offers.get(item["product_id"],{}).get("available") is not False]
    items.sort(key=lambda row: (row["popularity_score"] is None,-(row["popularity_score"] or 0),
        -(row["rating"] or 0),-(row["review_count"] or 0),row["title"].casefold(),row["product_id"]))
    items.sort(key=link_priority)  # stable: popularity ordering remains within each link-status group
    categories = sorted({item["category"] or "Other gifts" for item in items if data.get("verified_only") is not True or link_priority(item)==0})
    matching = [item for item in items
                if (not category or (item["category"] or "Other gifts") == category)
                and (not search or all(word in item["title"].casefold() for word in search.split()))
                and (data.get("verified_only") is not True or link_priority(item)==0)]
    return {"categories":categories,"total":len(matching),
            "items":[dict(shop_item(item), **offer_fields(offers.get(item["product_id"]),zip_code))
                     for item in matching[offset:offset+24]], "fulfillment":fulfillment_summary(zip_code,offers)}


def cart_items(data, db, token):
    ids = data.get("ids")
    if not isinstance(ids,list) or len(ids)>75 or not all(isinstance(key,str) and len(key)<=80 for key in ids):
        raise APIError(400,"The cart must contain at most 75 product IDs.")
    direct_links = optional_json("walmart_cart_links.json")
    notes = {}
    if token:
        record = member(db,token)
        if record["role"] == "guest":
            notes = {row["product_id"]:row["note"] for row in outstanding(db,record["event_id"]) if row["guest"] == record["token_hash"]}
    result = []
    for key in dict.fromkeys(ids):
        if key not in catalog():
            continue
        item = shop_item(catalog()[key])
        # A retired or manually remapped listing must not reuse an old cart offer.
        old_cart_url = direct_links.get(key) if key not in walmart_link_overrides() and item["url"] and item.get("walmart_listing_status")=="found" else None
        result.append(dict(item,cart_url=authorized_cart_url(old_cart_url),gift_note=notes.get(key)))
    return result


@lru_cache(maxsize=1)
def verified_signals():
    matches = optional_json("verified_matches.json")
    if not matches:
        return {}
    sources = {name:DATA / f"{name}_product_scores.csv" for name in ("amazon","google")}
    return load_product_signals(catalog().values(), verified_matches=matches,
        amazon_path=sources["amazon"] if sources["amazon"].exists() else None,
        google_path=sources["google"] if sources["google"].exists() else None)


def member(db, token, role=None):
    record = db.execute("SELECT * FROM members WHERE token_hash=?",(token_hash(token),)).fetchone()
    if record is None:
        raise APIError(401,"Open your event or guest invite to continue.")
    if role and record["role"] != role:
        raise APIError(403,"This action is available to the " + role + " only.")
    return record


def outstanding(db, event_id):
    return db.execute("""SELECT gifts.*, gift_notes.note FROM gifts LEFT JOIN gift_notes USING(event_id,product_id)
        WHERE gifts.event_id=? AND (status='bought' OR expires>?) ORDER BY status, product_id""",
        (event_id,stamp())).fetchall()


def required_text(data, key, size, fallback=""):
    value = data.get(key,fallback)
    if not isinstance(value,str) or len(value.strip()) > size:
        raise APIError(400,f"Check the {key.replace('_',' ')} field.")
    return value.strip()


def date_field(data,key):
    value = required_text(data,key,10)
    if value:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError:
            raise APIError(400,"Choose a valid date.") from None
    return value


def event_details(data):
    title = required_text(data,"title",80)
    host = required_text(data,"host",50)
    organizer = required_text(data,"organizer",50) or host
    occasion = required_text(data,"occasion",24)
    style = required_text(data,"style",24)
    if not title or not host or occasion not in OCCASIONS or style not in (*STYLES,""):
        raise APIError(400,"Enter an event name, a recipient, and a valid occasion.")
    clues = data.get("clues",[])
    if not isinstance(clues,list) or not all(isinstance(clue,dict) for clue in clues) or len(clues)>60:
        raise APIError(400,"Add up to 60 gifts and clues in total.")
    guests = data.get("guest_count",0)
    if guests in ("",None):
        guests = 0
    if isinstance(guests,bool) or not str(guests).isdigit() or not 0 <= int(guests) <= 1000:
        raise APIError(400,"Enter an expected guest count from 0 to 1,000.")
    valid = []
    seen_products = set()
    for clue in clues:
        hint = required_text(clue,"hint",120)
        product = required_text(clue,"product_id",80)
        interests = required_text(clue,"interests",100)
        if not hint and not product:
            continue
        if product:
            if not gift_eligible(product):
                raise APIError(400,"Choose an eligible product from the catalog.")
            if product in seen_products:
                raise APIError(400,"Add each exact gift only once.")
            seen_products.add(product)
        valid.append({"hint":hint or catalog()[product]["title"][:120],"product_id":product,"interests":interests})
    return {"title":title,"host":host,"organizer":organizer,"occasion":occasion,"style":style,"clues":valid,"guest_count":int(guests),
            "date":date_field(data,"date"),"listed":data.get("listed") is True,
            "note":required_text(data,"note",320),"interests":required_text(data,"interests",150)}


def search_events(db, data):
    query = required_text(data,"query",100).casefold()
    if len(query)<2:
        raise APIError(400,"Enter at least two characters of an event name, host, or ID.")
    matches = []
    for row in db.execute("SELECT * FROM events ORDER BY rowid DESC"):
        details = json.loads(row["details"])
        exact_id = query == row["id"].casefold()
        organizer = details.get("organizer") or details["host"]
        if exact_id or (details.get("listed") and (query in organizer.casefold() or query in details["title"].casefold())):
            matches.append({"id":row["id"],"title":details["title"],"host":organizer,
                            "date":details.get("date",""),"invite":row["invite"]})
            if len(matches) == 20:
                break
    return matches


def clue_suggestions(data):
    details = event_details({**data,"clues":[]})
    budget = _number(data.get("clue_budget"))
    if budget is None or not 1 <= budget <= 10000:
        raise APIError(400,"Enter a clue budget between $1 and $10,000.")
    interests = _tags(details["interests"])
    month = date.fromisoformat(details["date"]).month if details["date"] else date.today().month
    items = recommend_walmart(CATALOG_DATA,{"budget":budget,"interests":sorted(interests),
      "occasion":details["occasion"],"month":month},limit=sys.maxsize,tags_by_id=active_tags())
    items.sort(key=link_priority)
    result = []
    seen_categories = set()
    for item in items:
        item_tags = _tags(item["interest_tags"]) | _tags(item["category"])
        if item["product_id"] not in catalog() or (interests and not interests & item_tags):
            continue
        category = item["category"] or "Other gifts"
        if category in seen_categories:
            continue
        seen_categories.add(category)
        interest = sorted(interests & item_tags)
        if not interest:
            interest = sorted(item_tags - set(STYLES))[:1]
        if interest:
            hint = {
                "coffee":"Something for my next coffee break",
                "camping":"Something useful for my next camping trip",
                "hiking":"Something I can take on the trail",
                "fitness":"Something to try in my workout routine",
                "baking":"Something for my next baking project",
                "reading":"Something for a cozy afternoon of reading",
            }.get(interest[0],"Surprise me with a gift related to " + interest[0])
        else:
            hint = "Surprise me with something from " + category
        if details["occasion"] in ("birthday","holiday"):
            hint += " for my " + details["occasion"]
        result.append({"hint":hint,"interests":", ".join(interest),"product_id":item["product_id"],
                       "title":item["title"],"category":category,"popularity_score":item["popularity_score"]})
        if len(result)==3:
            break
    return result


def event_view(db, record):
    event = db.execute("SELECT * FROM events WHERE id=?",(record["event_id"],)).fetchone()
    result = {"role":record["role"],"id":event["id"],"event":json.loads(event["details"]),"name":record["name"]}
    if record["role"] == "host":
        result["invite"] = event["invite"]
    else:
        activity = []
        for row in outstanding(db,record["event_id"]):
            item = catalog().get(row["product_id"],{})
            mine = row["guest"] == record["token_hash"]
            links = shopping_links(item) if mine and item else {}
            activity.append({"product_id":row["product_id"],"title":item.get("title","Previously listed gift"),
              "status":row["status"],"mine":mine,"gift_note":row["note"] if mine else None,**links})
        result["activity"] = activity
    return result


def recommend_for_guest(db, record, data):
    details = event_view(db,record)["event"]
    index = data.get("clue")
    if index is not None and (type(index) is not int or not 0 <= index < len(details["clues"])):
        raise APIError(400,"Select a current gift clue.")
    clue = details["clues"][index] if index is not None else {}
    exact_ids = {c["product_id"] for c in details["clues"] if c.get("product_id")}
    exact_only = data.get("exact_only") is True
    state = required_text(data,"state",2).upper()
    zip_code = zip_field(data)
    budget = _number(data.get("budget"))
    deadline = date_field(data,"deadline")
    method = required_text(data,"method",12,"any")
    if method not in (*METHODS,"any"):
        raise APIError(400,"Choose a delivery method.")
    trend_month = data.get("month") or None
    if state not in US_STATES or budget is None or not 1 <= budget <= 10000:
        raise APIError(400,"Enter a US state and a budget from $1 to $10,000.")
    if trend_month is not None and (type(trend_month) is not int or not 1 <= trend_month <= 12):
        raise APIError(400,"Select a valid trend month.")
    selected_interests = _tags(required_text(data,"refine",150)) or _tags(clue.get("interests")) or _tags(details["interests"])
    interests = sorted(selected_interests)
    request = {"budget":budget,"state":state,"month":trend_month,
               "delivery_by":deadline,"interests":interests,"occasion":details["occasion"]}
    tags = active_tags()
    known_methods = optional_json("catalog_methods.json")
    offers = zip_offers(zip_code)
    fulfillment = {}
    for item_id, offer in offers.items():
        # Keep negative stock evidence even for a different delivery method.
        methods = offer.get("methods",[])
        unavailable = offer.get("available") is False or (
            offer.get("available") is True and method != "any" and method not in methods)
        arrival,_ = estimate(offer,method)
        fulfillment[item_id] = {**offer, "available":False if unavailable else offer.get("available"),
                                "delivery_date":arrival}
    overrides = {key:metrics(offer) for key,offer in offers.items() if offer.get("available") is True}
    products = recommend_walmart(CATALOG_DATA,request,limit=sys.maxsize,
        tags_by_id=tags,product_signals_by_id=verified_signals(),fulfillment_by_id=fulfillment,
        product_overrides_by_id=overrides,
        allow_unknown_delivery=not (deadline and data.get("strict") is True),
        strategy="popularity" if data.get("strategy") == "popularity" else "personalized")
    blocked = {row["product_id"] for row in outstanding(db,record["event_id"])}
    exact_id = clue.get("product_id")
    eligible = [
        item for item in products if item["product_id"] in catalog() and item["product_id"] not in blocked
        and (method == "any" or (
            method in fulfillment.get(item["product_id"],{}).get("methods",[]) or
            method in known_methods.get(item["product_id"],[]) or
            (method == "shipping" and item["product_id"] not in known_methods)
        ))
        and (not exact_only or item["product_id"] in exact_ids)
        and (not exact_id or item["product_id"] == exact_id)
        and (exact_only or exact_id or not selected_interests or selected_interests &
             (_tags(item["interest_tags"]) | _tags(item["category"])))
    ]
    if not exact_only and not exact_id:
        # Keep deadline-confirmed items ahead of unknown delivery; sort by
        # listing evidence within the same deadline group, then original rank.
        eligible.sort(key=lambda item:(item["delivery_status"]=="unknown",link_priority(item)))
    if data.get("verified_only") is True and not exact_id and not exact_only:
        eligible=[item for item in eligible if link_priority(item)==0]
    keys = ("product_id","title","price","url","category","description","reasons","trend_signals","popularity_score",
            "trend_scope","trend_month","trend_state","delivery_status","delivery_date","availability_status","matched_product_trends",
            "gift_suitable","tag_source","category_provenance","interest_tags","occasion_tags","score","image_url","rating","review_count")
    return {"total":len(eligible),"fulfillment":fulfillment_summary(zip_code,offers),
        "items":[dict({key:item.get(key) for key in keys} | shopping_links(item) |
                      offer_fields(offers.get(item["product_id"]),zip_code,method),
        method_label=", ".join(fulfillment.get(item["product_id"],{}).get("methods",[])
                          or known_methods.get(item["product_id"],[]))) for item in eligible[:60 if exact_only else 30]]}


def change_gift(db, record, data):
    action = data.get("action")
    item_id = required_text(data,"product_id",80)
    if (action == "reserve" and not gift_eligible(item_id)) or action not in ("reserve","confirm","release","note"):
        raise APIError(400,"Choose a listed product and a valid action.")
    party, guest = record["event_id"],record["token_hash"]
    db.execute("BEGIN IMMEDIATE")
    db.execute("DELETE FROM gifts WHERE event_id=? AND status='reserved' AND expires<=?",(party,stamp()))
    if action == "reserve":
        zip_code = zip_field(data)
        method = required_text(data,"method",12,"any")
        if method not in (*METHODS,"any"):
            raise APIError(400,"Choose a delivery method.")
        offer = zip_offers(zip_code).get(item_id,{})
        if offer.get("available") is False or (offer.get("available") is True and
                method != "any" and method not in offer.get("methods",[])):
            raise APIError(409,"This listing is no longer available for your chosen fulfillment method.")
        expires = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(timespec="seconds")
        result = db.execute("INSERT OR IGNORE INTO gifts VALUES (?,?,?,'reserved',?)",(party,item_id,guest,expires))
    elif action == "confirm":
        result = db.execute("""UPDATE gifts SET status='bought',expires=NULL
            WHERE event_id=? AND product_id=? AND guest=? AND status='reserved'""",(party,item_id,guest))
    elif action == "release":
        result = db.execute("DELETE FROM gifts WHERE event_id=? AND product_id=? AND guest=? AND status='reserved'",(party,item_id,guest))
    else:
        result = db.execute("SELECT 1 FROM gifts WHERE event_id=? AND product_id=? AND guest=?",(party,item_id,guest))
        if not result.fetchone():
            raise APIError(409,"That gift is no longer assigned to you.")
        result = db.execute("""INSERT INTO gift_notes VALUES (?,?,?) ON CONFLICT(event_id,product_id)
            DO UPDATE SET note=excluded.note""",(party,item_id,required_text(data,"note",200)))
    if action == "reserve" and result.rowcount:
        note = required_text(data,"note",200)
        if note:
            db.execute("INSERT INTO gift_notes VALUES (?,?,?)",(party,item_id,note))
    if not result.rowcount:
        raise APIError(409,"The gift was already chosen, or this reservation has expired. Refresh the event.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def body(self):
        size = int(self.headers.get("Content-Length","0"))
        if not 1 <= size <= 32000:
            raise APIError(400,"The request is empty or too large.")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data,dict):
            raise APIError(400,"Expected a JSON object.")
        return data

    def respond(self,status,content,media="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type",media)
        self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; img-src 'self' https://i5.walmartimages.com; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)

    def api(self, path, data, db):
        token = self.headers.get("Authorization","").removeprefix("Bearer ")
        if self.command == "POST" and path == "/api/shop":
            return shop_results(data)
        if self.command == "POST" and path == "/api/cart":
            return cart_items(data,db,token)
        if self.command == "POST" and path == "/api/events/search":
            return search_events(db,data)
        if self.command == "POST" and path == "/api/clues":
            return clue_suggestions(data)
        if path == "/api/create" and self.command == "POST":
            details = event_details(data)
            event_id, invite = secrets.token_urlsafe(16),secrets.token_urlsafe(24)
            db.execute("INSERT INTO events VALUES (?,?,?)",(event_id,invite,json.dumps(details)))
            return {"token":issue_member(db,event_id,"host",details["host"])}
        if path == "/api/join" and self.command == "POST":
            invite = required_text(data,"invite",80)
            name = required_text(data,"name",50) or "Guest"
            row = db.execute("SELECT id FROM events WHERE invite=?",(invite,)).fetchone()
            if not row:
                raise APIError(400,"Open a valid guest invite.")
            return {"token":issue_member(db,row["id"],"guest",name)}
        if path == "/api/event" and self.command == "GET":
            return event_view(db,member(db,token))
        if path == "/api/catalog" and self.command == "GET":
            return [{"id":item["product_id"],"title":item["title"],"price":item["price"],
                     "walmart_listing_status":shopping_links(item)["walmart_listing_status"],
                     "category":item["category"],"keywords":" ".join([item.get("brand") or "",
                       *active_tags().get(item["product_id"],{}).get("interest_tags",[])])}
                    for item in sorted(catalog().values(),key=link_priority) if gift_eligible(item["product_id"])]
        if path == "/api/edit" and self.command == "POST":
            record = member(db,token,"host")
            db.execute("UPDATE events SET details=? WHERE id=?",(json.dumps(event_details(data)),record["event_id"]))
            return event_view(db,record)
        if path == "/api/recommend" and self.command == "POST":
            return recommend_for_guest(db,member(db,token,"guest"),data)
        if path == "/api/gift" and self.command == "POST":
            record = member(db,token,"guest")
            change_gift(db,record,data)
            return event_view(db,record)
        raise APIError(404,"Page not found.")

    def process(self):
        path = urlsplit(self.path).path
        try:
            if self.command == "GET" and path in ASSETS:
                asset,media = ASSETS[path]
                self.respond(200,(WEB / asset).read_bytes(),media)
                return
            data = self.body() if self.command == "POST" else {}
            with database() as db:
                result = self.api(path,data,db)
            self.respond(200,json.dumps(result,allow_nan=False).encode())
        except APIError as error:
            self.respond(error.status,json.dumps({"error":error.message}).encode())
        except (ValueError,TypeError):
            self.respond(400,b'{"error":"Check the submitted fields."}')

    do_GET = process
    do_POST = process


def make_server(port=8765):
    initialize()
    catalog()
    return ThreadingHTTPServer(("127.0.0.1",port),Handler)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8765)
    args=parser.parse_args()
    with make_server(args.port) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/",flush=True)
        server.serve_forever()
