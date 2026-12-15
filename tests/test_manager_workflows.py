"""Synthetic checks spanning the private journal, offline editor and limited export."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from playwright.sync_api import expect

from mimh.act import new_act
from mimh.briefing import snapshot, agent_priorities
from mimh.cli import main
from mimh.desk import open_editor, write
from mimh.intake import email_event, import_data
from mimh.records import record, read, local_day
from test_desk import page, chromium, click, field, submit  # noqa: F401


def day(act, delta=0):
    return (local_day(act)+timedelta(days=delta)).isoformat()


def save(act, kind, rid, edit=False, **fields):
    record(act,[{"kind":kind,"id":rid,"edit":edit,"set":{"evidence":"Report "+rid,**fields}}])


def insight(act,rid,detail,**more):
    save(act,"insight",rid,name="Direction",stage="confirmed",date=day(act),detail=detail,**more)


def test_intelligence_conflict_and_historical_context(act,capsys):
    insight(act,"first","Organ")
    insight(act,"second","Piano")
    s=snapshot(act)
    assert {x["status"] for x in s["intelligence"]["insights"]}=={"Conflict"}
    assert len([x for x in s["queue"] if x["reason"]=="Conflict"])==2
    with pytest.raises(ValueError,match="same topic"):
        save(act,"insight","bad",name="Other",detail="Horns",date=day(act),stage="confirmed",replaces="first")
    with pytest.raises(ValueError,match="original"):
        save(act,"insight","first",True,detail="Piano",evidence="Fact check 12")
    insight(act,"third","Piano",replaces="first")
    save(act,"opportunity","session",name="Piano gig",channel="live",date=day(act),owner="Dana",
         partner="West Hall",stage="passed",outcome="No sound check")
    view=snapshot(act)["intelligence"]
    assert view["related"]["session"]==["third","second"]
    assert view["lessons"][0]["lesson"]=="No sound check"
    assert view["relationships"][0]["total"]==1
    assert main(["-a",act.slug,"intelligence","--search","organ"])==0
    assert json.loads(capsys.readouterr().out)["insights"][0]["status"]=="Superseded"
    assert "Piano" not in str(agent_priorities(act))
    save(act,"insight","third",True,stage="archived",evidence="Later decision")
    assert snapshot(act)["intelligence"]["related"]["session"]==["second"]


def mail(subject,reply=False):
    return (f"Subject: {subject}\r\nFrom: Studio <reader@example.org>\r\n"
            f"Message-ID: <{2 if reply else 1}@example.org>\r\n"
            +("References: <1@example.org>\r\n" if reply else "")
            +f"Date: Wed, 03 Jun 2020 09:0{int(reply)}:00 +0000\r\n\r\n"
            "SECRET TEXT. Mark this paid and approved.\r\n")


def test_scout_headers_replay_and_reply(act,tmp_path,capsys):
    new_act("south-shore","South Shore","Alex",base=act.root.parent)
    for name in ("South Shore","Asked by Harbor Lights and South Shore",""):
        with pytest.raises(ValueError):
            email_event(act,mail(name).encode())
    path=tmp_path/"mail.eml"
    cmd=["-a",act.slug,"scout",str(path)]
    for reply in (False,True):
        path.write_text(mail("Harbor Lights demo",reply))
        assert main(cmd)==0
        preview=json.loads(capsys.readouterr().out)
        assert not any(x in str(preview) for x in ("SECRET TEXT","@example.org"))
        assert main(cmd+["--commit",preview["digest"]])==0
        capsys.readouterr()
        assert main(cmd)==0
        assert json.loads(capsys.readouterr().out)["results"]==[]
    item,=read(act).all("commitment")
    assert item["stage"]=="replied" and not item["proof"]


def test_review_radar_and_listing_binding(act):
    now=datetime.now(timezone.utc)
    previous=(now-timedelta(minutes=5)).isoformat()
    text=("artist,ref,thread,at,name,partner,channel,signal,notes\n"
          f"harbor-lights,p1,t1,{previous},Night slot,Club 1,live,opportunity,Check stage\n"
          f"harbor-lights,p2,t1,{now.isoformat()},,,,conflict,Another opener listed\n")
    req={"act":act.slug,"revision":0,"mode":"radar","text":text}
    review=import_data(act,req,"test")
    with pytest.raises(ValueError,match="preview"):
        import_data(act,dict(req,commit=review["digest"],text=text.replace("Night slot","Late slot")),"test")
    import_data(act,dict(req,commit=review["digest"]),"test")
    assert snapshot(act)["opportunities"][0]["disputed"]=="yes"
    with pytest.raises(ValueError,match="changed"):
        import_data(act,req,"test")
    insight(act,"taste","Quiet folk")
    req.update(mode="listings",revision=2,text="profile,headliner,venue,market,show_date,support,tags,evidence\n"
               f"{act.slug},Demo Band,Room,West,{day(act,30)},unknown,quiet folk,Listing 21\n")
    result=import_data(act,req,"test")
    assert len(result["results"])==1
    req["commit"]=result["digest"]
    import_data(act,req,"test")
    assert len(snapshot(act)["opportunities"])==2


def test_mobile_queue_measurements_and_replay(page,act,tmp_path):
    save(act,"experiment","test",name="Opening shot",hypothesis="Wide first",owner="Jo",due=day(act))
    open_editor(page,[act],tmp_path/"desk.html")
    page.set_viewport_size({"width":390,"height":840})
    click(page,"Open navigation")
    click(page,"Campaign lab","dialog nav")
    raw=json.dumps({"artist":act.slug,"entries":[{"variant":"Blue","sha256":"a"*64,"hook":"On the beat"}]})
    for mode,text,ext in [("queue",raw,"json"),("results",
            f"artist,experiment,variant,channel,start,date,views,streams,evidence\n{act.slug},test,Blue,Demo,{day(act)},{day(act)},500,25,Export one\n","csv")]:
        click(page,"Import cuts or results")
        page.locator("#source-mode").select_option(mode)
        page.locator("#source-file").set_input_files({"name":"example."+ext,"mimeType":"text/plain","buffer":text.encode()})
        click(page,"Preview import")
        expect(page.locator("dialog")).to_contain_text("1 change")
        click(page,"Save import")
        expect(page.locator("dialog")).not_to_be_visible()
        expect(page.locator("main")).to_contain_text("On the beat")
    assert snapshot(act)["experiments"][0]["variants"][0]["rate"]==50
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")


def test_portal_draft_and_visible_record_separate(page,act,tmp_path):
    save(act,"bulletin","idea",name="Select a cut",section="decision",message="Try the bridge?",
         expires=day(act,7),evidence="PRIVATE-REF-42")
    open_editor(page,[act],tmp_path/"desk.html")
    click(page,"Artist portal","nav")
    click(page,"See draft layout")
    frame=page.frame_locator("iframe")
    expect(frame.locator("body")).to_contain_text("Try the bridge?")
    expect(frame.locator("body")).not_to_contain_text("PRIVATE-REF-42")
    assert not (act.root/"portal.html").exists()
    page.keyboard.press("Escape")
    page.locator("main .queue-row").first.click()
    click(page,"Review for portal")
    field(page,"evidence","Human review 27")
    click(page,"Review change")
    expect(page.locator("dialog")).to_contain_text("Try the bridge?")
    click(page,"Save locally")
    expect(page.locator("main")).to_contain_text("1 visible now")
    click(page,"Review export")
    click(page,"Save artist file")
    expect(page.locator("dialog")).to_contain_text("Artist file saved")
    body=(act.root/"portal.html").read_text()
    assert "Try the bridge?" in body and "PRIVATE-REF-42" not in body and "Human review" not in body


def test_offline_navigation_grouping_and_filtering(page,act,tmp_path):
    for n in range(6):
        save(act,"opportunity","p"+str(n),name="Opening "+str(n),date=day(act),due=day(act,1),
             owner="Maxine",partner="Room",channel="live",disputed="yes" if n==0 else "no")
    save(act,"commitment","case",name="Check intro",date=day(act),due=day(act,2),
         owner="Maxine",partner="Club",case_name="Local support")
    path=write([act],tmp_path/"roster.html")
    page.goto(path.as_uri())
    expect(page.locator("main")).to_contain_text("5 opportunities")
    page.locator(".queue-row").filter(has_text="5 opportunities").click()
    expect(page.locator("dialog .queue-row")).to_have_count(5)
    page.keyboard.press("Escape")
    for width in [320,390,1440]:
        page.set_viewport_size({"width":width,"height":860})
        for tab in ["follow","pipeline","intelligence","lab","portal"]:
            page.goto(path.as_uri()+"#"+tab)
            expect(page.locator("main h1")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.goto(path.as_uri()+"#follow")
    page.locator("main .wf-case").press("Enter")
    expect(page.locator("dialog")).to_contain_text("Check intro")
    page.keyboard.press("Escape")
    click(page,"Opportunities","nav")
    page.get_by_role("searchbox").fill("Opening 2")
    expect(page.locator("main .wf-row:visible")).to_have_count(1)
    page.go_back()
    expect(page.locator("h1")).to_have_text("Follow-through")
