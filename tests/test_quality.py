"""Only fictional fixtures. No account, key or paid model is used here."""
from datetime import date
from types import SimpleNamespace

from mimh.act import new_act
from mimh.cli import main
from mimh.refresh import run
from mimh.sources import chartex, shopify, signal_board
from mimh.sources.base import snapshot
from test_sources import ORDER


def test_weekly_counts_need_consecutive_observed_days(act):
    data=[{"date":f"2026-12-{i:02d}","tiktok-creates":1,"shazam-counts":25} for i in range(1,15)]
    def sample(*a,**kw):
        return {"data":{"statistics":data}}
    config={"songs":[{"spotify_track_id":"123","title":"Light"}],"tiktok_sounds":["456","456"]}
    raw=chartex.pull(act,config,get=sample)
    assert raw["kpis"]["sound_creates_7d"]["value"]==7
    assert raw["kpis"]["shazams_7d"]["value"]==175
    data[3].pop("tiktok-creates")
    raw=chartex.pull(act,config,get=sample)
    assert raw["tables"]["sounds"]["rows"][0][3]=="–"
    assert raw["kpis"]["sound_creates_7d"]["value"]==7
    data.pop(10)
    raw=chartex.pull(act,config,get=sample)
    assert not raw["kpis"] and not raw["alerts"] and raw["notes"]
    assert raw["tables"]["shazam"]["rows"][0][1] is None


def test_stale_data_is_not_a_current_signal_or_trigger(act,monkeypatch):
    metric=snapshot("chartex","Chartex")
    metric["alerts"]=[{"kind":"sound_spike","title":"Outdated","as_of":"2001-01-01","detail":"Historical"}]
    active, health=signal_board({"chartex":metric},date.today(),metric["pulled_at"])
    assert not active and health[0]["status"]=="stale"
    monkeypatch.setattr("mimh.sources.pull",lambda *a,**k:{"chartex":metric})
    def fail(*a,**k):
        raise AssertionError("Should not run a model")
    monkeypatch.setattr("mimh.cli.Agent",fail)
    assert main(["-a",act.slug,"pull","--react"])==0
    assert not (act.home/"outbox").exists() or not list((act.home/"outbox").glob("*.json"))


def test_shopify_uses_current_value_excludes_removed_units_and_partial_pages(act):
    order=ORDER("#1",65,"Seattle",[("Vinyl LP",3),("Vinyl LP",1)])
    order["currentTotalPriceSet"]={"shopMoney":{"currencyCode":"USD","amount":"19.99"}}
    order["lineItems"]["edges"][0]["node"]["currentQuantity"]=0
    def fetch(q,v):
        assert "currentQuantity" in q and "currentTotalPriceSet" in q
        return {"data":{"orders":{"pageInfo":{"hasNextPage":False},"edges":[{"node":order}]}}}
    cfg=dict(act.sources["shopify"],preorder={"match":"vinyl","pressing_min":2})
    s=shopify.pull(act,cfg,post=fetch)
    assert s["kpis"]["revenue"]["value"]==19.99 and s["kpis"]["preorders"]["value"]==1
    assert s["tables"]["products"]["rows"]==[["Vinyl LP",1,1]] and not s["alerts"]
    order["lineItems"]["pageInfo"]={"hasNextPage":True}
    s=shopify.pull(act,cfg,post=fetch)
    assert "preorders" not in s["kpis"] and "products" not in s["tables"] and s["notes"]


def test_shop_token_requires_one_matching_scope(act,monkeypatch):
    monkeypatch.setenv("SHOPIFY_ADMIN_TOKEN","fixture-global")
    monkeypatch.setenv("MIMH_SHOPIFY_SHOP","shop-a.myshopify.com")
    monkeypatch.delenv("MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS",raising=False)
    assert not shopify.token_for(act,"shop-b.myshopify.com")
    assert shopify.token_for(act,"shop-a.myshopify.com")=="fixture-global"
    monkeypatch.setenv("MIMH_SHOPIFY_TOKEN_HARBOR_LIGHTS","fixture-one")
    assert shopify.token_for(act,"shop-b.myshopify.com")=="fixture-one"


def test_roster_refresh_respects_disabled_acts_and_explicit_agent_consent(act,acts):
    other=new_act("other-act","Other Act","Pat",base=acts)
    for a in (act,other):
        a.sources["youtube"]={"videos":["abcdefghijk"]}
        a.daily=a==act
        (a.root/"act.json").write_text(a.to_json())
    args=SimpleNamespace(act=None,youtube=False,with_agents=False)
    calls=[]
    assert run(args,lambda cmd:calls.append(cmd))==0
    assert calls==[["-a",act.slug,"calls","scan"],["-a",act.slug,"pull","--no-calls"],
                   ["-a",act.slug,"batch"],["dashboard"]]
    calls.clear()
    args.youtube=True
    assert run(args,lambda cmd:calls.append(cmd))==0
    assert calls==[["-a",act.slug,"pull","--no-calls","--only","youtube"],["dashboard"]]
    calls.clear()
    args.with_agents=True
    assert run(args,lambda cmd:calls.append(cmd))==0
    assert "--react" in calls[0]
