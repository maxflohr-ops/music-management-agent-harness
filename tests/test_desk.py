"""End-to-end checks of the files we give managers. Chromium is offline in every test."""
import json
import os
from decimal import Decimal

import pytest
from playwright.sync_api import sync_playwright, expect

from examples.demo import build_demo
from mimh import dashboard
from mimh.boards import deal_board, receivables
from mimh.briefing import snapshot
from mimh.calls import index, scan
from mimh.desk import build, open_editor, write
from mimh.operations import complete
from mimh.records import change_file, local_day, read
from mimh.store import LocalStore
from mimh.threads import items
from test_management import TODAY, change, deal, save


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(chromium):
    context = chromium.new_context(offline=True, service_workers="block", viewport={"width": 1440, "height": 960})
    issues = []
    context.on("request", lambda r: issues.append(r.url) if r.url.startswith(("http:", "https:")) else None)
    p = context.new_page()
    p.set_default_timeout(3500)
    p.on("pageerror", lambda err: issues.append(str(err)))
    p.on("console", lambda msg: issues.append(msg.text[:200]) if msg.type == "error" else None)
    yield p
    context.close()
    assert issues == []


def click(p, text, scope="body"):
    p.locator(scope).get_by_role("button", name=text, exact=True).click()


def field(p, key, text):
    p.locator("#f-" + key).fill(text)


def submit(p):
    click(p, "Review change")
    click(p, "Save locally")
    expect(p.locator("dialog")).not_to_be_visible()


@pytest.fixture
def demo(tmp_path):
    base = tmp_path / "demo workspace"
    acts = build_demo(base)
    return acts, base / "roster.html"


def test_snapshot_files_work_without_network_at_phone_and_desktop_widths(page, demo):
    acts, out = demo
    page.goto(out.as_uri())
    assert "Demo data" in page.locator("body").inner_text()
    click(page, "Compare deals")
    assert "Strideworks hold" in page.get_by_role("dialog").inner_text()
    page.keyboard.press("Escape")
    page.locator("aside .person").filter(has_text="Harbor Lights").click()
    assert "June Park" not in page.locator("main").inner_text()
    assert page.locator("a", has_text="Artist file").first.get_attribute("href") == "harbor-lights/work/dashboard.html"
    click(page, "Filter")
    page.get_by_role("searchbox").fill("stems")
    assert "Nothing in this view" in page.locator("#work-list").inner_text()  # proposed date is not confirmed
    page.locator(".filter", has_text="All").click()
    expect(page.locator("#work-list .queue-row")).to_have_count(1)
    expect(page.locator("#work-list")).to_contain_text("mix engineer")
    click(page, "Clear filters")
    click(page, "Live shows", "nav")
    page.get_by_text("Chicago", exact=True).first.click()
    page.locator("#scenario").press("End")
    assert page.locator("#result").inner_text() == "$650 net"
    page.keyboard.press("Escape")
    assert read(acts[0]).get("plan", "chi")["ticket"]=="19.00"
    assert next(x for x in snapshot(acts[0])["tour"] if x["city"]=="Chicago")["sold"]==104
    for width in (390, 1440):
        page.set_viewport_size({"width":width, "height":844})
        for section in ("brief","deals","money","tour","goals","rights","tasks","vault","activity"):
            page.goto(out.as_uri()+"#"+section)
            expect(page.locator("h1")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if width == 390:
            click(page, "Open navigation")
            click(page, "Money", "dialog nav")
            assert page.locator("h1").inner_text() == "Money"
            assert not page.locator("dialog").is_visible()


def test_keyboard_tabs_deep_links_and_calendar_agenda(page, demo):
    acts, _ = demo
    page.set_viewport_size({"width":390, "height":844})
    page.goto((acts[0].work / "dashboard.html").as_uri()+"#schedule")
    expect(page.get_by_role("tab", name="Schedule")).to_have_attribute("aria-selected","true")
    assert page.evaluate("window.scrollY") == 0
    assert "Private" in page.locator("header").inner_text()
    page.locator("#cal button").first.click()
    expect(page.locator("#day-detail p").first).to_be_visible()
    first = page.locator("#cal-title").inner_text()
    page.locator("#cal-next").click()
    assert first != page.locator("#cal-title").inner_text()
    page.locator("#cal-today").click()
    assert first == page.locator("#cal-title").inner_text()
    page.get_by_role("tab", name="Schedule").press("ArrowRight")
    expect(page.get_by_role("tabpanel")).to_have_attribute("id", "panel-tour")
    page.keyboard.press("End")
    expect(page.get_by_role("tabpanel")).to_have_attribute("id", "panel-packet")
    page.keyboard.press("Home")
    expect(page.get_by_role("tabpanel")).to_have_attribute("id", "panel-overview")
    for tab in page.get_by_role("tab").all():
        tab.click()
        expect(page.get_by_role("tabpanel")).to_have_count(1)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_static_change_is_download_only_and_applied_once(page, act, tmp_path):
    output = write([act], tmp_path / "private.html")
    page.goto(output.as_uri())
    click(page, "Tasks", "nav")
    click(page, "Add task")
    field(page, "name", "Review A&R riders")
    field(page, "evidence", "Meeting minutes 187")
    click(page, "Review change")
    click(page, "Back")
    assert page.locator("#f-name").input_value() == "Review A&R riders"
    field(page, "owner", "Kim")
    click(page, "Review change")
    with page.expect_download() as downloaded:
        click(page, "Download change")
    data = json.loads(downloaded.value.path().read_text())
    assert downloaded.value.suggested_filename == act.slug+".changes.json"
    assert data["changes"][0]["set"]["owner"] == "Kim"
    assert change_file(act, data)["saved"] is False and read(act).revision == 0
    change_file(act, data, commit=True)
    assert read(act).all("task")[0]["name"] == "Review A&R riders"
    with pytest.raises(ValueError, match="journal has changed"):
        change_file(act, data, commit=True)


def test_editor_saves_receipt_clears_conflict_and_reopens(page, demo):
    acts, out = demo
    open_editor(page, acts, out, by="Test operator", demo=True)
    click(page, "Money", "nav")
    page.get_by_text("Portland settlement", exact=True).click()
    click(page, "Log receipt")
    expect(page.locator("#f-amount")).to_have_value("2200.00")
    field(page, "reference", "Wire 458")
    field(page, "evidence", "Demo payment 458")
    submit(page)
    r = next(x for x in receivables(read(acts[0]),local_day(acts[0])) if x["id"]=="hall-42")
    assert r["remaining"] == Decimal("0") and not r["late"]
    page.set_viewport_size({"width":390, "height":844})
    click(page, "Open navigation")
    click(page, "Deals", "dialog nav")
    page.get_by_text("Eastside run club", exact=True).first.click()
    click(page, "Edit deal")
    page.locator("#f-stage").select_option("passed")
    field(page, "evidence", "Demo meeting dated decision 223")
    submit(page)
    person = next(a for a in acts if a.slug == "june-park")
    assert all(not d["conflicts"] for d in snapshot(person)["deals"])
    page.goto(out.as_uri())
    assert "Compare deals" not in page.locator("main").inner_text()
    assert "Follow up · Demo Hall" not in page.locator("main").inner_text()


def test_editor_requires_confirmation_for_legacy_actions(page, demo):
    acts, out = demo
    open_editor(page, acts, out, by="Manager")
    click(page, "Tasks", "nav")
    page.get_by_text("Send stems to the mix engineer",exact=True).click()
    click(page,"Set date or owner")
    field(page,"due",local_day(acts[0]).isoformat())
    field(page,"owner","Mara")
    field(page,"evidence","Confirm at meeting 432")
    submit(page)
    row = next(x for x in items(acts[0]) if x["kind"] == "action")
    assert row["owner"] == "Mara" and row["due_basis"] == "confirmed"
    page.get_by_text("Send stems to the mix engineer",exact=True).click()
    click(page,"Close item")
    field(page,"evidence","Delivery notes 412")
    submit(page)
    expect(page.get_by_text("Send stems to the mix engineer",exact=True)).to_have_count(0)
    store = LocalStore(acts[0].home,acts[0])
    page.get_by_text("Drop-day hook",exact=True).click()
    click(page,"Record answer")
    field(page,"answer","yes")
    click(page,"Review change")
    assert any(x.get("title")=="Drop-day hook" for x in store.approvals())
    click(page,"Save locally")
    expect(page.locator("dialog")).not_to_be_visible()
    assert any(x.get("title")=="Drop-day hook" for x in store.approvals("approved"))
    assert not store._read("ledger.jsonl")


def test_stale_editor_refuses_to_overwrite_a_newer_version(page,act,tmp_path):
    open_editor(page,[act],tmp_path/"output.html")
    click(page,"Tasks","nav")
    click(page,"Add task")
    field(page,"name","Edit from an old desk")
    field(page,"evidence","Operator note 312")
    click(page,"Review change")
    save(act,change("task","first",name="Already saved",owner="Kim"))
    click(page,"Save locally")
    expect(page.get_by_role("alert")).to_contain_text("journal has changed")
    assert [x["name"] for x in read(act).all("task")]==["Already saved"]


def test_markup_in_user_fields_remains_text(page,act,tmp_path):
    sample = """A & B</script><script>document.title = 'Bad title'</script>"""
    act.act = sample
    act.links = [{"label":"Bad link","url":"javascript:void(0)"}]
    save(act,change("task","hello",name=sample,owner="Operator"))
    assert sample not in build([act])
    for path in (write([act],tmp_path/"roster.html"),dashboard.write(act)):
        page.goto(path.as_uri())
        assert page.title() != "Bad title"
        assert sample in page.locator("body").inner_text()
        assert page.locator("a[href^='javascript:']").count()==0


def test_wrong_or_stale_human_action_is_rejected(act):
    store=LocalStore(act.home,act)
    store.queue_content(run_id="example",persona="marketing",title="Clip",channel="TikTok",body="Clip")
    current=snapshot(act)
    approval=next(x for x in current["queue"] if "approval" in x)
    doc={"format":"mimh-operation-1","action":"call","act":act.slug,"revision":current["revision"],
         "fingerprint":approval["fingerprint"],"fields":{"answer":"yes"}}
    with pytest.raises(ValueError, match="specific answer"):
        complete(act,doc,by="Manager")
    doc["action"]="answer"
    complete(act,doc,by="Manager")
    with pytest.raises(ValueError, match="already closed"):
        complete(act,doc,by="Manager")


def test_intersection_uses_the_restriction_not_only_performance_dates(act):
    save(act,deal("one",partner="First",stage="contracted",exclusive_end="2027-01-20"),
         deal("two",partner="Other",exclusive="no",territory="MX,US",start="2027-01-20",end="2027-01-21"))
    risk = deal_board(read(act),TODAY)[0]["conflicts"][0]
    assert risk["windows"]==[{"restricted_by":"First","start":"2027-01-20","end":"2027-01-20"}]
    assert risk["territory"]=="US"


def test_upgrade_skips_previously_imported_meetings_only_when_text_agrees(act):
    d=act.work / "imports/calls"
    d.mkdir(parents=True)
    p=d / "meeting.txt"
    p.write_text("Mara: I will send the stage plot and revised schedule on Friday.")
    scan([act])
    registry=act.home / "store/calls_seen.json"
    t=p.stat().st_mtime
    legacy=f"{p.resolve()}|{int(t)}"
    registry.write_text(json.dumps([legacy]))
    assert not scan([act])["imported"][act.slug]
    assert legacy not in registry.read_text()
    registry.write_text(json.dumps([legacy]))
    p.write_text("Mara: I will send the stage plot and revised schedule on Monday.")
    os.utime(p,(t,t))
    assert len(scan([act])["imported"][act.slug])==1 and len(index(act))==2

def test_statement_preview_save_and_assignment_offline(page,act,tmp_path):
    from pathlib import Path
    from mimh.royalties import recent

    base=Path(__file__).resolve().parents[1]/"examples"
    out=tmp_path/"report.html"
    open_editor(page,[act],out)
    click(page,"Rights","nav")
    click(page,"Check file")
    page.locator("#statement").set_input_files(base/"royalties.csv")
    page.locator("#reference").set_input_files(base/"catalog.csv")
    page.locator("#controls").fill("USD=244.21 EUR=25")
    click(page,"Preview statement")
    expect(page.get_by_role("dialog")).to_contain_text("3 of 8 rows")
    expect(page.get_by_role("dialog")).to_contain_text("USD 74.39")
    assert recent(act)==[] and not out.exists()
    click(page,"Save summary")
    expect(page.locator("dialog")).not_to_be_visible()
    page.locator(".list-btn",has_text="USD 74.39").click()
    click(page,"Assign follow-up")
    field(page,"owner","Pat")
    submit(page)
    book=read(act)
    assert book.revision==1 and not book.all("invoice")
    assert book.all("task")[0]["owner"]=="Pat"
    assert recent(act)[0]["source"] in book.all("task")[0]["evidence"]
    page.goto(out.as_uri()+"#rights")
    expect(page.locator("main")).to_contain_text("USD 74.39")


def test_capture_privacy_links_back_navigation_and_duplicate_on_phone(page,demo):
    acts,out=demo
    open_editor(page,acts,out,demo=True)
    click(page,"Vault","nav")
    click(page,"Open review")
    page.locator("dialog .wiki-link").filter(has_text="Harbor Lights").first.click()
    expect(page.locator("dialog")).to_contain_text("References/Harbor Lights.md")
    expect(page.locator("dialog")).to_contain_text("Linked from")
    click(page,"Back","dialog")
    expect(page.locator("dialog")).to_contain_text("Notes/Manager review.md")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width":390,"height":844})
    click(page,"Vault guide","main")
    expect(page.locator("dialog")).to_contain_text("Open folder as vault")
    page.keyboard.press("Escape")
    for i in range(2):
        click(page,"New note","main")
        click(page,"Harbor Lights","dialog")
        page.locator("#note-title").fill("Quiet plan")
        page.locator("#note-day").fill("2026-12-14")
        page.locator("#note-kind").select_option("meeting")
        click(page,"Review note")
        expect(page.locator("#note-body")).to_be_visible()
        page.locator("#note-body").fill("Deep violet private intention" if i==0 else "Overwrite note")
        click(page,"Review note")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        click(page,"Save note")
        if not i:
            expect(page.locator("dialog")).not_to_be_visible()
        else:
            expect(page.locator("dialog")).to_contain_text("already exists")
            page.keyboard.press("Escape")
    page.locator("#vault-query").fill("Quiet plan")
    page.locator("#vault-category").select_option("Meetings")
    expect(page.locator("#vault-list .tally")).to_have_text("1 note")
    page.locator("#vault-list").get_by_text("Quiet plan",exact=False).first.click()
    expect(page.locator("dialog")).to_contain_text("Private writing")
    assert "Deep violet" not in page.content() and "Deep violet" not in out.read_text()
    path=out.parent/"Vault/Notes/2026-12-14 · Harbor Lights · Quiet plan.md"
    assert "Deep violet" in path.read_text() and "Overwrite note" not in path.read_text()
    assert not list(path.parent.glob("*Quiet plan · *"))


def test_mobile_ticket_decision_and_final_draft_review_require_separate_answers(page,demo):
    acts,out=demo
    store=LocalStore(acts[0].home,acts[0])
    open_editor(page,acts,out,demo=True,by="Manager")
    click(page,"Live shows","nav")
    click(page,"Review pace")
    expect(page.locator("dialog")).to_contain_text("95 reported sold")
    expect(page.locator("dialog")).to_contain_text("104 reported sold")
    expect(page.locator("dialog")).to_contain_text("Straight-line estimate")
    page.set_viewport_size({"width":390,"height":844})
    click(page,"Queue decision")
    assert not store.approvals("decided")
    click(page,"Save locally")
    expect(page.locator("dialog")).not_to_be_visible()
    click(page,"Review decision")
    click(page,"Record answer")
    expect(page.locator("input[type=radio]:checked")).to_have_count(0)
    click(page,"Review change")
    expect(page.locator("dialog")).to_contain_text("Choose one option")
    page.get_by_role("radio").first.check()
    click(page,"Review change")
    expect(page.locator("dialog")).to_contain_text("Prepare an unpaid TikTok reminder")
    click(page,"Back")
    expect(page.get_by_role("radio").first).to_be_checked()
    click(page,"Review change")
    click(page,"Save locally")
    expect(page.locator("dialog")).not_to_be_visible()
    assert store.approvals("decided")[0]["original_answer"]=="a"
    draft=next(r for r in store.approvals() if r.get("review_key"))
    with pytest.raises(ValueError,match="approval"):
        store.handoff(draft["id"])
    click(page,"See decision")
    click(page,"Review draft")
    click(page,"Record answer")
    field(page,"answer","yes")
    click(page,"Review change")
    expect(page.locator("dialog")).to_contain_text(draft["body"])
    expect(page.locator("dialog")).to_contain_text("TikTok")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    click(page,"Save locally")
    expect(page.locator("dialog")).not_to_be_visible()
    click(page,"See decision")
    expect(page.locator("dialog")).to_contain_text("Approved")
    assert store.approvals("approved")[0]["id"]==draft["id"]
    assert not (acts[0].root/"handoffs").exists()
    assert len(store.approvals(None))==4
    assert "review_key" not in (acts[0].root/"artist-update.html").read_text()


def test_editor_tells_manager_when_another_report_arrives(page,demo):
    from mimh.desks import show_count
    acts,out=demo
    open_editor(page,acts,out,demo=True)
    click(page,"Live shows","nav")
    click(page,"Review pace")
    click(page,"Queue decision")
    show=snapshot(acts[0])["ticket_review"]["show"]
    show_count(acts[0],show,200,day=local_day(acts[0]).isoformat(),source="New count")
    click(page,"Save locally")
    expect(page.get_by_role("alert")).to_contain_text("evidence changed")
    assert not [r for r in LocalStore(acts[0].home,acts[0]).approvals() if r.get("workflow")]


def test_private_empty_roster_to_first_week_and_duplicate_profile(page,tmp_path,monkeypatch):
    from mimh.act import Act
    from mimh.vault_files import check
    path=tmp_path/"roster"
    monkeypatch.setenv("MIMH_ACTS",str(path))
    page.set_viewport_size({"width":390,"height":844})
    actors=[]
    open_editor(page,actors,path/"roster.html")
    click(page,"Add profile")
    click(page,"Review profile")
    expect(page.locator("#new-name")).to_be_visible()
    assert not path.exists()
    page.locator("#new-name").fill("Soleil Étude")
    expect(page.locator("#new-slug")).to_have_value("soleil-etude")
    page.locator("#new-type").select_option("creator")
    page.locator("#new-owner").fill("Kim")
    page.locator("#new-zone").fill("Mars/Invalid")
    page.locator("#new-focus").fill("Pilot the newsletter")
    click(page,"Review profile")
    click(page,"Create profile")
    expect(page.get_by_role("alert")).to_contain_text("timezone")
    assert not (path/"soleil-etude").exists()
    click(page,"Back")
    page.locator("#new-zone").fill("Europe/Paris")
    click(page,"Review profile")
    expect(page.locator("dialog")).to_contain_text("Pilot the newsletter")
    assert not (path/"soleil-etude").exists()
    click(page,"Create profile")
    expect(page.locator("dialog")).not_to_be_visible()
    assert "Soleil Étude" in page.locator("main").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    created=Act.load("soleil-etude",path)
    assert created.timezone=="Europe/Paris" and created.talent=="creator" and not created.daily
    assert set(created.sources)=={"apple_music_for_artists","spotify_for_artists"}
    assert (created.work/"dashboard.html").exists()
    assert "Pilot the newsletter" in (path/"Vault/References/Soleil Étude.md").read_text()
    assert not check(path/"Vault")["issues"]
    click(page,"Open navigation")
    click(page,"Vault","dialog nav")
    click(page,"Open profile")
    expect(page.locator("dialog")).to_contain_text("Pilot the newsletter")
    page.locator("dialog .wiki-link").filter(has_text="Weekly review").click()
    expect(page.locator("dialog")).to_contain_text("Weekly review")
    page.keyboard.press("Escape")
    click(page,"Open navigation")
    click(page,"Add profile","dialog")
    page.locator("#new-name").fill("Soleil Étude")
    page.locator("#new-owner").fill("Another manager")
    click(page,"Review profile")
    expect(page.get_by_role("alert")).to_contain_text("taken")
    page.locator("#new-slug").fill("artist-two")
    page.locator("#new-name").fill("Second Profile")
    click(page,"Review profile")
    click(page,"Create profile")
    expect(page.locator("dialog")).not_to_be_visible()
    assert Act.load("soleil-etude",path).decider=="Kim"
    assert len(Act.all(path))==2 and len(actors)==2
    assert "Second Profile" in (path/"roster.html").read_text()


def test_no_intake_binding_in_demo_and_scoped_editor(page,demo):
    acts,out=demo
    open_editor(page,acts,out,demo=True)
    assert page.evaluate("typeof window.createPrivateProfile")=="undefined"
    assert "Add profile" not in page.locator("body").inner_text()


@pytest.mark.parametrize("late_report", [False, True])
def test_mobile_count_resolution_rechecks_underlying_reports(page, demo, late_report):
    from mimh.desks import show_count, shows
    acts, out = demo
    a = acts[0]
    chicago = next(s for s in shows(a) if s["city"] == "Chicago")
    date = chicago["counts"][-1]["date"]
    show_count(a, chicago["id"], 121, day=date, source="Other report 11")
    page.set_viewport_size({"width": 390, "height": 844})
    open_editor(page, acts, out, demo=True, by="Test manager")
    click(page, "Open navigation")
    click(page, "Live shows", "dialog nav")
    click(page, "Review pace")
    expect(page.locator("dialog")).to_contain_text("Reports disagree")
    expect(page.locator("dialog")).to_contain_text("Withheld")
    click(page, "Compare reports")
    page.locator("dialog").get_by_role("button", name="Resolve", exact=False).click()
    assert page.locator("input[type=radio]:checked").count() == 0
    click(page, "Review change")
    expect(page.get_by_role("alert")).to_contain_text("Choose a count")
    page.get_by_role("radio", name="104 sold", exact=False).check()
    click(page, "Review change")
    expect(page.get_by_role("alert")).to_contain_text("specific confirmation")
    page.locator("#count-proof").fill("Rechecked report 12")
    click(page, "Review change")
    click(page, "Back")
    expect(page.get_by_role("radio", name="104 sold", exact=False)).to_be_checked()
    click(page, "Review change")
    expect(page.locator("dialog")).to_contain_text("104 / 121")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if late_report:
        show_count(a, chicago["id"], 108, day=date, source="New report 14")
        click(page, "Save locally")
        expect(page.get_by_role("alert")).to_contain_text("reports changed")
        assert not read(a).all("confirmation")
        assert snapshot(a)["ticket_review"]["estimate"] is None
    else:
        click(page, "Save locally")
        expect(page.locator("dialog")).not_to_be_visible()
        click(page, "Review pace")
        expect(page.locator("dialog")).to_contain_text("about 140")
        assert "Rechecked report 12" not in page.locator("dialog").inner_text()
        assert len(read(a).all("confirmation")) == 1
        page.keyboard.press("Escape")
        page.get_by_text("Chicago", exact=True).first.click()
        expect(page.locator("dialog")).to_contain_text("121 sold")
        expect(page.locator("dialog")).to_contain_text("104 confirmed")
        assert not page.locator("dialog").get_by_role("button", name="Resolve", exact=False).count()
    assert not (a.root / "handoffs").exists()
