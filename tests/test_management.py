import json
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal as D

import pytest

from mimh.act import new_act
from mimh.boards import break_even, cashflow, deal_board, goal_board, receivables, show_payout, tour_plans
from mimh.desks import money, money_add, money_stage, show_add, show_count
from mimh.records import amount, change_file, history, read, record

TODAY = date(2026, 12, 14)
NOW = TODAY.isoformat()


def change(kind, rid, edit=False, **fields):
    return {"kind":kind, "id":rid, "edit":edit, "set":{"evidence":"demo memo 1", **fields}}


def save(act, *rows, **kw):
    return record(act, list(rows), today=TODAY, **kw)


def deal(rid="deal", **kw):
    return change("deal", rid, **{"name":"Studio clips","partner":"Example",
        "owner":"Dana","due":"2026-12-14","next":"Discuss offer","stage":"offered","category":"Footwear",
        "territory":"US,CA","start":"2026-12-10","end":"2026-12-21","fee":"10000","exclusive":"yes", **kw})


def bill(rid="bill", **kw):
    return change("invoice", rid, **{"entry":"First installment","counterparty":"Example","amount":"500.30",
        "owner":"Pat","rate":"20","excluded":"10","due":"2026-12-08", **kw})


def payment(rid="wire", **kw):
    return change("receipt", rid, **{"reference":"receipt 88201","amount":"200.10","date":NOW,"invoice":"bill", **kw})


def test_preview_all_or_nothing_and_history(act):
    preview = save(act, deal(), preview=True)
    assert not preview["saved"] and not (act.root / "manager.sqlite3").exists()
    with pytest.raises(ValueError, match="Change 2"):
        save(act, deal(), bill(deal="deal"))
    assert not read(act).all("deal") and not history(act)
    first = save(act, deal(), by="Sam")
    assert first["revision"] == 1
    with pytest.raises(ValueError, match="changed"):
        save(act, bill(), expected=0)
    with pytest.raises(ValueError, match="already exists"):
        save(act, deal())
    save(act, change("deal","deal",True, stage="contracted",evidence="Contract 74"), expected=1)
    h = history(act,"deal")
    assert [x["body"]["stage"] for x in h] == ["contracted","offered"]
    assert h[-1]["operator"] == "Sam" and read(act).revision == 2


def test_wrong_act_cant_import_and_duplicate_replay(act, acts):
    other = new_act("north-star","North Star","Kate",base=acts)
    f = {"format":"mimh-changes-1", "act":act.slug,"revision":0,"changes":[deal()]}
    assert not change_file(act,f)["saved"]
    with pytest.raises(ValueError, match="Wrong act"):
        change_file(other,f,commit=True)
    change_file(act,f,commit=True)
    with pytest.raises(ValueError, match="changed"):
        change_file(act,f,commit=True)
    assert not read(other).all("deal")
    assert not (act.work / "manager.sqlite3").exists()
    assert (act.root / "manager.sqlite3").stat().st_mode & 0o077 == 0


def test_race_allows_only_one_matching_revision(act):
    save(act, deal())
    def attempt(i):
        try:
            save(act, bill(f"bill-{i}"), expected=1)
            return True
        except ValueError as e:
            assert "changed" in str(e)
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(attempt, range(4))) == 1
    assert read(act).revision == 2


@pytest.mark.parametrize("bad", [
    {"kind":"delete","set":{}}, {"kind":"goal","set":[]}, {}, None, {"kind":"receipt","id":"../x"},
    deal(owner=""), deal(territory="earth"), deal(start="2026-12-30"), deal(fee="-1"),
    deal(fee="nan"), deal(evidence="done"), deal(ai="consent-recorded"), deal(due=""),
    bill(currency="JPY",amount="3.4"), bill(rate="101"), bill(rate="-0.1"), bill(amount="0"),
    bill(amount="10.009"), bill(currency="ZZZ"), bill(entry="bad\x00"), bill(stage="collected"),
    change("right","r",name="Track",isrc="NOPE",owner="Sam",check="splits"),
])
def test_invalid_fields_roll_back(act,bad):
    with pytest.raises(ValueError):
        save(act,bad)
    assert read(act).revision == 0


def test_exclusivity_and_usage_apply_after_delivery(act):
    save(act,deal("signed",stage="complete",exclusive_end="2027-02-01",usage_end=NOW,
                  paid_until="2027-01-10",notice="2027-01-05"),
         deal("maybe",start="2027-02-01",end="2027-03-01",exclusive="no",territory="us",category="footwear"),
         deal("far",start="2027-02-02",end="2027-03-03",exclusive="no"),
         deal("other",territory="GB",exclusive="no"), deal("past",stage="passed"),
         deal("unrelated",category="Food",exclusive="no"))
    d = {x["id"]:x for x in deal_board(read(act),TODAY)}
    assert [x["id"] for x in d["signed"]["conflicts"]] == ["maybe"]
    assert d["maybe"]["conflicts"][0]["id"] == "signed"
    assert not d["unrelated"]["conflicts"]
    assert len(d["signed"]["reminders"]) == 4 and not d["maybe"]["reminders"]
    save(act,change("review","r",deal="signed",milestone="notice",date=NOW,decision="Let it lapse"))
    assert len(next(x for x in deal_board(read(act),TODAY) if x["id"]=="signed")["reminders"]) == 3
    save(act,change("deal","signed",True,notice="2027-02-03"))
    assert len(next(x for x in deal_board(read(act),TODAY) if x["id"]=="signed")["reminders"]) == 4


def test_deliverables_need_evidence_and_sponsorship_review(act):
    save(act,deal(stage="contracted"),change("delivery","reel",name="Video",owner="Sam",due=NOW,deal="deal"))
    with pytest.raises(ValueError, match="outstanding"):
        save(act,change("deal","deal",True,stage="complete"))
    with pytest.raises(ValueError, match="disclosure"):
        save(act,change("delivery","reel",True,stage="delivered",sponsored="yes"))
    save(act,change("delivery","reel",True,stage="delivered",sponsored="yes",disclosure="In video, spoken + text"),
         change("deal","deal",True,stage="complete"))
    assert read(act).get("deal","deal")["stage"] == "complete"


def test_partial_receipt_commission_balances_and_reversal(act):
    save(act,deal(stage="contracted"),bill(deal="deal"),payment())
    b = read(act)
    r = receivables(b,TODAY)[0]
    assert (r["remaining"],r["late"],r["commission"],r["net"]) == (D("300.20"),6,D("38.02"),D("162.08"))
    assert cashflow(b,TODAY)["USD"]["open"] == D("300.20")
    d = deal_board(b,TODAY)[0]
    assert d["unbilled"] == D("9499.70") and d["balance"] == D("300.20")
    for wrong in (payment("extra"),payment("extra",reference="xyz",amount="300.21"),
                  payment("extra",date="2027-10-01"),change("invoice","bill",True,stage="void"),
                  change("receipt","wire",True,amount="0.01"),change("deal","deal",True,currency="EUR")):
        with pytest.raises(ValueError):
            save(act,wrong)
    save(act,payment("second",reference="ref 2",amount="300.20"))
    final = receivables(read(act),TODAY)[0]
    assert final["stage"] == "collected" and not final["remaining"] and not final["late"]
    assert final["commission"] == D("98.06")
    reversal = change("reversal","correct",receipt="wire",date=NOW,reason="Duplicated deposit")
    save(act,reversal)
    assert receivables(read(act),TODAY)[0]["remaining"] == D("200.10")
    with pytest.raises(ValueError, match="already been reversed"):
        save(act,{**reversal,"id":"again"})


def test_cashflow_distinguishes_deals_disputes_commitments_and_paid(act):
    spend = dict(name="Hotel",owner="Pat",partner="Example",due=NOW,amount="8")
    save(act,deal(),bill("a",currency="EUR",rate="",due=NOW),
         bill("b",currency="USD",due="2026-12-15",stage="disputed"),
         bill("c",currency="USD",due="2027-01-12",amount="100"),
         bill("d",currency="USD",due="2027-01-13",amount="200"),
         bill("e",currency="USD",due="",amount="280"),
         change("expense","sp1",stage="committed",**spend),
         change("expense","sp2",stage="paid",paid=NOW,reference="card ref 234",**spend),
         change("expense","sp3",stage="planned",**spend))
    cash = cashflow(read(act),TODAY)
    assert cash["EUR"]["due_in"] == D("500.30") and cash["USD"]["due_in"] == 100
    assert cash["USD"]["disputed"] == D("500.30") and cash["USD"]["undated"] == 280
    assert cash["USD"]["spent"] == cash["USD"]["planned"] == cash["USD"]["due_out"] == 8
    assert cash["USD"]["net_due"] == 92


def test_legacy_entries_retained_and_compatible(act):
    act.home.mkdir(exist_ok=True,parents=True)
    p = act.home / "money.json"
    body = json.dumps([dict(id="m123",entry="Show",amount=50.5,currency="USD",stage="invoiced",
                            since=NOW,counterparty="Hall")])
    p.write_text(body)
    assert money(act)[0]["amount"] == 50.5
    money_stage(act,"m123","collected","receipt 33")
    assert money(act)[0]["stage"] == "collected" and p.read_text() == body
    new = money_add(act,"Advance","Demo",10)
    assert len(money(act)) == 2 and new["balance"] == 10
    assert amount("100","JPY") == 100 and amount("0.011","KWD") == D(".011")


def test_show_count_pace_projection_cost_and_staleness(act):
    sid = show_add(act,"Portland","2026-12-20",cap=300)["id"]
    show_count(act,sid,20,day="2026-12-06")
    show_count(act,sid,45,day="2026-12-12")
    show_count(act,sid,50,day="2026-12-12")
    show_count(act,sid,300,day="2026-12-18")
    save(act,change("plan","portland",show=sid,owner="Sam",ticket="20",costs="2000",guarantee="800",
                    house="200",share="80",target="200"))
    p = tour_plans(read(act),TODAY)[0]
    assert p["pace"] == 5 and p["needed"] == 25 and p["projected"] == 90 and p["at_risk"]
    assert p["break_even"] == 135 and p["margins"]["current"] == -1200
    assert p["margins"]["capacity"] == 2640
    show_count(act,sid,40,day="2026-12-14")
    assert tour_plans(read(act),TODAY)[0]["projected"] is None
    save(act,change("plan","portland",True,costs="10000"))
    assert tour_plans(read(act),TODAY)[0]["unreachable"]
    with pytest.raises(ValueError):
        show_count(act,sid,-1)
    with pytest.raises(ValueError):
        show_count(act,sid,1,day="bad")


def test_break_even_is_the_first_covering_ticket_even_after_currency_rounding():
    rng = random.Random(991)
    for i in range(350):
        p = {"ticket":D(rng.randint(0,500))/100, "share":rng.choice((0,10,20,50,75,100)),
             "currency":rng.choice(("JPY","USD","KWD")), "costs":rng.randint(0,10000),
             "house":rng.randint(0,500), "guarantee":rng.randint(0,5000),
             "formula":rng.choice(("plus","higher-of"))}
        n = break_even(p)
        if n is None:
            assert not p["share"] or not p["ticket"]
        else:
            assert show_payout(p,n) >= p["costs"]
            assert not n or show_payout(p,n-1) < p["costs"]


def test_campaign_targets_count_only_increments_and_surface_unknowns(act):
    save(act,change("goal","list",name="Launch",metric="Fan opt-ins",owner="Sam",start="2026-12-01",
                    due="2026-12-20",target="200",baseline="100",budget="100",hypothesis="Test clip B"))
    assert goal_board(read(act),TODAY)[0]["status"] == "needs data"
    save(act,change("reading","dec",goal="list",date=NOW,total=125,spent="101"))
    g = goal_board(read(act),TODAY)[0]
    assert g["unit_cost"] == D("4.04") and g["over"] and g["progress"] == .25 and g["status"] == "behind"
    with pytest.raises(ValueError):
        save(act,change("goal","list",True,stage="closed"))
    with pytest.raises(ValueError):
        save(act,change("reading","double",goal="list",date=NOW,total="500"))
    save(act,change("reading","dec",True,total="95"))
    assert goal_board(read(act),TODAY)[0]["unit_cost"] is None
    save(act,change("goal","list",True,stage="closed",learning="Change the sign-up page"))
    assert goal_board(read(act),TODAY)[0]["status"] == "closed"


def test_cli_records_previews_and_handoffs(act, tmp_path, capsys):
    from mimh.cli import main
    def run(*args):
        code = main(["-a",act.slug,*args])
        result = capsys.readouterr()
        assert code == 0, result.err
        return json.loads(result.out)
    bill_args = ["record","invoice","--entry","Deposit","--counterparty","Club","--owner","Dana",
                 "--amount","50.75","--evidence","Agreement 22","--id","deposit"]
    assert not run(*bill_args,"--preview")["saved"]
    assert run(*bill_args)["saved"]
    assert run("record","invoice","--update","deposit","--evidence","Amendment 34","--due","2027-01-01")["saved"]
    assert run("book","cash")["cash"]["USD"]["open"] == "50.75"
    assert len(run("history","deposit")) == 2
    p = tmp_path / "changes.json"
    p.write_text(json.dumps({"format":"mimh-changes-1","act":act.slug,"revision":2,
        "changes":[change("task","notify",name="Check with promoter",owner="Dana")]}))
    assert not run("apply",str(p))["saved"]
    assert run("apply",str(p),"--commit")["revision"] == 3
    assert len(run("book","tasks")["tasks"]) == 1
    assert main(["-a",act.slug, "apply",str(p),"--commit"]) == 2
    assert "journal has changed" in capsys.readouterr().err


def test_catalog_csv_creates_reviews_never_claims(act, tmp_path, capsys):
    from mimh.cli import main
    f = tmp_path / "songs.csv"
    f.write_text("title,isrc,writers,splits\nCast,US-RC1-26-00001,Joy; Ana,70;30\n")
    args = ["-a",act.slug,"catalog",str(f),"--owner","Sam","--checks","splits,mlc,master","--due",NOW]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["new_checks"] == 3
    assert not read(act).all("right")
    assert main(args + ["--commit"]) == 0
    assert [x["stage"] for x in read(act).all("right")] == ["review"]*3
    capsys.readouterr()
    assert main(args + ["--commit"]) == 0
    assert json.loads(capsys.readouterr().out)["existing"] == 3
    f.write_text("title,isrc,writers,splits\nBad,US-RC1-26-00002,Joy; Ana,70;40\n")
    assert main(args + ["--commit"]) == 2
    assert len(read(act).all("right")) == 3


@pytest.mark.parametrize("column,artist",[("artist","Wrong artist"),("Artist Name",""),("artist","Harbor Lightship")])
def test_mixed_catalog_fails_as_one_unit_before_writing_rights(act,tmp_path,column,artist,capsys):
    from mimh.cli import main
    catalog_path=tmp_path/"songs.csv"
    catalog_path.write_text(f"title,isrc,writers,splits,{column}\n"
                            "First,USRC12600001,Sam,100,Harbor Lights\n"
                            f"Second,USRC12600002,Kim,100,{artist}\n")
    args=["-a",act.slug,"catalog",str(catalog_path),"--checks","mlc,master","--owner","Mo","--due",NOW]
    assert main(args)==2 and main(args+["--commit"])==2
    assert "does not match" in capsys.readouterr().err
    assert not read(act).all("right") and not (act.root/"manager.sqlite3").exists()
