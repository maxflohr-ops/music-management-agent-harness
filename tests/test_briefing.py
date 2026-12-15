import csv
import io
import json
from datetime import date, datetime, timezone

import pytest

from mimh.act import new_act
from mimh.briefing import agent_priorities, queue, snapshot
from mimh.cli import main
from mimh.desks import people_touch, show_add, show_count, travel_add
from mimh.exports import artist_update, calendar, ledger_csv
from mimh.sources.base import save as save_snap, snapshot as metric
from mimh.store import LocalStore
from mimh.threads import add_item, ingest_meeting
from test_management import NOW, bill, change, deal, payment, save

STAMP = datetime(2026,12,14,18,tzinfo=timezone.utc).timestamp()


def test_brief_is_ranked_joined_filterable_and_explicit(act, acts):
    other = new_act("river-act","River","Steve",base=acts)
    save(act,deal("offer",exclusive="no"),deal("signed",partner="Shoe Both",stage="contracted",notice=NOW),
         bill(),payment(),change("task","test",name="Call manager",owner="Chris",due="2026-12-17"))
    save(other,change("task","private",name="Private stage",owner="Fred",due="2026-12-17"))
    st = LocalStore(act.home,act)
    st.queue_content(run_id="test",persona="marketing",title="Draft caption",channel="TikTok",body="Clip")
    q = queue([other,act], stamp=STAMP)
    assert q[0]["reason"] == "Potential conflict" and sum(x["reason"] == "Potential conflict" for x in q) == 1
    assert any("300.20" in x["detail"] and x["days"] == -6 for x in q)
    assert any(x["area"] == "Approvals" for x in q)
    assert len(queue([other,act],owner="fred",days=4,stamp=STAMP)) == 1
    assert not queue([other,act],owner="Fred",days=2,stamp=STAMP)
    assert not queue([act],owner="Fred",stamp=STAMP)
    assert "Private stage" not in str(snapshot(act,stamp=STAMP))
    for view in (str(agent_priorities(act)),st.read_view("priorities")):
        assert "Money" in view and "300.20" not in view and "Shoe Both" not in view and "Studio clips" not in view


def test_cross_timezone_and_owner_cli(act, capsys):
    act.timezone = "Pacific/Auckland"
    assert snapshot(act,stamp=STAMP)["today"]=="2026-12-15"
    save(act,change("task","x",name="Brief artist",owner="Pat",due=NOW))
    assert main(["brief","--owner","pat","--json"]) == 0
    assert [r["title"] for r in json.loads(capsys.readouterr().out)] == ["Brief artist"]


def test_private_calendar_is_valid_and_repeats_safely(act):
    t = ingest_meeting(act,{"title":"Plan", "transcript":"Sam: I will send the private budget before Friday afternoon."})
    add_item(act,transcript=t,kind="action",what="sensitive words",owner="Sam",due="2026-12-18",
             quote="send the private budget before Friday",run_id="r")
    assert not any(r["kind"]=="action" for r in snapshot(act,stamp=STAMP)["schedule"])
    assert "Calls · follow up" not in calendar([act],stamp=STAMP)
    assert main(["-a",act.slug,"actions","--confirm",next(x["legacy"]["id"] for x in
                 snapshot(act,stamp=STAMP)["queue"] if x["area"]=="Calls"),
                 "--due","2026-12-18","--evidence","Sam confirmed Friday"]) == 0
    save(act,bill("a",due=NOW,counterparty="PRIVATEPARTNER"))
    show_add(act,"Café, Zürich;"+"雪"*60+"\nBEGIN:ALARM","2026-12-19")
    travel_add(act,"2026-12-15","SECRETLEG",detail="PRIVATE PNR")
    cal = calendar([act],stamp=STAMP)
    assert "Calls · follow up" in cal and "DTEND;VALUE=DATE:20261220" in cal
    assert not any(x in cal for x in ("sensitive words","private budget","PRIVATEPARTNER","SECRETLEG",
                                        "PRIVATE PNR","\nBEGIN:ALARM","ATTENDEE","METHOD:REQUEST"))
    assert all(len(line.encode())<=75 for line in cal.split("\r\n"))
    assert cal.endswith("END:VCALENDAR\r\n") and "雪"*60 in cal.replace("\r\n ","")
    assert cal == calendar([act],stamp=STAMP)
    ids = [x for x in cal.splitlines() if x.startswith("UID:")]
    assert len(ids)==len(set(ids))


def test_artist_update_allowlist_and_ledger_formula_safety(act):
    act.packet = [{"label":"Private","value":"PRIVATETERM"}]
    s = metric("chartex","Injected source")
    s["pulled_at"] = STAMP
    s["kpis"]["spotify-monthly-listeners"]={"label":"<script>alert(1)</script>","value":50200,"as_of":NOW}
    s["kpis"]["spotify-followers"]={"label":"xyz","value":"PRIVATE","as_of":NOW}
    s["alerts"]=[{"title":"PRIVATEALERT"}]
    save_snap(act.home,s)
    save(act,bill(entry="=1+1", counterparty="@partner",evidence="PRIVATEPROOF"),
         payment(reference="PRIVATEWIRE"))
    people_touch(act,"PRIVATEPERSON")
    page = artist_update(act,stamp=STAMP)
    assert "50,200" in page and "Chartex" in page
    assert not any(x in page for x in ("PRIVATE","Night Swim","@partner","Injected source",
                                       "Dana Reyes","<script","http","=1+1"))
    assert "Night Swim" in artist_update(act,releases=True,stamp=STAMP)
    assert "&lt;b&gt;" in artist_update(act,note="<b>reviewed",stamp=STAMP)
    assert "50,200" not in artist_update(act,stamp=STAMP+9*86400)
    row = list(csv.DictReader(io.StringIO(ledger_csv(act))))[0]
    assert row["entry"]=="'=1+1" and row["counterparty"]=="'@partner" and row["open"]=="300.20"
    assert "PRIVATEWIRE" in row["payment_references"]


def test_exports_are_separate_and_private(act, acts, capsys):
    assert main(["artist-update"]) == 2
    for cmd,filename in (("calendar","calendar.ics"),("ledger","ledger.csv"),("artist-update","artist-update.html")):
        assert main(["-a",act.slug,cmd])==0
        p = act.root / filename
        assert p.is_file() and not (p.stat().st_mode & 0o077)
        assert main(["-a",act.slug,cmd,"--out",str(act.root / "act.json")])==2
    assert main(["calendar"])==0 and (acts / "calendar.ics").exists()


def test_stale_alerts_are_kept_out_of_today(act):
    s = metric("chartex","Chartex")
    s.update(pulled_at=STAMP,alerts=[{"title":"Old alert","as_of":"2025-01-01"},
                                    {"title":"New alert","as_of":NOW}])
    save_snap(act.home,s)
    assert [a["title"] for a in snapshot(act,stamp=STAMP)["signals"]] == ["New alert"]
    assert not snapshot(act,stamp=STAMP+10*86400)["signals"]
    assert queue([act],area="Data",stamp=STAMP+10*86400)[0]["title"] == "Refresh Chartex"
