"""Connecting a profile's Shopify store: the person types the store and token; the token goes to the
Keychain, never a file. Every call to Shopify here is a stand-in, and every name is fictional."""
import argparse
import json

import pytest
from playwright.sync_api import expect

from mimh import desk, setup as O
from mimh.act import Act
from mimh.sources import shopify as SH
from test_desk import chromium, page  # noqa: F401  (the offline Chromium page fixtures)

TOKEN = "fixture" + "-token-" + "abc123" * 4          # made up; not a real token's shape


def answer(shop="harbor-lights-merch.myshopify.com", name="Harbor Lights Merch"):
    def post(query, variables):
        assert "shop" in query
        return {"data": {"shop": {"name": name, "myshopifyDomain": shop}}}
    return post


@pytest.mark.parametrize("typed", ["harbor-lights-merch", "Harbor-Lights-Merch.myshopify.com",
                                   "https://harbor-lights-merch.myshopify.com/",
                                   "https://admin.shopify.com/store/harbor-lights-merch/orders"])
def test_the_store_address_is_understood_however_it_is_pasted(typed):
    assert SH.normalize_shop(typed) == "harbor-lights-merch.myshopify.com"


@pytest.mark.parametrize("typed", ["", "evil.example.com", "harbor lights", "https://example.com/admin"])
def test_a_wrong_store_address_says_where_to_find_the_right_one(typed):
    with pytest.raises(ValueError, match="myshopify.com"):
        SH.normalize_shop(typed)


def test_connect_checks_the_token_then_keeps_it_out_of_every_file(act):
    saved = {}
    res = SH.connect(act, "harbor-lights-merch", TOKEN, post=answer(), save=lambda slug, tok: saved.update({slug: tok}))
    assert res == {"shop": "harbor-lights-merch.myshopify.com", "name": "Harbor Lights Merch", "stored": "Keychain",
                   "checked": True, "env": ""}
    assert saved == {"harbor-lights": TOKEN}
    data = json.loads((act.root / "act.json").read_text())
    assert data["sources"]["shopify"]["shop"] == "harbor-lights-merch.myshopify.com"
    assert data["sources"]["shopify"]["days"] == 30                       # other settings kept
    for f in act.root.rglob("*"):
        if f.is_file():
            assert TOKEN.encode() not in f.read_bytes(), f


def test_a_token_shopify_refuses_saves_nothing(act):
    before = (act.root / "act.json").read_bytes()
    saved = []

    def refused(query, variables):
        raise RuntimeError("Provider request returned HTTP 401. Check credentials and permissions.")

    with pytest.raises(ValueError, match="didn't accept that token") as err:
        SH.connect(act, "harbor-lights-merch", TOKEN, post=refused, save=lambda *a: saved.append(a))
    assert TOKEN not in str(err.value)
    assert saved == [] and (act.root / "act.json").read_bytes() == before


def test_a_token_from_another_store_is_refused(act):
    with pytest.raises(ValueError, match="different store"):
        SH.connect(act, "harbor-lights-merch", TOKEN, post=answer(shop="someone-else.myshopify.com"),
                   save=lambda *a: None)


def test_something_that_isnt_a_token_is_refused_before_anything_is_sent(act):
    calls = []
    with pytest.raises(ValueError, match="Admin API access token"):
        SH.connect(act, "harbor-lights-merch", "paste here", post=lambda *a: calls.append(a), save=lambda *a: None)
    assert calls == []


def test_the_token_is_found_in_the_environment_first_then_the_keychain(act, monkeypatch):
    monkeypatch.delenv("MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS", raising=False)
    monkeypatch.delenv("SHOPIFY_ADMIN_TOKEN", raising=False)
    monkeypatch.setattr(SH, "_keychain_token", lambda slug: "from-keychain" if slug == "harbor-lights" else "")
    assert SH.token_for(act, "harbor-lights-merch.myshopify.com") == "from-keychain"
    monkeypatch.setenv("MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS", "from-environment")
    assert SH.token_for(act, "harbor-lights-merch.myshopify.com") == "from-environment"


def test_status_says_where_the_token_is_never_what_it_is(act, monkeypatch):
    monkeypatch.delenv("MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS", raising=False)
    monkeypatch.delenv("SHOPIFY_ADMIN_TOKEN", raising=False)
    monkeypatch.setattr(SH, "_keychain_has", lambda slug: False)
    st = SH.status(act)
    assert st["shop"] == "harbor-lights-merch.myshopify.com" and not st["connected"]
    assert st["connect"] == "python3 -m mimh -a harbor-lights shopify connect"
    monkeypatch.setattr(SH, "_keychain_has", lambda slug: True)
    assert SH.status(act) == {**st, "connected": True, "token": "Keychain"}
    assert SH.status(act, look=False)["connected"] is False


def test_a_pull_without_a_connection_tells_the_person_to_connect(act, monkeypatch):
    monkeypatch.delenv("MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS", raising=False)
    monkeypatch.delenv("SHOPIFY_ADMIN_TOKEN", raising=False)
    monkeypatch.setattr(SH, "_keychain_token", lambda slug: "")
    snap = SH.pull(act, {"shop": "harbor-lights-merch.myshopify.com"})
    assert not snap["ok"] and "shopify connect" in snap["error"] and "Connect Shopify" in snap["error"]
    assert "shopify connect" in SH.pull(act, {})["error"]


def test_the_command_asks_for_the_store_and_a_hidden_token(act, monkeypatch, capsys):
    import getpass
    monkeypatch.setattr("builtins.input", lambda prompt="": "harbor-lights-merch")
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": TOKEN)
    monkeypatch.setattr(SH, "http_json", lambda method, url, headers, body: answer()(body["query"], {}))
    monkeypatch.setattr(SH.sys, "platform", "linux")            # no Keychain: the variable to set is named
    code = SH.run(act, argparse.Namespace(action="connect", shop=None, no_check=False))
    out = capsys.readouterr().out
    assert code == 0 and "Connected harbor-lights-merch.myshopify.com (Harbor Lights Merch)" in out
    assert "MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS" in out and TOKEN not in out


def test_doctor_points_to_shopify_connect(acts, monkeypatch, tmp_path):
    from mimh.setup import Probe
    probe = Probe(platform="linux", env={}, which=lambda n: None, keychain=lambda s, a: False)
    check = next(c for c in O.module_checks("sources", probe, acts) if c["label"] == "Shopify")
    assert check["status"] == O.WARN and "no token for harbor-lights" in check["detail"]
    assert "python3 -m mimh -a harbor-lights shopify connect" in check["fix"]
    probe = Probe(platform="darwin", env={}, which=lambda n: None, keychain=lambda s, a: s == SH.KEYCHAIN)
    check = next(c for c in O.module_checks("sources", probe, acts) if c["label"] == "Shopify")
    assert check["status"] == O.OK and "value" not in check["fix"]
    empty = tmp_path / "empty"
    empty.mkdir()
    check = next(c for c in O.module_checks("sources", probe, empty) if c["label"] == "Shopify")
    assert check["detail"] == "not connected" and "shopify connect" in check["fix"]


def test_setup_offers_shopify_only_with_data_pulls_and_a_profile(capsys):
    p = {"profile": {"slug": "riverside"}, "config": {"modules": ["sources"]}}
    asked = []
    assert O.offer_shopify(p, ask=lambda q: asked.append(q) or "n") is False
    assert asked and "Connect a Shopify store for riverside" in asked[0]
    assert "python3 -m mimh -a riverside shopify connect" in capsys.readouterr().out
    assert O.offer_shopify({"profile": {"slug": "riverside"}, "config": {"modules": []}},
                           ask=lambda q: pytest.fail("asked without data pulls")) is False


def test_the_editor_asks_for_the_store_and_token_and_never_shows_the_token(page, act, monkeypatch, tmp_path):
    seen = {}

    def fake_connect(a, shop, token, **kw):
        seen.update(shop=shop, token=token)
        return {"shop": SH.normalize_shop(shop), "name": "Harbor Lights Merch", "stored": "Keychain",
                "checked": True, "env": ""}

    connected = {"done": False}
    monkeypatch.setattr(desk, "shopify_connect", fake_connect)
    monkeypatch.setattr(desk, "shopify_status", lambda a, look=True: {
        "shop": "harbor-lights-merch.myshopify.com", "connected": connected["done"],
        "token": "Keychain" if connected["done"] else "", "connect": SH.connect_command(a.slug)})
    desk.open_editor(page, [act], tmp_path / "roster.html")
    page.get_by_role("button", name="Harbor Lights").first.click()
    page.get_by_role("button", name="Money").first.click()
    expect(page.locator("main")).to_contain_text("Add the Shopify token")
    page.get_by_role("button", name="Connect Shopify").first.click()
    dialog = page.locator("dialog")
    expect(dialog).to_contain_text("Admin API access token")
    assert dialog.locator("#shop-token").get_attribute("type") == "password"
    assert dialog.locator("#shop-store").input_value() == "harbor-lights-merch.myshopify.com"
    dialog.locator("#shop-token").fill(TOKEN)
    connected["done"] = True
    dialog.get_by_role("button", name="Connect").click()
    expect(page.locator("#toast")).to_contain_text("Shopify connected")
    expect(page.locator("main")).to_contain_text("connected. Merch sales arrive with each pull")
    assert seen == {"shop": "harbor-lights-merch.myshopify.com", "token": TOKEN}
    assert TOKEN not in page.content()
    assert TOKEN not in (act.root / "act.json").read_text()


def test_the_snapshot_desk_tells_the_person_how_to_connect(page, act, tmp_path, monkeypatch):
    monkeypatch.setattr(SH, "_keychain_has", lambda slug: False)
    monkeypatch.delenv("MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS", raising=False)
    out = tmp_path / "roster.html"
    desk.write([act], out)
    page.goto(out.as_uri() + "#money/harbor-lights")
    expect(page.locator("main")).to_contain_text("Enter your Shopify info to connect")
    expect(page.locator("main")).to_contain_text("python3 -m mimh -a harbor-lights shopify connect")
    assert not page.get_by_role("button", name="Connect Shopify").count()
