"""Build a demo act with FICTIONAL data and render its dashboard. No keys needed.

    python3 examples/demo.py           -> examples/demo-acts/roster.html and Vault/

Everything here is made up: the act, the people, the numbers. The Chartex and Shopify
calls are answered by stand-ins with the same shapes as the real APIs.
"""
import json
import math
import random
import argparse
import tempfile
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from mimh.act import TEMPLATE, new_act  # noqa: E402
from mimh.dashboard import write
from mimh.desk import edit, write as write_desk
from mimh.exports import artist_update, write_private
from mimh.records import record
from mimh import royalties
from mimh.act import Act  # noqa: E402
from mimh.desks import (people_touch, release_tick, show_add, show_count, show_tick,  # noqa: E402
                        travel_add, travel_book)
from mimh.sources import pull  # noqa: E402
from mimh.store import LocalStore  # noqa: E402
from mimh.threads import add_item, render
from mimh.calls import scan  # noqa: E402

random.seed(7)
TODAY = datetime.now(ZoneInfo(TEMPLATE["timezone"])).date()
DAYS = [(TODAY - timedelta(days=89 - i)).isoformat() for i in range(90)]


def chartex_stub(path, **q):
    n = int(q.get("limit_by_latest_days", 28))
    ds = DAYS[-n:]
    if path.startswith("/artists/"):
        return {"data": {"artist_name": "Harbor Lights", "statistics": [
            {"date": d, "spotify-monthly-listeners": int(38000 + i * 160 + 2500 * math.sin(i / 9)),
             "spotify-followers": 9100 + i * 11, "tiktok-creates": 40 + random.randint(0, 25),
             "tiktok-views": 90000 + random.randint(0, 40000)} for i, d in enumerate(ds)]}}
    if path.startswith("/songs/"):
        boost = "TRK1" in path
        return {"data": {"statistics": [
            {"date": d, "tiktok-creates": (60 if boost else 15) + random.randint(0, 20) + (420 if boost and i == len(ds) - 1 else 0),
             "spotify-streams": (14000 if boost else 5200) + i * 40,
             "shazam-counts": (35 if boost else 8) + random.randint(0, 8) + (140 if boost and i == len(ds) - 1 else 0)}
            for i, d in enumerate(ds)]}}
    if path.startswith("/tiktok-sounds/"):
        return {"data": {"totals": {"tiktok_total_video_count": 6120}, "statistics": [
            {"date": d, "tiktok-creates": 70 + int(i * 3.2) + random.randint(0, 20),
             "countries": [{"country_code": "US", "tiktok-creates": 40}, {"country_code": "GB", "tiktok-creates": 14},
                           {"country_code": "AU", "tiktok-creates": 9}, {"country_code": "CA", "tiktok-creates": 7}]}
            for i, d in enumerate(ds)]}}
    raise ValueError(path)


PRODUCTS_NOTE = "Tide vinyl is on pre-order"
CITIES = [("Los Angeles", "CA"), ("Portland", "OR"), ("Seattle", "WA"), ("Austin", "TX"), ("Chicago", "IL"),
          ("Brooklyn", "NY"), ("Denver", "CO")]
PRODUCTS = [("Night Swim tee", 32), ("Tide vinyl", 30), ("Harbor hoodie", 60), ("Tote", 18)]


def shopify_stub(query, variables):
    orders = []
    for i in range(140):
        d = DAYS[-1 - (i * 30 // 140)]
        city, st = random.choices(CITIES, weights=[30, 22, 14, 9, 6, 12, 7])[0]
        items = random.sample(PRODUCTS, random.choice([1, 1, 2]))
        orders.append({"name": f"#{1000 + i}", "createdAt": d + "T12:00:00Z", "cancelledAt": None,
                       "totalPriceSet": {"shopMoney": {"amount": str(sum(p for _, p in items)), "currencyCode": "USD"}},
                       "lineItems": {"edges": [{"node": {"title": t, "quantity": 1}} for t, _ in items]},
                       "shippingAddress": {"city": city, "provinceCode": st, "countryCodeV2": "US"}})
    return {"data": {"orders": {"pageInfo": {"hasNextPage": False}, "edges": [{"node": o} for o in orders]}}}


def on(offset):
    return (TODAY + timedelta(days=offset)).isoformat()


def entry(record_type, key, **fields):
    return {"kind":record_type,"id":key,"set":{"evidence":f"Demo memo {key}", **fields}}


def build_demo(base):
    if base.exists() and any(base.iterdir()):
        raise ValueError("Use an empty demo directory. The demo never deletes existing data.")
    a = new_act("harbor-lights", "Harbor Lights", "Dana Reyes", "dana@example.com", base=base)
    d = json.loads((a.root / "act.json").read_text())
    rel = (TODAY + timedelta(days=12)).isoformat()
    d.update(team="Demo · a fictional act", genre="indie pop", audience="18-30, coastal cities",
             releases=[{"title": "Night Swim", "date": rel, "type": "single"}], offers=["Night Swim tee", "Tide vinyl"],
             focus=["Night Swim single", "Grow the email list"],
             rules={**d["rules"], "personal_notes": ["congrats on the new apartment"]},
             sources={"chartex": {"spotify_artist_id": "DEMO", "songs": [{"title": "Night Swim", "spotify_track_id": "TRK1"},
                                                                         {"title": "Low Tide", "spotify_track_id": "TRK2"}],
                                  "tiktok_sounds": [{"title": "Night Swim (sped up)", "id": "777", "target": 12000}]},
                      "spotify_for_artists": {"csv_dir": "imports/spotify"},
                      "apple_music_for_artists": {"csv_dir": "imports/apple"},
                      "shopify": {"shop": "harbor-lights-demo.myshopify.com", "days": 30,
                                  "preorder": {"match": "vinyl", "pressing_min": 300}}},
             links=[{"label": "Spotify for Artists", "url": "https://artists.spotify.com"},
                    {"label": "Shopify admin", "url": "https://admin.shopify.com"},
                    {"label": "Chartex", "url": "https://chartex.com"}],
             packet=[{"section": "Snapshot", "label": "Genre", "value": "indie pop"},
                     {"section": "Snapshot", "label": "Next release", "value": "Night Swim (single)"},
                     {"section": "Team", "label": "Booking", "value": "Demo Agency", "url": "https://example.com"},
                     {"section": "Team", "label": "Distributor", "value": "Demo Distribution"},
                     {"section": "Risks", "label": "Open", "value": "Video budget not set"}])
    (a.root / "act.json").write_text(json.dumps(d, indent=2))
    a = Act.load("harbor-lights", base)
    sp = a.work / "imports/spotify"
    sp.joinpath("streams-timeline.csv").write_text("date,streams,listeners\n" + "".join(
        f"{dd},{int(9000 + i * 55 + 1500 * math.sin(i / 5))},{int(5200 + i * 20)}\n" for i, dd in enumerate(DAYS[-60:])))
    sp.joinpath("top-cities.csv").write_text("City,Country,Listeners\nLos Angeles,US,4210\nChicago,US,3900\n"
                                             "Portland,US,2800\nLondon,GB,2650\nSeattle,US,2100\nBrooklyn,US,1900\n")
    (a.work / "imports/apple/songs.csv").write_text("Song,Plays,Shazams\nNight Swim,8120,44\nLow Tide,3010,6\nGlass,1400,2\n")
    pull(a, chartex={"get": chartex_stub}, shopify={"post": shopify_stub})
    import time as _t
    a.sources["youtube"] = {"videos": [{"title": "Night Swim", "id": "AAAAAAAAAAA"}, {"title": "Low Tide", "id": "BBBBBBBBBBB"}],
                            "green_per_hour": 100}
    (a.root / "act.json").write_text(a.to_json())
    yt = {"AAAAAAAAAAA": 40000, "BBBBBBBBBBB": 9000}
    t0 = _t.time() - 24 * 3600
    for h in range(25):     # a full comparison day before crossing the target
        yt["AAAAAAAAAAA"] += 35 + h * 2 + (91 if h == 24 else 0)
        yt["BBBBBBBBBBB"] += 22
        pull(a, only=["youtube"], youtube={"now": t0 + h * 3600, "get": lambda ids: {"items": [
            {"id": i, "statistics": {"viewCount": str(yt[i])}} for i in ids]}})

    st = LocalStore(a.home, a)
    st.queue_content(run_id="demo", persona="marketing", title="Drop-day hook", channel="TikTok",
                     body="the song you've been swimming to all month is finally out #indiepop #newmusic #nightswim")
    st.draft_email(run_id="demo", persona="chief", to="booking@venue.example", subject="Harbor Lights, spring hold",
                   body="Hi, Harbor Lights would love to talk about a spring date. Could we find a time?",
                   source="https://venue.example/booking")
    t = a.root / "call.vtt"
    t.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:05.000\n<v Dana>Okay, we're locking the release date for Night Swim.\n\n"
                 "00:00:06.000 --> 00:00:10.000\n<v Sam>I'll send the stems to the mix engineer by Friday.\n\n"
                 "00:00:11.000 --> 00:00:15.000\n<v Dana>Still not sure about the video budget, let's come back to it.\n")
    imports = a.work / "imports" / "calls"
    imports.mkdir(exist_ok=True,parents=True)
    (imports / "planning.json").write_text(json.dumps({
        "title":"Release planning","start":on(-2),"attendees":["Dana Reyes","Sam Cole"],
        "transcript":t.read_text(),"summary":"Review launch week, stems and the outstanding video budget."
    }))
    name = scan([a],shared_enabled=False)["imported"][a.slug][0]
    add_item(a, run_id="demo", transcript=name, kind="decision", what="Release date locked", quote="locking the release date for Night Swim")
    add_item(a, run_id="demo", transcript=name, kind="action", what="Send stems to the mix engineer", owner="Sam",
             due=(TODAY + timedelta(days=(4-TODAY.weekday())%7)).isoformat(), quote="send the stems to the mix engineer by Friday")
    add_item(a, run_id="demo", transcript=name, kind="open_question", what="Video budget", quote="not sure about the video budget")
    render(a, name)
    release_tick(a, "Night Swim", "final_assets", "metacheck passed: 3 songs, ready to deliver")
    release_tick(a, "Night Swim", "press", "Demo press log 42")
    release_tick(a, "Night Swim", "presave", "Demo pre-save 43")
    release_tick(a, "Night Swim", "apple_pitch", "Demo receipt 44")
    release_tick(a, "Night Swim", "delivered", "distributor confirmation DEMO-88213")
    s = show_add(a, "Portland", (TODAY - timedelta(days=19)).isoformat(), "Demo Hall", cap=450)
    show_count(a, s["id"], 300, day=(TODAY - timedelta(days=40)).isoformat())
    show_count(a, s["id"], 430, day=(TODAY - timedelta(days=20)).isoformat())
    show_tick(a, s["id"], "settlement", "settlement-portland.pdf")
    show_tick(a, s["id"], "invoice", "invoice DEMO-0042")
    shows = {}
    for city, days_out, cap, counts in (("Los Angeles", 24, 500, [120, 210, 260]), ("Chicago", 27, 300, [60, 95, 104]),
                                        ("Brooklyn", 30, 350, [80, 150, 205])):
        sh = show_add(a, city, (TODAY + timedelta(days=days_out)).isoformat(), "Demo Venue", cap=cap,
                      tickets="https://example.com/tickets")
        shows[city] = sh["id"]
        show_tick(a,sh["id"],"announce","Demo venue announcement")
        show_tick(a,sh["id"],"visa","Demo review · domestic dates")
        for i, c in enumerate(counts):
            show_count(a, sh["id"], c, day=(TODAY - timedelta(days=15 - i * 7)).isoformat(), source="promoter")
        if city == "Los Angeles":
            show_tick(a, sh["id"], "announce", "announced on socials")
            show_tick(a, sh["id"], "travel", "booked, see travel")
    leg = travel_add(a, (TODAY + timedelta(days=23)).isoformat(), "Portland to Los Angeles", "flight", "AM flight")
    travel_book(a, leg["id"], "locator DEMO42")
    travel_add(a, (TODAY + timedelta(days=25)).isoformat(), "Los Angeles to Chicago", "flight")
    travel_add(a, (TODAY + timedelta(days=24)).isoformat(), "LA hotel, 2 nights", "hotel")
    people_touch(a, "Demo Promoter", "Demo Venue", 14, day=(TODAY - timedelta(days=20)).isoformat())
    people_touch(a, "Demo Publicist", "Demo PR", 7, day=(TODAY - timedelta(days=3)).isoformat())
    people_touch(a, "Demo Label", "Demo Records", 30, day=(TODAY - timedelta(days=12)).isoformat())
    record(a,[
        entry("invoice","hall-42",entry="Portland settlement",counterparty="Demo Hall",owner="Dana Reyes",
              reference="INV-0042",amount="3200",due=on(-6),rate="15",excluded="200",evidence="Signed settlement 42"),
        entry("receipt","deposit",invoice="hall-42",amount="1000",reference="DEMO-DEP-42",date=on(-12)),
        entry("invoice","sync",entry="Night Swim sync",counterparty="Signal Works",owner="Dana Reyes",
              amount="1500",due=on(8),rate="15",evidence="License invoice 15"),
        entry("expense","crew",name="West coast crew",partner="Demo Crew",amount="1750",stage="committed",
              owner="Sam Cole",due=on(6)),
        entry("plan","la",show=shows["Los Angeles"],owner="Sam Cole",costs="5700",ticket="22",
              target="440",guarantee="2250",share="80",house="850"),
        entry("plan","chi",show=shows["Chicago"],owner="Sam Cole",costs="3600",ticket="19",
              target="260",guarantee="1800",share="85",house="700"),
        entry("right","splits",name="Night Swim",isrc="USRC12600001",check="splits",stage="verified",
              owner="Dana Reyes",scope="Writer shares",evidence="Demo split sheet signed by both writers"),
        entry("right","match",name="Night Swim",isrc="USRC12600001",check="mlc",stage="requested",
              owner="Dana Reyes",scope="Confirm work and recording match",due=on(4)),
        entry("goal","mail",name="Night Swim pre-save",metric="Email opt-ins",channel="Live clips",
              owner="Sam Cole",baseline="1200",target="2000",budget="900",start=on(-16),due=on(12),
              hypothesis="Does the live chorus bring more listeners to the mailing list than the studio cut?"),
        *[entry("reading",f"week-{i}",goal="mail",date=on(offset),total=str(total),spent=str(spent),
                evidence=f"Demo sign-up export {i}") for i,(offset,total,spent) in enumerate([
                (-15,1210,60),(-12,1295,120),(-9,1375,190),(-6,1415,280),(-4,1490,370),(-2,1540,430),(0,1620,540)])]
    ],by="Dana Reyes",today=TODAY)

    royalties.save(a, royalties.reconcile(a,royalties.read_text(ROOT / "royalties.csv"),
        catalog=royalties.read_text(ROOT / "catalog.csv"), expected=["USD=244.21","EUR=25"]))

    creator = new_act("june-park","June Park","Lee Park",base=base,talent="creator")
    creator.team="Demo · a fictional creator"
    creator.focus=["Two long-term partnerships","Launch the studio series"]
    creator.genre="Video creator"
    (creator.root / "act.json").write_text(creator.to_json())
    record(creator,[
        entry("deal","stride",name="Studio series",partner="Strideworks",kind="brand",stage="contracted",
              category="Footwear",territory="US,CA",start=on(-15),end=on(18),exclusive="yes",exclusive_end=on(40),
              usage="Organic Reels and Shorts in the US and Canada",paid_until=on(4),usage_end=on(18),notice=on(6),
              ai="excluded",fee="9000",owner="Lee Park",evidence="Demo agreement SW-82 · clauses 3 and 6"),
        entry("deal","north",name="Eastside run club",partner="Mile Eight",kind="brand",stage="offered",
              category="Footwear",territory="US",start=on(10),end=on(35),exclusive="no",usage_end=on(60),
              usage="Two original videos and paid cutdowns",ai="excluded",fee="12500",owner="Lee Park",
              next="Respond to Mile Eight",due=on(0),evidence="Demo offer ME-33 · proposed dates"),
        entry("delivery","cut",deal="stride",name="Review the first studio cut",owner="June Park",due=on(1),
              stage="review",sponsored="yes",disclosure="Spoken and onscreen at the start"),
        entry("delivery","reel",deal="stride",name="Vertical cut for Reels",owner="June Park",due=on(7),
              sponsored="yes",disclosure="Open with a spoken and visible disclosure"),
        entry("invoice","studio",entry="Studio series · installment one",counterparty="Strideworks",amount="4500",
              rate="15",deal="stride",reference="JP-404",owner="Lee Park",due=on(5)),
        entry("expense","edit",name="Series edit",partner="Field Post",amount="650",owner="Lee Park",due=on(3),stage="committed"),
        entry("task","scope",name="Confirm revision limit with the producer",owner="Lee Park",due=on(1))
    ],by="Lee Park",today=TODAY)
    group = new_act("atlas-choir","Atlas Choir","Cam Ellis",base=base,talent="group")
    group.team="Demo · a fictional duo"
    group.focus=["Finish the EP","Clear the second single"]
    group.releases=[{"title":"Birdsong","date":on(37),"type":"EP"}]
    (group.root / "act.json").write_text(group.to_json())
    record(group,[
        entry("right","sample",name="Birdsong",isrc="USRC12600009",check="sample",stage="issue",
              owner="Cam Ellis",scope="Verify permission for the intro before delivery",due=on(2)),
        entry("right","master",name="Birdsong",isrc="USRC12600009",check="master",stage="review",
              owner="Cam Ellis",scope="Check the producer letter",due=on(5)),
        entry("task","stems",name="Send the instrumental mix for review",owner="Cam Ellis",due=on(0)),
        entry("deal","signal",name="Opening titles",partner="Field Films",kind="sync",stage="negotiating",
              category="Film",territory="WORLD",start=on(50),end=on(415),usage_end=on(415),
              usage="Festival screenings",fee="6500",ai="excluded",exclusive="no",owner="Cam Ellis",
              due=on(3),next="Request a narrower music edit"),
        entry("goal","waitlist",name="EP listening party",metric="Guest RSVPs",owner="Cam Ellis",
              baseline="0",target="150",start=on(-9),due=on(10),budget="250",
              hypothesis="Test a first-listen invitation in the newsletter."),
        entry("reading","first",goal="waitlist",date=on(-1),total="96",spent="115"),
    ],by="Cam Ellis",today=TODAY)
    acts=[a,creator,group]
    (base / ".fictional-roster").write_text("Demo data only.\n")
    for artist in acts:
        write(artist)
        write_private(artist.root / "artist-update.html",artist_update(artist),suffix=".html")
    write_desk(acts,base / "roster.html",demo=True)
    return acts


def main():
    parser = argparse.ArgumentParser(description="Create a fictional demo in examples/demo-acts. Existing files are kept.")
    parser.add_argument("--edit",action="store_true",help="open the optional local editor")
    parser.add_argument("--fresh",action="store_true",help="make a separate demo copy")
    args = parser.parse_args()
    base = ROOT / "demo-acts"
    if args.fresh:
        base.mkdir(exist_ok=True)
        base = Path(tempfile.mkdtemp(dir=base,prefix="_demo-"))
    if (base / "roster.html").exists():
        if not (base/".fictional-roster").is_file() or base.is_symlink():
            raise ValueError("Existing folder has no demo marker. Use --fresh to create a separate fictional copy.")
        acts = Act.all(base)
        for a in acts:
            write(a)
        write_desk(acts,base / "roster.html",demo=True)
        print("Reusing the existing fictional demo. Use --fresh for a separate copy.")
    else:
        acts = build_demo(base)
    print(base / "roster.html")
    print(base / "Vault")
    if args.edit:
        return edit(acts,base / "roster.html",by="Demo manager",demo=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
