"""Publish only the approved December food menu, preserving all drink flags."""
from __future__ import annotations

import os
import copy
import time
import requests
from .square import request_json, sync_catalog
from .seed_website_menu import definition_by_name, list_catalog, set_definition_value, upsert_item

GROUPS = {
    "snacks": [
        ("CNFIVRXMVVHLCVGT6S4R6YFN", 470),
        ("T7B345NS22GGI3GZNIZTTXND", 550),
        ("IIZC52SI4HWLRT3CSP4WZP37", 600),
        ("3M3ETEMXT7R5P7W5JLIGULAZ", 800),
        ("T6UKEURJYHUC5LNC6ND573YW", 800),
        ("QUZG553ORQ6RX7OG4HRBJPKS", 900),
        ("I7KG5J2L2RXQ6SC6EKCTCAU5", 900),
    ],
    "plates": [
        ("AWCKK6HINJMMAOWG5PHZZEIJ", 1400),
        ("77MGNG2TCLUK2SJBOKM2276K", 1400),
        ("DZB3V5Y2Q3T74SLUORQ57AKN", 1600),
        ("2B6JGQRASMNX5EDSNLYMKJST", 1800),
        ("3VCYEGVOLNBGTBTRADHYIHQ4", 2800),
    ],
}
ENDPOINT = "https://tqrgwcixxifzdzsphdxj.supabase.co/functions/v1/arch-menu"

def get(token, oid):
    return request_json("GET", f"/v2/catalog/object/{oid}", token)["object"]

def flag(obj, definition_id):
    return any(v.get("custom_attribute_definition_id") == definition_id and
               v.get("boolean_value") is True
               for v in (obj.get("custom_attribute_values") or {}).values())

def active_variations(obj):
    return [v for v in obj["item_data"].get("variations", []) if not v.get("is_deleted")]

def assert_item(obj, price):
    d = obj["item_data"]
    if obj.get("type") != "ITEM" or obj.get("is_deleted") or d.get("is_archived"):
        raise RuntimeError(f"Inactive menu item: {obj['id']}")
    vs = active_variations(obj)
    if len(vs) != 1 or vs[0]["item_variation_data"].get("price_money", {}).get("amount") != price or vs[0]["item_variation_data"].get("price_money", {}).get("currency") != "EUR":
        raise RuntimeError(f"Unexpected variation or price: {d['name']}")

def main():
    token = os.environ["SQUARE_ACCESS_TOKEN"]
    definition = definition_by_name(list_catalog(token, "CUSTOM_ATTRIBUTE_DEFINITION"), "Website Menu")
    if not definition or definition["id"] != "K7MG6V5NFG7URZBZK4OGVLN7":
        raise RuntimeError("Unexpected Website Menu definition")
    did = definition["id"]
    targets = [x for group in GROUPS.values() for x in group]
    # Preflight all 12 IDs and prices before changing anything.
    live = {oid: get(token, oid) for oid, _ in targets}
    for oid, price in targets:
        assert_item(live[oid], price)
    for oid, price in targets:
        obj = copy.deepcopy(live[oid])
        v = active_variations(obj)[0]
        if flag(obj, did) and flag(v, did):
            continue
        set_definition_value(obj, definition, True)
        set_definition_value(v, definition, True)
        upsert_item(token, obj)
        print(f"ENABLED WEBSITE MENU: {obj['item_data']['name']}")
    for oid, price in targets:
        obj = get(token, oid)
        assert_item(obj, price)
        if not flag(obj, did) or not flag(active_variations(obj)[0], did):
            raise RuntimeError(f"Website flag verification failed: {oid}")
        print(f"VERIFIED SQUARE: {obj['item_data']['name']} €{price/100:.2f}")
    sync_catalog(token)
    # Check the actual public endpoint, bypassing cache and checking order and price.
    for attempt in range(6):
        try:
            r = requests.get(ENDPOINT, params={"verify_december": str(time.time_ns())}, headers={"Cache-Control": "no-cache"}, timeout=25)
            r.raise_for_status()
            sections = r.json()["sections"]
            for key, expected in GROUPS.items():
                actual = sections[key]
                if [x["id"] for x in actual] != [oid for oid, _ in expected]:
                    raise RuntimeError(f"{key} IDs/order mismatch")
                for x, (_, price) in zip(actual, expected):
                    if [v["price_amount"] for v in x["variations"]] != [price]:
                        raise RuntimeError(f"Price mismatch: {x['name']}")
            for key in ("aperitif", "wine_glass", "wine_bottle", "beer", "digestif", "soft"):
                if not isinstance(sections[key], list):
                    raise RuntimeError(f"Missing drink section {key}")
            print("VERIFIED PUBLIC FEED: 7 snacks, 5 sharing plates, exact order and prices.")
            return
        except (requests.RequestException, KeyError, ValueError, RuntimeError) as err:
            print(f"Public feed verification attempt {attempt+1}: {err}")
            if attempt == 5:
                raise
            time.sleep(10)

if __name__ == "__main__":
    main()
