"""Shopify: merch revenue, orders, top products and where buyers are, read-only.

Admin GraphQL API: POST https://<shop>/admin/api/<version>/graphql.json
Auth: X-Shopify-Access-Token from a custom app with read_orders and read_products only.
Token from MIMH_SHOPIFY_TOKEN_<ACT_SLUG> (dashes as underscores) or SHOPIFY_ADMIN_TOKEN with an explicit matching MIMH_SHOPIFY_SHOP.

act.json:  "shopify": {"shop": "mystore.myshopify.com", "api_version": "2026-01", "days": 30,
                       "preorder": {"match": "vinyl", "pressing_min": 300}}
The pre-order watcher counts units of products whose title holds "match", against the pressing
minimum, so the run is sized by real orders before anything is paid for.

Ship-to city needs Shopify's protected customer data access for your app. Without it the
connector still reads revenue and products, and says the city table is unavailable.
"""
from __future__ import annotations

import os
import re
import time
from collections import defaultdict
from decimal import Decimal

from .base import http_json, snapshot
from ..records import amount, rounded

ORDERS = """query($q: String!, $after: String) {
  orders(first: 100, after: $after, query: $q, sortKey: CREATED_AT) {
    pageInfo { hasNextPage endCursor }
    edges { node {
      name createdAt cancelledAt
      currentTotalPriceSet { shopMoney { amount currencyCode } }
      lineItems(first: 50) { pageInfo { hasNextPage } edges { node { title currentQuantity } } }
      %s
    } }
  }
}"""
ADDRESS = "shippingAddress { city provinceCode countryCodeV2 }"
MAX_PAGES = 10


def token_for(act, shop):
    scoped = os.environ.get(f"MIMH_SHOPIFY_TOKEN_{act.slug.upper().replace('-', '_')}")
    if scoped:
        return scoped
    # Never reuse a credential for the wrong artist's shop in a multi-store roster.
    if os.environ.get("MIMH_SHOPIFY_SHOP","").casefold() == shop.casefold():
        return os.environ.get("SHOPIFY_ADMIN_TOKEN")
    return None


def pull(act, cfg: dict, post=None, now: float | None = None) -> dict:
    snap = snapshot("shopify", "Shopify")
    shop = (cfg.get("shop") or "").strip().removeprefix("https://").strip("/")
    if not shop:
        snap.update(ok=False, error="no shop set in act.json sources.shopify.shop")
        return snap
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", shop):
        snap.update(ok=False, error="shop must be the store's *.myshopify.com domain")
        return snap
    if post is None:
        tok = token_for(act,shop)
        if not tok:
            snap.update(ok=False, error=f"No Shopify token. Set MIMH_SHOPIFY_TOKEN_{act.slug.upper().replace('-','_')} for this shop.")
            return snap
        version = cfg.get("api_version","2026-01")
        if not re.fullmatch(r"20[0-9]{2}-(01|04|07|10)",version):
            raise ValueError("Choose a quarterly Shopify API version")
        url = f"https://{shop}/admin/api/{version}/graphql.json"
        post = lambda q, v: http_json("POST", url, {"X-Shopify-Access-Token": tok}, {"query": q, "variables": v})  # noqa: E731
    days = int(cfg.get("days", 30))
    if not 1 <= days <= 366:
        raise ValueError("Shopify days must be between 1 and 366")
    since = time.strftime("%Y-%m-%d", time.gmtime((now or time.time()) - days * 86400))
    q = f"created_at:>={since}"

    def fetch(fields: str) -> list[dict]:
        out, after = [], None
        for _ in range(MAX_PAGES):
            res = post(ORDERS % fields, {"q": q, "after": after})
            if res.get("errors"):
                raise RuntimeError("; ".join(str(e.get("message", e)) for e in res["errors"])[:300])
            conn = (res.get("data") or {}).get("orders") or {}
            if not isinstance(conn.get("edges"),list) or "hasNextPage" not in (conn.get("pageInfo") or {}):
                raise RuntimeError("Incomplete Shopify order response. Check the API version and permissions.")
            out += [e["node"] for e in conn.get("edges", [])]
            if not (conn.get("pageInfo") or {}).get("hasNextPage"):
                return out
            after = conn["pageInfo"]["endCursor"]
        raise RuntimeError(f"Orders exceed {MAX_PAGES * 100}. Shorten the reporting window.")

    try:
        try:
            orders, with_city = fetch(ADDRESS), True
        except RuntimeError as e:
            if not re.search(r"access|protected|shippingAddress|denied", str(e), re.I):
                raise
            snap["notes"].append("ship-to city unavailable: the app needs protected customer data access")
            orders, with_city = fetch(""), False
    except Exception as e:  # noqa: BLE001
        snap.update(ok=False, error=str(e)[:300])
        return snap

    orders = [o for o in orders if not o.get("cancelledAt")]
    day = defaultdict(Decimal)
    partial = False
    products = defaultdict(lambda: [0, 0])
    cities = defaultdict(lambda: [0, Decimal(0)])
    cur = ""
    for o in orders:
        money = (o.get("currentTotalPriceSet") or o.get("totalPriceSet") or {}).get("shopMoney") or {}
        amt = amount(money.get("amount"),money.get("currencyCode"))
        if cur and money.get("currencyCode") and cur != money["currencyCode"]:
            snap.update(ok=False,error="Mixed shop currencies. Reconcile the order export by currency.")
            return snap
        cur = money.get("currencyCode") or cur
        day[(o.get("createdAt") or "")[:10]] += amt
        lines = o.get("lineItems") or {}
        partial |= bool((lines.get("pageInfo") or {}).get("hasNextPage")) or "edges" not in lines
        distinct = set()
        for li in lines.get("edges",[]):
            n = li["node"]
            units = n.get("currentQuantity",n.get("quantity"))
            if type(units) is not int or units < 0:
                partial = True
            elif units:
                title = n.get("title") or "?"
                products[title][0] += units
                distinct.add(title)
        for title in distinct:
            products[title][1] += 1
        a = o.get("shippingAddress") or {}
        if with_city and a.get("city"):
            k = f"{a['city'].strip().title()}, {a.get('provinceCode') or a.get('countryCodeV2') or ''}".rstrip(", ")
            cities[k][0] += 1
            cities[k][1] += amt
    revenue = sum(day.values(), Decimal("0"))
    as_of = time.strftime("%Y-%m-%d", time.gmtime(now or time.time()))
    snap["kpis"]["revenue"] = {"label": f"Merch order value, {days} days", "value": float(revenue), "unit": cur, "as_of": as_of,
                               "note": f"{len(orders)} orders, cancellations excluded. Order value includes taxes and may differ from payout."}
    snap["kpis"]["orders"] = {"label": f"Orders, {days} days", "value": len(orders), "as_of": as_of, "note": "Shopify"}
    if orders:
        snap["kpis"]["aov"] = {"label": "Average order", "value": float(rounded(revenue / len(orders),cur)), "unit": cur,
                               "as_of": as_of, "note": "revenue / orders"}
    snap["series"]["revenue"] = {"label": f"Merch revenue per day ({cur})", "points": sorted([d, float(v)] for d, v in day.items())}
    snap["tables"]["products"] = {"label": "Top merch", "columns": ["Product", "Units", "Orders"],
                                  "rows": [[k, v[0], v[1]] for k, v in sorted(products.items(), key=lambda kv: -kv[1][0])[:15]]}
    po = cfg.get("preorder") or {}
    if partial:
        snap["notes"].append("Partial line item data. Product and preorder counts withheld.")
        snap["tables"].pop("products",None)
    if po.get("match") and not partial:
        units = sum(v[0] for k, v in products.items() if po["match"].lower() in k.lower())
        target = int(po.get("pressing_min") or 0)
        snap["kpis"]["preorders"] = {"label": f"Pre-orders: {po['match']}", "value": units, "as_of": as_of,
                                     "note": f"of a {target:,} pressing minimum" if target else f"{days} days, Shopify"}
        if target > 0 and units >= target:
            snap["alerts"].append({"kind": "preorder_target", "as_of": as_of,
                                   "title": f"{po['match'].title()} pre-orders reached the pressing minimum",
                                   "detail": f"{units:,} units against {target:,}. Confirm paid units, returns, costs and timing before ordering."})
    if with_city:
        snap["tables"]["cities"] = {"label": "Where merch ships", "columns": ["City", "Orders", f"Revenue ({cur})"],
                                    "rows": [[k, v[0], float(v[1])] for k, v in
                                             sorted(cities.items(), key=lambda kv: -kv[1][0])[:25]]}
    return snap
