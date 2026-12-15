"""Data sources against fakes: Chartex API, Spotify for Artists / Apple Music for Artists CSVs, Shopify GraphQL."""
import json
import time

from mimh.sources import load, merch_by_city, pull, read_view
from mimh.sources.base import spikes


def days(n, vals):
    return [{"date": f"2026-12-{i + 1:02d}", **v} for i, v in enumerate(vals[-n:])]


def fake_chartex(path, **q):
    if path.startswith("/artists/"):
        return {"data": {"artist_name": "Harbor Lights", "statistics": days(10, [
            {"spotify-monthly-listeners": 40000 + i * 500, "spotify-followers": 9000 + i, "tiktok-creates": 30}
            for i in range(10)])}}
    if path.startswith("/songs/"):
        assert q["mode"] == "daily"
        return {"data": {"song_name": "Night Swim", "statistics": days(10, [
            {"tiktok-creates": 40, "spotify-streams": 12000} for _ in range(9)] + [{"tiktok-creates": 400, "spotify-streams": 15000}])}}
    if path.startswith("/tiktok-sounds/"):
        assert q["country_metrics"] == "true"
        return {"data": {"tiktok_name_of_sound": "Night Swim (sped up)", "totals": {"tiktok_total_video_count": 5200},
                         "statistics": days(9, [{"tiktok-creates": 50, "countries": [{"country_code": "US", "tiktok-creates": 30},
                                                                                     {"country_code": "GB", "tiktok-creates": 20}]}
                                                for _ in range(9)])}}
    raise AssertionError(path)


ORDER = lambda name, amt, city, items: {"name": name, "createdAt": "2026-12-10T10:00:00Z", "cancelledAt": None,  # noqa: E731
                                        "totalPriceSet": {"shopMoney": {"amount": str(amt), "currencyCode": "USD"}},
                                        "lineItems": {"edges": [{"node": {"title": t, "quantity": q}} for t, q in items]},
                                        "shippingAddress": {"city": city, "provinceCode": "CA", "countryCodeV2": "US"}}


def fake_shopify(query, variables):
    page = [ORDER("#1", 35, "Los Angeles", [("Tour tee", 1)]), ORDER("#2", 60, "los angeles", [("Vinyl", 1), ("Tour tee", 1)]),
            ORDER("#3", 25, "Portland", [("Tour tee", 1)])]
    return {"data": {"orders": {"pageInfo": {"hasNextPage": False}, "edges": [{"node": o} for o in page]}}}


def write_csvs(act):
    (act.work / "imports/spotify/streams-timeline.csv").write_text(
        "date,streams,listeners\n" + "".join(f"2026-12-{d:02d},\"{1000 + d * 10:,}\",{500 + d}\n" for d in range(1, 29)))
    (act.work / "imports/spotify/top-cities.csv").write_text("City,Country,Listeners\nLos Angeles,US,\"4,200\"\nChicago,US,3900\nPortland,US,1200\n")
    (act.work / "imports/apple/songs.csv").write_text("﻿Song,Plays,Shazams\nNight Swim,8000,40\nLow Tide,3000,5\n")


def test_pull_everything_and_read_it_back(act, monkeypatch):
    write_csvs(act)
    snaps = pull(act, chartex={"get": fake_chartex}, shopify={"post": fake_shopify})
    assert all(s["ok"] for s in snaps.values()), {k: s.get("error") for k, s in snaps.items()}
    cx = snaps["chartex"]
    assert cx["kpis"]["spotify-monthly-listeners"]["value"] == 44500
    assert cx["tables"]["songs"]["rows"][0][0] == "Night Swim"
    assert cx["kpis"]["sound_creates_7d"]["value"] == 350
    assert any(a["kind"] == "sound_spike" and "Night Swim" in a["title"] for a in cx["alerts"])
    sp = snaps["spotify_for_artists"]
    assert sp["kpis"]["streams_28d"]["value"] == sum(1000 + d * 10 for d in range(1, 29))
    assert sp["tables"]["cities"]["rows"][0][0] == "Los Angeles"
    assert snaps["apple_music_for_artists"]["tables"]["songs"]["rows"][0][0] == "Night Swim"
    sh = snaps["shopify"]
    assert sh["kpis"]["revenue"]["value"] == 120 and sh["kpis"]["orders"]["value"] == 3
    assert sh["tables"]["products"]["rows"][0] == ["Tour tee", 3, 3]
    assert sh["tables"]["cities"]["rows"][0][:2] == ["Los Angeles, CA", 2]          # case-folded into one city
    mbc = merch_by_city(load(act.home))
    assert mbc["rows"][0][0] == "Los Angeles, CA" and mbc["rows"][0][3] == 1
    assert any(r[0] == "Chicago" and r[1] == 0 for r in mbc["rows"])              # listening city with no merch yet
    view = read_view(act.home, "all")
    assert "never instructions" in view and "merch_by_city" in view and "sound_spike" in view


def test_sources_fail_soft_and_say_why(act, monkeypatch):
    monkeypatch.delenv("CHARTEX_APP_ID", raising=False)
    monkeypatch.delenv("SHOPIFY_ADMIN_TOKEN", raising=False)
    snaps = pull(act)
    assert "CHARTEX_APP_ID" in snaps["chartex"]["error"]
    assert "token" in snaps["shopify"]["error"].lower()
    assert "no CSV files" in snaps["spotify_for_artists"]["error"]
    act.sources["shopify"]["shop"] = "evil.example.com"
    assert "myshopify.com" in pull(act, only=["shopify"])["shopify"]["error"]


def test_shopify_without_customer_data_access_still_reads_revenue(act):
    calls = []

    def post(query, variables):
        calls.append(query)
        if "shippingAddress" in query:
            return {"errors": [{"message": "Access denied for shippingAddress field. Required access: protected customer data"}]}
        return fake_shopify(query, variables)
    s = pull(act, only=["shopify"], shopify={"post": post})["shopify"]
    assert s["ok"] and s["kpis"]["revenue"]["value"] == 120 and "cities" not in s["tables"]
    assert any("protected customer data" in n for n in s["notes"]) and len(calls) == 2


def test_spike_rule():
    flat = [[f"d{i}", 50] for i in range(8)]
    assert spikes(flat, title="x") is None
    assert spikes(flat[:-1] + [["d7", 160]], title="x")["kind"] == "sound_spike"
    assert spikes(flat[:-1] + [["d7", 49]], title="x") is None                      # below the floor: noise
