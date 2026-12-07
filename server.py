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
from walmart_recommender import recommend_walmart

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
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
        return {"url":source,"retailer":retailer,"search_url":None,"alternatives":[]}

    item_id = item["product_id"]
    overrides = walmart_link_overrides()
    if item_id in overrides and overrides[item_id] is None:
        listing = None
    elif item_id in overrides and retailer_for(overrides[item_id]) == "Walmart":
        listing = overrides[item_id]
    else:
        parsed = urlsplit(source)
        listing_id = parsed.path.rstrip("/").rsplit("/",1)[-1]
        listing = f"https://www.walmart.com/ip/{item_id}" if (
            re.fullmatch(r"[0-9]+",item_id) and listing_id == item_id and parsed.netloc != "business.walmart.com"
        ) else source

    # Keep model names in the first part of the title and drop long catalog suffixes.
    title = re.split(r"\s*\|\s*|\s+[–—]\s+",item["title"],maxsplit=1)[0]
    query = " ".join(title.split()[:12])[:140].strip(" ,;:-") or item["title"][:140]
    search_url = "https://www.walmart.com/search?" + urlencode({"q":query})
    return {"url":listing,"retailer":retailer,"search_url":search_url,
            "alternatives":retailer_alternatives(item,query)}


@lru_cache(maxsize=1)
def catalog():
    return {
        item["product_id"]:item for item in load_walmart_products(DATA)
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
            "popularity_score","trend_scope","trend_signals")
    result = {key:item.get(key) for key in keys}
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
    tags = optional_json("catalog_tags.json")
    categories = {key:value["standard_category"] for key,value in tags.items() if value.get("standard_category")}
    items = [item for item in load_walmart_products(DATA,state=state,month=month,categories_by_id=categories)
             if item["product_id"] in catalog() and tags.get(item["product_id"],{}).get("gift_suitable") is not False]
    items.sort(key=lambda row: (row["popularity_score"] is None,-(row["popularity_score"] or 0),
        -(row["rating"] or 0),-(row["review_count"] or 0),row["title"].casefold(),row["product_id"]))
    return items


def shop_results(data):
    state = required_text(data,"state",2).upper()
    month, offset = data.get("month"), data.get("offset",0)
    if state not in US_STATES or type(month) is not int or not 1 <= month <= 12:
        raise APIError(400,"Choose a destination state and shopping month.")
    if type(offset) is not int or offset < 0:
        raise APIError(400,"Choose a valid page of products.")
    category = required_text(data,"category",100)
    search = required_text(data,"search",100).casefold()
    items = popular_catalog(state,month)
    categories = sorted({item["category"] or "Other gifts" for item in items})
    matching = [item for item in items
                if (not category or (item["category"] or "Other gifts") == category)
                and (not search or search in item["title"].casefold())]
    return {"categories":categories,"total":len(matching),
            "items":[shop_item(item) for item in matching[offset:offset+24]]}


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
        old_cart_url = direct_links.get(key) if key not in walmart_link_overrides() and item["url"] else None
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
    if not isinstance(clues,list) or not all(isinstance(clue,dict) for clue in clues) or len(clues)>12:
        raise APIError(400,"Add up to 12 gift clues.")
    valid = []
    for clue in clues:
        hint = required_text(clue,"hint",120)
        product = required_text(clue,"product_id",80)
        interests = required_text(clue,"interests",100)
        if not hint and not product:
            continue
        if product and product not in catalog():
            raise APIError(400,"Choose a product from the Walmart catalog.")
        valid.append({"hint":hint or catalog()[product]["title"],"product_id":product,"interests":interests})
    return {"title":title,"host":host,"organizer":organizer,"occasion":occasion,"style":style,"clues":valid,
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
    items = recommend_walmart(DATA,{"budget":budget,"interests":sorted(interests | _tags(details["style"])),
      "occasion":details["occasion"],"month":month},limit=sys.maxsize,tags_by_id=optional_json("catalog_tags.json"))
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
    state = required_text(data,"state",2).upper()
    zip_code = required_text(data,"zip",5)
    if zip_code and not re.fullmatch(r"\d{5}",zip_code):
        raise APIError(400,"Enter a five-digit ZIP code.")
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
    interests = sorted(selected_interests | _tags(details["style"]))
    request = {"budget":budget,"state":state,"month":trend_month,
               "delivery_by":deadline,"interests":interests,"occasion":details["occasion"]}
    tags = optional_json("catalog_tags.json")
    known_methods = optional_json("catalog_methods.json")
    location = optional_json("fulfillment_by_zip.json").get(zip_code,{}) if zip_code else {}
    # Fulfillment expires at the source-provided timestamp (UTC ISO 8601).
    fulfillment = {}
    for item_id,offer in location.items():
        if offer.get("valid_until","") <= stamp():
            continue
        if method == "any" or method in offer.get("methods",[]):
            dates = offer.get("dates_by_method",{})
            if method != "any" and dates:
                fulfillment[item_id] = {**offer,"delivery_date":dates.get(method)}
            else:
                fulfillment[item_id] = offer
    products = recommend_walmart(DATA,request,limit=sys.maxsize,
        tags_by_id=tags,product_signals_by_id=verified_signals(),fulfillment_by_id=fulfillment,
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
        and (not exact_id or item["product_id"] == exact_id)
        and (exact_id or not selected_interests or selected_interests &
             (_tags(item["interest_tags"]) | _tags(item["category"])))
    ]
    keys = ("product_id","title","price","url","category","description","reasons","trend_signals","popularity_score",
            "trend_scope","trend_month","trend_state","delivery_status","delivery_date","availability_status","matched_product_trends")
    return {"total":len(eligible),"items":[dict({key:item.get(key) for key in keys} | shopping_links(item),
        method_label=", ".join(fulfillment.get(item["product_id"],{}).get("methods",[])
                          or known_methods.get(item["product_id"],[]))) for item in eligible[:30]]}


def change_gift(db, record, data):
    action = data.get("action")
    item_id = required_text(data,"product_id",80)
    if (action == "reserve" and item_id not in catalog()) or action not in ("reserve","confirm","release","note"):
        raise APIError(400,"Choose a listed product and a valid action.")
    party, guest = record["event_id"],record["token_hash"]
    db.execute("BEGIN IMMEDIATE")
    db.execute("DELETE FROM gifts WHERE event_id=? AND status='reserved' AND expires<=?",(party,stamp()))
    if action == "reserve":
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
            return [{"id":item["product_id"],"title":item["title"]} for item in catalog().values()]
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
