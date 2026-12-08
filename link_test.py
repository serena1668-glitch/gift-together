"""Test link routing without relying on retailer availability at test time."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime,timezone,timedelta
import json
from walmart_links import decision, walmart_product_url, similar_listing
import server

def main():
    assert walmart_product_url("https://www.walmart.com/ip/test/101","101")
    assert not walmart_product_url("https://www.walmart.com/ip/test/102","101")
    assert not walmart_product_url("https://example.com/ip/101","101")
    with TemporaryDirectory() as tmp:
        data=Path(tmp)
        item={"product_id":"101","url":"https://www.walmart.com/ip/101"}
        assert decision(data,item)[1]=="unverified" and decision(data,item)[0] is None
        checks=data/"walmart_listing_checks.json"
        checks.write_text(json.dumps({"101":{"status":"found","url":item["url"]}}))
        assert decision(data,item)[1]=="found"
        checks.write_text(json.dumps({"101":{"status":"not_found","similar":{"title":"Similar item","url":"https://www.walmart.com/ip/102"}}}))
        assert decision(data,item)[1]=="unavailable" and decision(data,item)[0] is None
        assert similar_listing(data,item)["url"].endswith("/102")
        (data/"walmart_product_links.json").write_text(json.dumps({"101":None}))
        assert decision(data,item)[1]=="unavailable"
        (data/"walmart_product_links.json").unlink()
        now=datetime.now(timezone.utc)
        (data/"fulfillment_by_zip.json").write_text(json.dumps({"94720":{"101":{"status":"in_stock","checked_at":(now-timedelta(days=2)).isoformat()}}}))
        assert decision(data,item)[1]=="found"  # historic page evidence; not a current stock assertion
        (data/"fulfillment_by_zip.json").write_text(json.dumps({"94720":{"101":{"status":"delisted","checked_at":now.isoformat()}}}))
        assert decision(data,item)[0] is None
    # Real embedded evidence and app endpoints.
    good=server.shopping_links(server.catalog()["33360755"])
    assert good["walmart_listing_status"]=="found" and good["url"] and good["search_url"] and good["alternatives"]
    bad=server.shopping_links(server.catalog()["810281308"])
    assert bad["walmart_listing_status"]=="unavailable" and bad["url"] is None and bad["search_url"] and bad["alternatives"]
    assert bad["walmart_similar_listing"]
    shop=server.shop_results({"state":"CA","month":12,"verified_only":True,"search":"","category":""})
    assert shop["total"]>0 and all(x["walmart_listing_status"]=="found" and x["url"] for x in shop["items"])
    print("Walmart link tests passed: exact IDs, verified-only browsing, unavailable labels and preserved fallback links.")

if __name__=="__main__":
    main()
