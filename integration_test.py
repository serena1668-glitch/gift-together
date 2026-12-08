"""Isolated HTTP checks for Part 3 and the multi-gift event flow."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
import shutil
import threading
import server

def main():
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        # Never modify actual fulfillment data, events or reservations.
        original_data=server.DATA
        server.DATA=root
        server.DB=root/"integration.sqlite3"
        for name in ("catalog_tags.json","catalog_methods.json"):
            shutil.copyfile(original_data/name,root/name)
        now=datetime.now(timezone.utc)
        today=date.today()
        tomorrow=(today+timedelta(days=1)).isoformat()
        later=(today+timedelta(days=5)).isoformat()
        expired=(now-timedelta(hours=1)).isoformat()
        def offer(price,methods,dates,available=True,**kwargs):
            return {"price":price,"available":available,"valid_until":(now+timedelta(hours=6)).isoformat(),
                    "checked_at":(now-timedelta(minutes=1)).isoformat(),"methods":methods,
                    "dates_by_method":dates,"status":"in_stock" if available else "out_of_stock",
                    "rating":4.5,"review_count":21,"source":"synthetic_test",**kwargs}
        coffee="252420504"; gift="5820166131"; cold="164530785"; grinder="5129928093"
        test_offers={
            "94720": {coffee:offer(17.13,["shipping","pickup"],{"shipping":tomorrow,"pickup":today.isoformat()}),
                     gift:offer(10,["shipping"],{"shipping":tomorrow}),
                     cold:offer(None,[],{},False),
                     grinder:{**offer(1,["shipping"],{"shipping":tomorrow}),"valid_until":expired}},
            "10001":{coffee:offer(14.97,["shipping","pickup"],{"shipping":later,"pickup":tomorrow}),
                     gift:offer(16.43,["pickup"],{"pickup":tomorrow})},
            "59601":{coffee:offer(2,["shipping"],{"shipping":tomorrow},inferred=True)}
        }
        (root/"fulfillment_by_zip.json").write_text(json.dumps(test_offers))
        httpd=server.make_server(0)
        threading.Thread(target=httpd.serve_forever,daemon=True).start()
        base=f"http://127.0.0.1:{httpd.server_port}"
        def call(path,data=None,token=None,expected=200):
            headers={"Content-Type":"application/json"}
            if token: headers["Authorization"]="Bearer "+token
            req=Request(base+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
            try:
                with urlopen(req,timeout=15) as response:
                    result=json.load(response); code=response.status
            except HTTPError as exc:
                result=json.load(exc); code=exc.code
            assert code==expected,(path,code,result)
            return result
        try:
            with urlopen(base) as response: assert response.status==200
            catalog=call("/api/catalog")
            assert all("keywords" in p and "price" in p for p in catalog)
            shop=call("/api/shop",{"state":"CA","month":12,"zip":"94720","search":"Starbucks Holiday Blend","category":""})
            assert shop["items"][0]["price"]==17.13 and shop["items"][0]["live_price"]
            assert shop["fulfillment"]["checked_count"]==3
            event={"title":"Test party","host":"Recipient","occasion":"birthday","style":"","guest_count":2,
                   "interests":"coffee","clues":[{"product_id":p,"hint":"","interests":""} for p in [coffee,gift,cold,grinder]]}
            call("/api/create",{**event,"clues":[event["clues"][0]]*2},expected=400)
            h=call("/api/create",event)["token"]; host=call("/api/event",token=h)
            assert host["event"]["guest_count"]==2 and len(host["event"]["clues"])==4 and "activity" not in host
            g=[call("/api/join",{"invite":host["invite"],"name":name})["token"] for name in ["A","B"]]
            filters={"state":"CA","zip":"94720","budget":16,"deadline":tomorrow,"strict":True,
                     "method":"any","exact_only":True,"month":12}
            def rec(**change): return call("/api/recommend",{**filters,**change},g[0])
            # A lower observed price makes an otherwise over-budget item eligible, and a higher one excludes coffee.
            assert [r["product_id"] for r in rec()["items"]]==[gift]
            r=rec(budget=40)["items"]
            assert {i["product_id"] for i in r}=={coffee,gift}
            assert next(i for i in r if i["product_id"]==coffee)["estimated_method"]=="pickup"
            assert {i["product_id"] for i in rec(zip="10001",state="NY",method="shipping",budget=40)["items"]}==set()
            assert {i["product_id"] for i in rec(zip="10001",state="NY",method="pickup",budget=40)["items"]}=={coffee,gift}
            # Expired, unsupported and inferred-location evidence must never appear verified.
            r=rec(zip="59601",state="MT",strict=False,budget=40)
            assert r["fulfillment"]["checked_count"]==0 and all(not i["live_price"] and i["delivery_status"]=="unknown" for i in r["items"])
            r=rec(strict=False,budget=40)
            assert next(i for i in r["items"] if i["product_id"]==grinder)["live_price"] is False
            assert cold not in {i["product_id"] for i in r["items"]}
            # Actual exclusive reservation: two clients attempt the same product concurrently.
            def reserve(token):
                req=Request(base+"/api/gift",data=json.dumps({"action":"reserve","product_id":gift,"zip":"94720","method":"shipping"}).encode(),
                            headers={"Content-Type":"application/json","Authorization":"Bearer "+token})
                try:
                    with urlopen(req,timeout=15) as response: return response.status
                except HTTPError as exc: return exc.code
            with ThreadPoolExecutor(2) as pool: codes=list(pool.map(reserve,g))
            assert sorted(codes)==[200,409],codes
            winner=g[codes.index(200)]; loser=g[codes.index(409)]
            other=call("/api/event",token=loser)
            assert other["activity"][0]["product_id"]==gift and not other["activity"][0]["mine"]
            assert "activity" not in call("/api/event",token=h)
            assert gift not in {i["product_id"] for i in call("/api/recommend",{**filters,"budget":40},loser)["items"]}
            call("/api/gift",{"action":"confirm","product_id":gift},winner)
            assert call("/api/event",token=loser)["activity"][0]["status"]=="bought"
            call("/api/gift",{"action":"reserve","product_id":cold,"zip":"94720","method":"shipping"},loser,expected=409)
            print("Integration checks passed: exact gift list, duplicate rejection, live ZIP prices/stock/methods, expiry, strict delivery, concurrent reservation, host privacy.")
        finally:
            httpd.shutdown(); httpd.server_close()

if __name__=="__main__":
    main()
