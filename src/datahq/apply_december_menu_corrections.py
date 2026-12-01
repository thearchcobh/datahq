"""Apply the explicitly approved December food menu corrections to live Square."""
from __future__ import annotations

import os
import uuid
from collections import defaultdict
from html import escape
from decimal import Decimal
from .square import request_json, sync_catalog

TAX_9 = "HZMGN7P223PQMEFSMIZVUHP4"
TAX_23 = "LQPKLI6D5ZNOUJ7QXOLBKKOS"
TAX_0 = "XJZKD7N7BKEDS2JZVIVXZM7K"

TAXES = {
    **dict.fromkeys([
        "Barry's Breakfast Tea", "Camomile Tea", "Earl Grey Tea",
        "Green Tea", "Peppermint Tea", "Chai Rooibos Tea", "Lemon & Ginger Tea",
        "Extra Bread Portion", "Bread and Olive Oil",
    ], TAX_9),
    **dict.fromkeys([
        "Still water - 330ml", "Still water - 750ml", "Still Water - 750ml Takeaway",
        "Sparkling Water - 330ml", "Sparkling Water - 750ml",
        "Sparkling Water - 750ml Takeaway", "Baileys Coffee Cocktail",
        "Baileys Add On", "Peroni 0.0%",
    ], TAX_23),
}
ARCHIVE = {
    "Irish Burrata & Mortadella", "Irish Burrata & Prosciutto",
    "Irish Burrata & Rhubarb", "Pear, Blue Cheese, Thyme, Honeycomb",
    "Roasted Squash Burrata", "Carrot Carpaccio", "Mixed Olives",
    "Bread and Olive Oil",
}
DESCRIPTIONS = {
    "Buffalo Crisps": "Keogh’s Sea Salt Crisps with Whipped Blue Cheese, Buffalo Sauce & Chive.",
    "Tonnato & Padron Peppers": "Tonnato, Roasted Padrón Peppers.",
    "Apple, Cheddar & Honey Mustard": "Apple, Irish Cheddar, Pickled Shallot, Dill Honey Mustard, Sourdough.",
    "Irish Tapenade & Dips Mezze": "Selection of Irish Dips, Sourdough.",
    "Buratta, Cranberry, Squash": "Macroom Burrata, Butternut Squash, Sage Oil, Pistachio, Cranberry, Pink Peppercorn & Grapefruit Sauce, Sourdough.",
    "Burrata And Bresaola": "Macroom Burrata, Bresaola, Pickled Fennel, Toasted Hazelnuts, Clementine Mustard Vinaigrette, Cardamom Oil, Sourdough.",
}
OLD = "Nocarella Olives"
NEW = "Nocellara Olives"
OLIVE_ID = "IIZC52SI4HWLRT3CSP4WZP37"
BOARD = "Mixed Meat & Cheese Board"
BOARD_DESC = "Selected charcuterie and cheeses, Crackers, Sourdough"

def call(method, path, token, **kwargs):
    response = request_json(method, path, token, **kwargs)
    if response.get("errors"):
        raise RuntimeError(response["errors"])
    return response

def retrieve(token, oid):
    return call("GET", f"/v2/catalog/object/{oid}", token)["object"]

def list_items(token):
    cursor = None
    result = []
    while True:
        params = {"types": "ITEM"}
        if cursor:
            params["cursor"] = cursor
        data = call("GET", "/v2/catalog/list", token, params=params)
        result.extend(data.get("objects", []))
        cursor = data.get("cursor")
        if not cursor:
            return result

def description(d):
    return d.get("description_plaintext") or d.get("description") or ""

def set_description(d, value):
    d.pop("description_plaintext", None)
    d.pop("description", None)
    d["description_html"] = "<p>" + escape(value) + "</p>"

def main():
    token = os.environ["SQUARE_ACCESS_TOKEN"]
    for tax_id, rate in [(TAX_9, 9), (TAX_23, 23)]:
        obj = retrieve(token, tax_id)
        d = obj.get("tax_data", {})
        if obj.get("type") != "TAX" or obj.get("is_deleted") or d.get("enabled") is not True or Decimal(d["percentage"]) != rate:
            raise RuntimeError(f"Tax preflight failed for {rate}%")
    by_name = defaultdict(list)
    for obj in list_items(token):
        if obj.get("type") == "ITEM" and not obj.get("is_deleted"):
            by_name[obj["item_data"]["name"]].append(obj["id"])
    # Archived objects may be omitted by catalogue list: use known IDs for repeatability.
    archive_ids = {
        "Irish Burrata & Mortadella": "2OHAIDVEZXZOQTID3T6TYAEV",
        "Irish Burrata & Prosciutto": "OBHCFK34QXB6QAYXLA2NU4VL",
        "Irish Burrata & Rhubarb": "MF6HU4WH5Y5QF6KRIFFOCDWV",
        "Pear, Blue Cheese, Thyme, Honeycomb": "UJCTMHKSLCAXE6SLESHEKC5L",
        "Roasted Squash Burrata": "UI6NCX4MR6C4RUQ5BKE4EWWT",
        "Carrot Carpaccio": "DC5YE3IWRWBDX5SO6ZADRN5D",
        "Mixed Olives": "MEQZWXL4VNYLTH6DOCVHDNTK",
        "Bread and Olive Oil": "5H2EXLZNYNMAMAN7J5BZKFT3",
    }
    names = sorted(set(TAXES) | ARCHIVE | set(DESCRIPTIONS) | {OLD, BOARD})
    ids = {}
    for name in names:
        if name == OLD:
            ids[name] = OLIVE_ID
        elif name in archive_ids:
            ids[name] = archive_ids[name]
        else:
            matches = by_name[name]
            if len(matches) != 1:
                raise RuntimeError(f"Expected one live item named {name!r}; found {len(matches)}")
            ids[name] = matches[0]
    if len(set(ids.values())) != len(ids):
        raise RuntimeError("Duplicate target IDs")
    if any(x != OLIVE_ID for x in by_name[NEW]):
        raise RuntimeError("Another Nocellara Olives item already exists")
    live = {name: retrieve(token, oid) for name, oid in ids.items()}
    for name, obj in live.items():
        d = obj["item_data"]
        if obj.get("type") != "ITEM" or obj.get("is_deleted") or d["name"] not in ([OLD, NEW] if name == OLD else [name]):
            raise RuntimeError(f"Unexpected target: {name}")
        if name not in ARCHIVE and d.get("is_archived"):
            raise RuntimeError(f"Unexpected archived target: {name}")
    groups = defaultdict(list)
    for name, target in TAXES.items():
        d = live[name]["item_data"]
        existing = set(d.get("tax_ids") or [])
        if not existing.issubset({TAX_0, TAX_9, TAX_23}) or d.get("is_taxable") is False:
            raise RuntimeError(f"Unexpected tax configuration: {name}")
        if existing != {target}:
            groups[(target, tuple(sorted(existing - {target})))].append(ids[name])
    # Explicitly disable the old rate; do not edit the shared tax definitions.
    for (target, disable), item_ids in groups.items():
        body = {"item_ids": item_ids, "taxes_to_enable": [target]}
        if disable:
            body["taxes_to_disable"] = list(disable)
        call("POST", "/v2/catalog/update-item-taxes", token, body=body)
    for name, target in TAXES.items():
        d = retrieve(token, ids[name])["item_data"]
        if set(d.get("tax_ids") or []) != {target} or d.get("is_taxable") is False:
            raise RuntimeError(f"Tax verification failed: {name}")
        print(f"VERIFIED TAX: {name} -> {9 if target == TAX_9 else 23}%")
    objects = []
    expected = {}
    for name in sorted(ARCHIVE | set(DESCRIPTIONS) | {OLD, BOARD}):
        obj = retrieve(token, ids[name])
        d = obj["item_data"]
        before = dict(d)
        if name in ARCHIVE:
            d["is_archived"] = True
        if name in DESCRIPTIONS:
            expected[name] = DESCRIPTIONS[name]
            if description(d) != expected[name]:
                set_description(d, expected[name])
        if name == OLD:
            d["name"] = NEW
            for key in ("buyer_facing_name", "kitchen_name"):
                if d.get(key) == OLD:
                    d[key] = NEW
            old_desc = description(d)
            corrected = old_desc.replace("Nocarella", "Nocellara")
            expected[name] = corrected
            if corrected != old_desc:
                set_description(d, corrected)
        if name == BOARD and not description(d):
            expected[name] = BOARD_DESC
            set_description(d, BOARD_DESC)
        if before != d:
            objects.append(obj)
    if objects:
        call("POST", "/v2/catalog/batch-upsert", token, body={
            "idempotency_key": str(uuid.uuid4()),
            "batches": [{"objects": objects}],
        })
    for name in ARCHIVE:
        if not retrieve(token, ids[name])["item_data"].get("is_archived"):
            raise RuntimeError(f"Archive verification failed: {name}")
        print(f"VERIFIED ARCHIVED: {name}")
    for name, value in expected.items():
        d = retrieve(token, ids[name])["item_data"]
        if description(d).strip() != value.strip():
            raise RuntimeError(f"Description verification failed: {name}")
        print(f"VERIFIED DESCRIPTION: {name}")
    if retrieve(token, OLIVE_ID)["item_data"]["name"] != NEW:
        raise RuntimeError("Olive rename verification failed")
    if set(retrieve(token, ids["Bread and Olive Oil"])["item_data"].get("tax_ids") or []) != {TAX_9}:
        raise RuntimeError("Archived bread tax verification failed")
    print("VERIFIED RENAME: Nocellara Olives")
    sync_catalog(token)
    print("Square catalogue mirror refreshed.")

if __name__ == "__main__":
    main()
