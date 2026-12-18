"""Shopify: merch revenue, orders, top products and where buyers are, read-only.

Admin GraphQL API: POST https://<shop>/admin/api/<version>/graphql.json
Auth: X-Shopify-Access-Token from a custom app with read_orders and read_products only.
Connect a profile with `python3 -m mimh -a PROFILE shopify connect`, or Connect Shopify in the local
editor: it asks for the store address and the Admin API access token, checks them with Shopify, saves
the store in act.json and keeps the token in the Mac's Keychain (service mimh-shopify, one item per
profile). Never in a file. Elsewhere, or to override it, MIMH_SHOPIFY_TOKEN_<ACT_SLUG> (dashes as
underscores); SHOPIFY_ADMIN_TOKEN only with an explicit matching MIMH_SHOPIFY_SHOP.

act.json:  "shopify": {"shop": "mystore.myshopify.com", "api_version": "2026-01", "days": 30,
                       "preorder": {"match": "vinyl", "pressing_min": 300}}
The pre-order watcher counts units of products whose title holds "match", against the pressing
minimum, so the run is sized by real orders before anything is paid for.

Ship-to city needs Shopify's protected customer data access for your app. Without it the
connector still reads revenue and products, and says the city table is unavailable.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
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


KEYCHAIN = "mimh-shopify"
SHOP_RE = re.compile(r"[a-z0-9][a-z0-9-]*\.myshopify\.com")
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{20,200}")
API_VERSION = re.compile(r"20[0-9]{2}-(01|04|07|10)")
SHOP_QUERY = "{ shop { name myshopifyDomain } }"


def env_name(slug: str) -> str:
    return f"MIMH_SHOPIFY_TOKEN_{slug.upper().replace('-', '_')}"


def connect_command(slug: str) -> str:
    return f"python3 -m mimh -a {slug} shopify connect"


def _keychain_token(slug: str) -> str:
    """This profile's token from the Mac's login Keychain, or ''. Read only when a pull needs it."""
    if sys.platform != "darwin":
        return ""
    try:
        p = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-a", slug, "-w"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def _keychain_has(slug: str) -> bool:
    """Whether the Keychain holds this profile's token. The value is never read."""
    if sys.platform != "darwin":
        return False
    try:
        p = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-a", slug],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0


def _keychain_save(slug: str, token: str) -> None:
    # Through security's own prompt on stdin, so the token never shows in the process list.
    p = subprocess.run(["security", "-i"], text=True, capture_output=True, timeout=30,
                       input=f'add-generic-password -U -s {KEYCHAIN} -a {slug} -w "{token}"\n')
    if p.returncode or _keychain_token(slug) != token:
        raise OSError("The Keychain didn't keep the token. Set " + env_name(slug) + " in your environment instead")


def _keychain_delete(slug: str) -> bool:
    if sys.platform != "darwin":
        return False
    try:
        p = subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN, "-a", slug],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0


def token_for(act, shop):
    scoped = os.environ.get(env_name(act.slug))
    if scoped:
        return scoped
    saved = _keychain_token(act.slug)
    if saved:
        return saved
    # Never reuse a credential for the wrong artist's shop in a multi-store roster.
    if os.environ.get("MIMH_SHOPIFY_SHOP","").casefold() == shop.casefold():
        return os.environ.get("SHOPIFY_ADMIN_TOKEN")
    return None


def normalize_shop(text: str) -> str:
    """The store's myshopify.com address from what a person pastes: the bare name, the myshopify.com
    address, or a link to the store's admin (admin.shopify.com/store/NAME)."""
    t = str(text or "").strip().lower()
    t = re.sub(r"^https?://", "", t).split("?")[0].split("#")[0].strip("/")
    m = re.fullmatch(r"admin\.shopify\.com/store/([a-z0-9][a-z0-9-]*)(/.*)?", t)
    if m:
        t = m.group(1)
    t = t.split("/")[0]
    if t and "." not in t:
        t += ".myshopify.com"
    if not SHOP_RE.fullmatch(t):
        raise ValueError("Enter the store's address, like yourstore.myshopify.com. In Shopify it's under "
                         "Settings → Domains")
    return t


def check_token(token: str) -> str:
    t = str(token or "").strip()
    if not TOKEN_RE.fullmatch(t):
        raise ValueError("That doesn't look like an Admin API access token. In Shopify: Settings → Apps → "
                         "Develop apps → your app → API credentials → Admin API access token")
    return t


def status(act, *, look: bool = True) -> dict:
    """Where this profile's Shopify connection stands. Says where the token is, never what it is."""
    shop = str(((act.sources or {}).get("shopify") or {}).get("shop") or "").strip()
    where = ""
    if look:
        if os.environ.get(env_name(act.slug)):
            where = "environment"
        elif _keychain_has(act.slug):
            where = "Keychain"
        elif shop and os.environ.get("SHOPIFY_ADMIN_TOKEN") and \
                os.environ.get("MIMH_SHOPIFY_SHOP", "").casefold() == shop.casefold():
            where = "environment (shared)"
    return {"shop": shop, "connected": bool(shop and where), "token": where,
            "connect": connect_command(act.slug)}


def connect(act, shop: str, token: str, *, check: bool = True, post=None, save=None) -> dict:
    """Connect a profile to its Shopify store. Checks the token with Shopify first (one read of the
    store's name), then saves the store in act.json and the token in the Keychain. Nothing is saved
    if the check fails. Off a Mac, the token isn't stored: the result names the variable to set."""
    from ..exports import write_private
    shop = normalize_shop(shop)
    token = check_token(token)
    cfg = dict((act.sources or {}).get("shopify") or {})
    version = str(cfg.get("api_version") or "2026-01")
    if not API_VERSION.fullmatch(version):
        raise ValueError("Choose a quarterly Shopify API version in act.json sources.shopify.api_version")
    name = ""
    if check:
        if post is None:
            url = f"https://{shop}/admin/api/{version}/graphql.json"
            post = lambda q, v: http_json("POST", url, {"X-Shopify-Access-Token": token},  # noqa: E731
                                          {"query": q, "variables": v})
        try:
            res = post(SHOP_QUERY, {})
        except RuntimeError:
            raise ValueError(f"Shopify didn't accept that token for {shop}. Check the store address, that the "
                             "app is installed with read_orders and read_products, and copy the token again") from None
        node = ((res or {}).get("data") or {}).get("shop") or {}
        if (res or {}).get("errors") or not node:
            raise ValueError(f"Shopify answered without the store's details for {shop}. Check the app's "
                             "permissions and the API version")
        if str(node.get("myshopifyDomain") or shop).lower() != shop:
            raise ValueError("That token belongs to a different store. Use the token from this store's app")
        name = str(node.get("name") or "")
    if save is None:
        save = _keychain_save if sys.platform == "darwin" else None
    stored = ""
    if save is not None:
        save(act.slug, token)
        stored = "Keychain"
    path = act.root / "act.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    sources = data.setdefault("sources", {})
    sources["shopify"] = {**(sources.get("shopify") or {}), "shop": shop}
    sources["shopify"].setdefault("api_version", version)
    write_private(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    act.sources = data["sources"]
    return {"shop": shop, "name": name, "stored": stored, "checked": bool(check),
            "env": "" if stored else env_name(act.slug)}


def disconnect(act) -> dict:
    """Forget this profile's token in the Keychain. The store address stays in act.json."""
    return {"removed": _keychain_delete(act.slug), "env": env_name(act.slug)}


def pull(act, cfg: dict, post=None, now: float | None = None) -> dict:
    snap = snapshot("shopify", "Shopify")
    shop = (cfg.get("shop") or "").strip().removeprefix("https://").strip("/")
    if not shop:
        snap.update(ok=False, error=f"Shopify isn't connected for this profile. Run {connect_command(act.slug)}, "
                                    "or use Connect Shopify in the local editor")
        return snap
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", shop):
        snap.update(ok=False, error="shop must be the store's *.myshopify.com domain")
        return snap
    if post is None:
        tok = token_for(act,shop)
        if not tok:
            snap.update(ok=False, error=f"No Shopify token for {shop}. Run {connect_command(act.slug)} to enter it, "
                                        "or use Connect Shopify in the local editor")
            return snap
        version = cfg.get("api_version","2026-01")
        if not API_VERSION.fullmatch(version):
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


# ---------------------------------------------------------------- command line


def register(sub):
    p = sub.add_parser("shopify", help="connect this profile's Shopify store: connect | status | disconnect")
    p.add_argument("action", nargs="?", choices=["connect", "status", "disconnect"], default="status")
    p.add_argument("--shop", help="the store's address, like yourstore.myshopify.com (asked if left out)")
    p.add_argument("--no-check", action="store_true", help="save without checking the token with Shopify")


def run(act, a) -> int:
    if a.action == "status":
        st = status(act)
        if not st["shop"]:
            print(f"Shopify: not connected. Run {st['connect']} to enter your store and token.")
        elif not st["connected"]:
            print(f"Shopify: {st['shop']}, but no token found. Run {st['connect']} to enter it.")
        else:
            print(f"Shopify: {st['shop']} · token in the {st['token']} (not shown)")
        return 0
    if a.action == "disconnect":
        res = disconnect(act)
        print("Shopify token removed from the Keychain." if res["removed"] else "No Shopify token in the Keychain.")
        if os.environ.get(res["env"]):
            print(f"{res['env']} is still set in your environment. Unset it to disconnect fully.")
        print("The store address stays in act.json. Nothing at Shopify changed; to revoke the token, uninstall "
              "the app in Shopify.")
        return 0
    import getpass
    print("Connect Shopify for this profile. You need the store address and the Admin API access token from a "
          "custom app with read_orders and read_products.\nIn Shopify: Settings → Apps → Develop apps → "
          "Create an app → Configure Admin API scopes → Install → API credentials.")
    shop = a.shop or input("Store address (yourstore.myshopify.com): ")
    token = getpass.getpass("Admin API access token (typing stays hidden): ")
    try:
        res = connect(act, shop, token, check=not a.no_check)
    except (ValueError, OSError) as err:
        print(f"Not connected: {err}")
        return 1
    finally:
        token = ""
    who = f" ({res['name']})" if res["name"] else ""
    print(f"Connected {res['shop']}{who}." + (" Checked with Shopify." if res["checked"] else " Not checked."))
    if res["stored"]:
        print("The token is in this Mac's Keychain, not in any file.")
    else:
        print(f"This computer has no Keychain, so the token wasn't stored. Set {res['env']} in your shell's "
              "environment, then pull.")
    print(f"Next: python3 -m mimh -a {act.slug} pull --only shopify")
    return 0
