"""The tour desk: demand by city against the room, and the Bandsintown check. Fictional names, fixed dates,
no network. The cases follow real ones: a 150-cap room with 721 RSVPs the day before presale, a listing at
8:00 PM for a 7:30 show, landing-page ticket links, a presale brief in the wrong market's time, a recreated
listing with a new event ID, and a sold-out show with no sold-out flag."""
import json
from datetime import date, datetime
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import pytest

from mimh import tour
from mimh.act import Act
from mimh.briefing import snapshot
from mimh.cli import main
from mimh.dashboard import build
from mimh.desks import show_add, show_count, shows

TODAY = date(2027, 3, 3)
STAMP = datetime(2027, 3, 3, 12, 0, tzinfo=ZoneInfo("America/Los_Angeles")).timestamp()


def _event(eid, city, day, clock="20:00:00", venue="", link="", status="available", rsvps=None, **more):
    ev = {"id": eid, "datetime": f"{day}T{clock}", "on_sale_datetime": "", "lineup": ["Harbor Lights"],
          "venue": {"name": venue or f"{city} Hall", "city": city, "region": "", "country": ""},
          "offers": [{"type": "Tickets", "url": link, "status": status}] if link else []}
    if rsvps is not None:
        ev["rsvp_count"] = rsvps
    ev.update(more)
    return ev


def _listings(act, events, day="2027-03-03", name="bandsintown"):
    d = tour.folder(act) / "bandsintown"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}-{day}.json").write_text(json.dumps(events))


def _signups(act, name, text):
    d = tour.folder(act) / "signups"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text)


def _listeners(act, rows):
    (act.home / "metrics").mkdir(parents=True, exist_ok=True)
    snap = {"source": "spotify_for_artists", "label": "Spotify for Artists", "pulled_at": STAMP, "ok": True,
            "error": None, "kpis": {}, "series": {}, "alerts": [], "notes": [],
            "tables": {"cities": {"label": "Spotify for Artists: cities", "columns": ["City", "Country", "Listeners"],
                                  "rows": rows}}}
    (act.home / "metrics" / "spotify_for_artists.json").write_text(json.dumps(snap))


@pytest.fixture
def run(act):
    """London (150 cap, presale tomorrow), Chicago (400 cap, ten days out) and Portland (sold out by count)."""
    lon = show_add(act, "London", "2027-03-20", "The Lantern Room", 150,
                   "https://www.ticketmaster.co.uk/harbor-lights-london-20-03-2027/event/1F00ABC")
    chi = show_add(act, "Chicago", "2027-03-13", "Lakeview Hall", 400)
    pdx = show_add(act, "Portland", "2027-04-02", "Rose Room", 300)
    show_count(act, pdx["id"], 300, day="2027-03-02", source="promoter email 3/2")
    tour.set_details(act, [lon["id"]], start="19:30", tz="Europe/London", presale="2027-03-04 10:00")
    return {"london": lon["id"], "chicago": chi["id"], "portland": pdx["id"]}


def test_demand_map_flags_room_size_low_interest_and_routing_with_dates(act, run):
    _listings(act, [_event("1001", "London", "2027-03-20", rsvps=721),
                    _event("2002", "Chicago", "2027-03-13", rsvps=12),
                    _event("3003", "Portland", "2027-04-02")])
    _signups(act, "capture-2027-03-01.csv",
             "Email,Phone,City,Country\n" + "".join(f"fan{i}@example.com,555-01{i:02d},Austin,US\n" for i in range(40))
             + "solo@example.com,555-0199,London,UK\n,555-0198,,\n")
    _listeners(act, [["Denver", "US", 9100], ["London", "GB", 2340], ["Chicago", "US", 800]])
    m = tour.demand_map(act, TODAY)
    london, chicago, portland = (next(x for x in m["shows"] if x["show"] == run[k]) for k in ("london", "chicago", "portland"))

    assert london["rsvps"] == {"value": 721, "source": "Bandsintown export", "as_of": "2027-03-03", "listings": 1}
    assert london["listeners"]["rank"] == 2 and london["listeners"]["as_of"] == "2027-03-03"
    [sig] = london["signals"]
    assert sig["kind"] == "over_cap" and sig["value"] == 721 and sig["cap"] == 150 and sig["figure"] == "rsvps"
    assert "Could sell out in presale: consider a bigger room or a second date" in sig["text"]
    assert chicago["signals"][0]["kind"] == "low_interest" and chicago["signals"][0]["days_out"] == 10
    assert portland["rsvps"] is None and portland["signups"] == [] and portland["signals"] == []   # unknown, not zero
    assert portland["tickets"] == {"sold": 300, "cap": 300, "as_of": "2027-03-02"}

    routes = {r["city"]: r for r in m["routes"]}
    assert set(routes) == {"Austin", "Denver"} and routes["Austin"]["signups"][0]["value"] == 40
    assert routes["Denver"]["listeners"]["rank"] == 1 and "London" not in routes
    assert any("1 rows without a city" in n for n in m["notes"])

    signals = tour.demand_signals(act, TODAY)
    assert {s["kind"] for s in signals} == {"over_cap", "low_interest", "no_show_city"}
    assert all(isinstance(s, dict) and s["city"] and s["text"] for s in signals)
    dumped = json.dumps(signals) + json.dumps(m)
    assert "example.com" not in dumped and "555-01" not in dumped    # only a city and a count are read


def test_signups_use_the_newest_file_per_source_and_a_count_column(act):
    _signups(act, "capture-2027-02-01.csv", "City\nAustin\nAustin\n")
    _signups(act, "capture-2027-03-01.csv", "city\nAustin\nAustin\nAustin\n\"Montréal, QC\"\n")
    _signups(act, "texting.csv", "Market,Fans\nAustin,120\nMontreal,7\nnowhere,n/a\n")
    _signups(act, "notes.csv", "Email\nx@example.com\n")
    notes = []
    rows = tour.signups_by_city(act, TODAY, notes)
    by = {(r["source"], r["key"]): r["value"] for r in rows}
    assert by == {("capture", "austin"): 3, ("capture", "montreal"): 1, ("texting", "austin"): 120,
                  ("texting", "montreal"): 7}
    assert any("notes.csv: no city column" in n for n in notes) and any("1 rows without" in n for n in notes)


def test_bandsintown_check_catches_the_real_listing_mistakes(act, run):
    paris = show_add(act, "Paris", "2027-03-25", "Le Phare", 250, "https://www.dice.fm/event/harbor-lights-paris")
    tour.set_details(act, [paris["id"]], start="20:00", tz="Europe/Paris", presale="2027-03-04 18:00",
                     brief_presale="2027-03-04 10:00 Europe/London")
    _listings(act, [
        _event("1001", "London", "2027-03-20", link="https://www.livenation.co.uk/artist/harbor-lights-tickets"),
        _event("2002", "Chicago", "2027-03-13", clock="19:00:00", link="https://bit.ly/hl-chi"),
        _event("3003", "Portland", "2027-04-02", link="https://www.axs.com/events/3003/harbor-lights"),
        _event("3004", "Portland", "2027-04-02", link="https://www.axs.com/events/3003/harbor-lights"),
        _event("4004", "Paris", "2027-03-25", venue="Le Phare", link="https://www.dice.fm/event/harbor-lights-paris"),
        _event("9009", "Leeds", "2027-03-28")])
    res = tour.check(act, TODAY)
    fixes = {sh["city"]: [i["text"] for i in sh["items"] if i["level"] == "fix"] for sh in res["shows"]}

    assert any("Bandsintown lists 20:00 (8:00 PM). The show record says 19:30 (7:30 PM)" in t for t in fixes["London"])
    assert any("Live Nation landing or artist page" in t and "straight to the purchase page" in t for t in fixes["London"])
    assert any("short link (bit.ly)" in t for t in fixes["Chicago"])
    assert any("2 listings for this one show (events 3003, 3004)" in t for t in fixes["Portland"])
    assert any(t.startswith("Events 3003, 3004: The show record says sold out (300 of 300 sold as of 2027-03-02)")
               for t in fixes["Portland"])
    [brief] = [t for t in fixes["Paris"] if t.startswith("Presale")]
    assert "10:00 Europe/London, which is 2027-03-04 11:00 in Paris" in brief and "18:00 local" in brief
    assert len(fixes["Paris"]) == 1                       # the matching listing itself is clean
    assert any("Leeds on 2027-03-28" in i["text"] and "no show on the books" in i["text"] for i in res["loose"])
    assert res["listings"]["source"] == "Bandsintown export"


def test_a_recreated_listing_needs_its_new_id_pinned(act, run):
    _listings(act, [_event("1001", "London", "2027-03-20")], day="2027-03-01")
    first = tour.check(act, TODAY)
    tour.remember(act, first, TODAY)
    assert not any("event ID changed" in i["text"] for sh in first["shows"] for i in sh["items"])
    _listings(act, [_event("1099", "London", "2027-03-20")], day="2027-03-03")
    again = tour.check(act, TODAY)
    london = next(sh for sh in again["shows"] if sh["id"] == run["london"])
    [moved] = [i["text"] for i in london["items"] if "event ID changed" in i["text"]]
    assert "from 1001 to 1099" in moved and "RSVPs started over" in moved and "--bit-id 1099" in moved
    tour.remember(act, again, TODAY)
    assert any("event ID changed" in i["text"] for i in next(
        sh for sh in tour.check(act, TODAY)["shows"] if sh["id"] == run["london"])["items"])   # until pinned
    tour.set_details(act, [run["london"]], bandsintown_id="1099")
    assert not any("event ID changed" in i["text"] for sh in tour.check(act, TODAY)["shows"] for i in sh["items"])


def test_time_zone_ticket_link_on_sale_and_sold_out_flags(act, run):
    tour.set_details(act, [run["chicago"]], start="20:00", tz="America/Chicago", onsale="2027-03-01 10:00",
                     sold_out="venue email 3/2: sold out")
    _listings(act, [
        _event("1001", "London", "2027-03-20", clock="19:30:00+01:00", venue="The Lantern Room",
               link="https://www.ticketmaster.co.uk/harbor-lights-london-20-03-2027/event/1F00ABC"),
        _event("2002", "Chicago", "2027-03-13", venue="Lakeview Hall", sold_out=True,
               on_sale_datetime="2027-03-01T10:00:00")])
    res = tour.check(act, TODAY)
    london = [i["text"] for sh in res["shows"] if sh["city"] == "London" for i in sh["items"] if i["level"] == "fix"]
    chicago = [i["text"] for sh in res["shows"] if sh["city"] == "Chicago" for i in sh["items"] if i["level"] == "fix"]
    assert london == ["The time zone is off. Bandsintown has 19:30 at UTC+01:00, which is 18:30 at the venue "
                      "(Europe/London). Set the event's time zone to the venue's."]
    assert chicago == ["No ticket link, and tickets have been on sale since 2027-03-01 10:00. "
                       "Add the link to the purchase page."]     # sold out on both sides: no sold-out fix
    tour.set_details(act, [run["chicago"]], not_sold_out=True)
    texts = [i["text"] for sh in tour.check(act, TODAY)["shows"] if sh["city"] == "Chicago" for i in sh["items"]]
    assert any("Bandsintown marks this sold out, but the show record doesn't" in t for t in texts)


def test_a_csv_export_with_a_12_hour_time_is_read(act, run):
    d = tour.folder(act) / "bandsintown"
    d.mkdir(parents=True)
    (d / "export-2027-03-03.csv").write_text(
        "Event ID,Date,Time,Venue Name,City,Capacity,Ticket Link,Sold Out,RSVPs\n"
        "1001,2027-03-20,8:00 PM,The Lantern Room,London,150,https://linktr.ee/harborlights,no,721\n")
    res = tour.check(act, TODAY)
    london = [i["text"] for sh in res["shows"] if sh["city"] == "London" for i in sh["items"]]
    assert any("Bandsintown lists 20:00 (8:00 PM)" in t for t in london)
    assert any("a link page (linktr.ee)" in t for t in london)
    assert tour.demand_map(act, TODAY)["shows"][1]["rsvps"]["value"] == 721


@pytest.mark.parametrize("url,problem", [
    ("https://www.ticketmaster.com/harbor-lights-chicago-03-13-2027/event/0400ABC", ""),
    ("https://www.axs.com/events/1234/harbor-lights-tickets", ""),
    ("https://www.eventbrite.com/e/harbor-lights-tickets-1234", ""),
    ("https://www.livenation.com/event/vvG1abc/harbor-lights", ""),
    ("https://www.livenation.com/artist/K8vZ9171/harbor-lights-events", "Live Nation"),
    ("https://www.livenation.co.uk/venue/KovZ9177/the-lantern-room", "Live Nation"),
    ("https://www.ticketmaster.com/harbor-lights-tickets/artist/123456", "artist or venue page"),
    ("https://www.eventbrite.com/o/harbor-promotions-1234", "artist or venue page"),
    ("https://bit.ly/hl-tix", "short link"),
    ("https://harbor.lnk.to/tickets", "link page"),
    ("https://www.bandsintown.com/a/1234", "link page"),
    ("https://harborlights.example/tour", "home or tour page"),
    ("https://harborlights.example/", "home or tour page"),
    ("https://www.ticketmaster.com/search?q=harbor+lights", "search page"),
    ("http://tickets.example/event/1", "not https"),
    ("tickets at the door", "not a link"),
])
def test_ticket_link_patterns(url, problem):
    got = tour.link_problem(url)
    assert (problem in got and got) if problem else got == ""


def test_tour_set_validates_and_keeps_the_show_record(act, run):
    sid = run["portland"]
    with pytest.raises(ValueError, match="not an abbreviation like BST"):
        tour.set_details(act, [sid], tz="BST")
    with pytest.raises(ValueError, match="after the show"):
        tour.set_details(act, [sid], presale="2027-05-01 10:00")
    with pytest.raises(ValueError, match="where it says sold out"):
        tour.set_details(act, [sid], sold_out="yes")
    with pytest.raises(ValueError, match="one event ID to one show"):
        tour.set_details(act, [sid, run["london"]], bandsintown_id="123")
    with pytest.raises(KeyError):
        tour.set_details(act, ["nope"], start="20:00")
    tour.set_details(act, [sid, run["chicago"]], start="8 PM", tz="America/Los_Angeles")
    row = next(s for s in shows(act) if s["id"] == sid)
    assert row["start"] == "20:00" and row["counts"][0]["sold"] == 300 and row["cap"] == 300
    tour.set_details(act, [sid], start="")
    assert "start" not in next(s for s in shows(act) if s["id"] == sid)


def test_fetch_reads_the_api_without_keeping_the_app_id(act, run, monkeypatch, capsys):
    data = json.loads((act.root / "act.json").read_text())
    data["sources"]["bandsintown"] = {"artist": "Harbor Lights / Live"}
    (act.root / "act.json").write_text(json.dumps(data))
    act = Act.load(act.slug, act.root.parent)
    monkeypatch.delenv("BANDSINTOWN_APP_ID", raising=False)
    with pytest.raises(ValueError, match="BANDSINTOWN_APP_ID"):
        tour.fetch(act, TODAY, get=lambda url: [])
    monkeypatch.setenv("BANDSINTOWN_APP_ID", "fixture-app-id-not-real")
    asked = []

    def fake(url):
        asked.append(url)
        return [_event("1001", "London", "2027-03-20", link="https://bit.ly/x", rsvps=5)]

    path = tour.fetch(act, TODAY, get=fake)
    assert asked[0].startswith("https://rest.bandsintown.com/artists/Harbor%20Lights%20%252F%20Live/events?")
    assert "app_id=fixture-app-id-not-real" in asked[0] and "date=upcoming" in asked[0]
    assert path.name == "api-2027-03-03.json" and "fixture-app-id" not in path.read_text()
    res = tour.check(act, TODAY)
    assert res["listings"]["source"] == "Bandsintown API"
    with pytest.raises(ValueError, match="didn't return events: Unknown artist"):
        tour.fetch(act, TODAY, get=lambda url: {"errorMessage": "Unknown artist"})

    def refuse(req, timeout):
        raise HTTPError(req.full_url, 403, "Forbidden", {}, None)
    monkeypatch.setattr("mimh.net.urlopen", refuse)
    with pytest.raises(ValueError) as err:
        tour.fetch(act, TODAY)
    assert "403" in str(err.value) and "fixture-app-id" not in str(err.value)
    data["sources"]["bandsintown"]["app_id"] = "x"
    (act.root / "act.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="out of act.json"):
        tour.fetch(Act.load(act.slug, act.root.parent), TODAY, get=fake)


def test_fetch_takes_the_app_id_off_bandsintown_links(act, run, monkeypatch, capsys):
    """Bandsintown's answer puts the caller's app_id on each event and ticket link. It comes off before the
    links are checked or saved, and it is never printed."""
    data = json.loads((act.root / "act.json").read_text())
    data["sources"]["bandsintown"] = {"artist": "Harbor Lights"}
    (act.root / "act.json").write_text(json.dumps(data))
    act = Act.load(act.slug, act.root.parent)
    monkeypatch.setenv("BANDSINTOWN_APP_ID", "fixture-app-id-not-real")

    def fake(url):
        ev = _event("1001", "London", "2027-03-20", rsvps=5, venue="The Lantern Room",
                    link="https://www.bandsintown.com/t/1001?app_id=fixture-app-id-not-real&came_from=267"
                         "&utm_medium=api")
        ev["url"] = "https://www.bandsintown.com/e/1001?App_Id=fixture-app-id-not-real&came_from=267"
        return [ev]
    monkeypatch.setattr(tour, "_get", fake)
    assert main(["-a", "harbor-lights", "tour", "fetch"]) == 0
    printed = capsys.readouterr()
    path = next((tour.folder(act) / "bandsintown").glob("api-*.json"))
    text = path.read_text()
    assert "fixture-app-id" not in text and "app_id" not in text.lower()
    assert "fixture-app-id" not in printed.out + printed.err
    saved = json.loads(text)["events"][0]
    assert saved["url"] == "https://www.bandsintown.com/e/1001?came_from=267"
    assert saved["offers"][0]["url"] == "https://www.bandsintown.com/t/1001?came_from=267&utm_medium=api"
    assert tour.check(act, TODAY)["listings"]["source"] == "Bandsintown API"


def test_brief_and_dashboard_show_the_tour_desk_with_ticket_sales_last(act, run):
    _listings(act, [_event("1001", "London", "2027-03-20", rsvps=721, venue="The Lantern Room",
                           link="https://www.livenation.co.uk/artist/harbor-lights-tickets")])
    _signups(act, "capture-2027-03-01.csv", "City\n" + "Austin\n" * 30)
    _signups(act, "texting-2027-03-02.csv", "City,Count\nPortland,450\n")
    s = snapshot(act, stamp=STAMP, journal=False)
    rows = {r["title"]: r for r in s["queue"]}
    assert rows["Consider a second date · Portland"]["detail"].startswith("Already sold out, with 450 sign-ups")
    assert rows["Could sell out · London"]["due"] == "2027-03-04"          # the presale, tomorrow
    assert rows["Fix Bandsintown · London"]["detail"].endswith(f"1 more: mimh -a {act.slug} tour check.")
    assert "Austin: 30 sign-ups" in rows["Demand with no show"]["detail"]
    page = build(act, now=STAMP)
    panel = page[page.index('id="panel-tour"'):page.index('id="panel-music"')]
    heads = [panel.index(h) for h in ("Demand by show", "Bandsintown fixes", "Demand with no show", "Ticket sales")]
    assert heads == sorted(heads)

    (tour.folder(act) / tour.SEEN).write_text("{not json")
    s = snapshot(act, stamp=STAMP, journal=False)
    assert any(r["title"] == "Check tour files" and r["area"] == "Data" for r in s["queue"])


def test_cli_tour_map_set_and_check(act, run, capsys, monkeypatch):
    monkeypatch.setattr("mimh.records.local_day", lambda act, stamp=None: TODAY)
    _listings(act, [_event("1001", "London", "2027-03-20", rsvps=721)], day="2027-03-02")
    assert main(["-a", act.slug, "tour", "set", run["chicago"], "--start", "19:30", "--tz", "America/Chicago"]) == 0
    assert "start time 19:30, time zone America/Chicago" in capsys.readouterr().out
    assert main(["-a", act.slug, "tour", "map"]) == 0
    out = capsys.readouterr().out
    assert "Signals to check, not predictions" in out and out.index("RSVPs") < out.index("Tickets")
    assert main(["-a", act.slug, "tour", "check"]) == 0
    out = capsys.readouterr().out
    assert "Nothing was changed there" in out and (tour.folder(act) / tour.SEEN).exists()
    assert main(["-a", act.slug, "tour", "set", run["chicago"], "--tz", "CST"]) == 2
