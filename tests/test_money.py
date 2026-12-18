"""The money desk: invoice drafts, the getback float and cost splits, and the year-end 1099 list.
Fakes only: no mail server and no network. All names, numbers and amounts are fictional."""
import json
from datetime import date, timedelta
from pathlib import Path
from decimal import Decimal

import pytest

from mimh import money
from mimh import send as sending
from mimh.act import Act, new_act
from mimh.cli import main
from mimh.records import read, record
from mimh.store import LocalStore, for_agent

from test_outreach import EMAIL_ON, _settings, mailer  # noqa: F401  (the fake mailer fixture)

TODAY = date.today()
DAY = (TODAY - timedelta(days=3)).isoformat()
REMIT = "Account holder: Harbor Management LLC\nBank: Example Bank\nAccount: 000111222333\nRouting: 000000000\n"
SECRET = "000111222333"


def _desk(act, remit=REMIT):
    base = act.root.parent
    money.set_issuer("hbm", name="Harbor Management LLC", prefix="HBM", address="1 Example Way, Long Beach, CA",
                     email="billing@harbormgmt.example", base=base)
    if remit is not None:
        p = money.remittance_path("hbm", base)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(remit)
    money.set_profile(act, commission="15", issuer="hbm")
    return base


def _receivable(act, rid="hall", amount="3000", excluded="200", **extra):
    record(act, [{"kind": "invoice", "id": rid, "set": {
        "entry": "Fall settlement", "counterparty": "Demo Hall", "amount": amount, "currency": "USD",
        "owner": "Dana", "reference": f"H-{rid}", "excluded": excluded, "evidence": "Settlement 41", **extra}}])


def _receipt(act, rid, invoice, amount, day=DAY):
    record(act, [{"kind": "receipt", "id": rid, "set": {"invoice": invoice, "amount": amount, "date": day,
                                                        "reference": f"REF-{rid}", "evidence": "Receipt 17"}}])


def _fronted(act, rid, amount, payer="North Star Records"):
    record(act, [{"kind": "invoice", "id": rid, "set": {
        "entry": f"Ad spend {rid}", "counterparty": payer, "amount": amount, "currency": "USD", "owner": "Dana",
        "stage": "fronted", "evidence": "Meta receipt 88"}}])


# ---------------- invoices: numbers, commission, tour ----------------

def test_numbers_are_per_issuer_with_a_suffix_on_collisions(act):
    base = _desk(act)
    _receivable(act)
    _receipt(act, "r1", "hall", "1200")
    day = date(2026, 12, 17)
    one = money.create(act, "lines", lines=money.free_lines(["Fan pages, November=1200"], "USD"),
                       bill_to="Harbor Lights", currency="USD", day=day)
    two = money.create(act, "commission", lines=money.commission_lines(act, money._read(base), TODAY)[0],
                       bill_to="Harbor Lights", currency="USD", day=day)
    assert (one["number"], two["number"]) == ("HBM-2026-1217", "HBM-2026-1217-B")
    with pytest.raises(ValueError, match="already uses HBM"):
        money.set_issuer("other", name="Atlas Choir LLC", prefix="HBM", base=base)
    money.void(one["number"], reason="Wrong month on the line", base=base)
    three = money.create(act, "lines", lines=money.free_lines(["Fan pages, December=1200"], "USD"),
                         bill_to="Harbor Lights", currency="USD", day=day)
    assert three["number"] == "HBM-2026-1217-C"                                 # a void number is never reused


def test_commission_deducts_excluded_first_and_never_bills_twice(act):
    base = _desk(act)
    _receivable(act)                                                            # USD 3,000 less USD 200 excluded
    _receivable(act, "brand", amount="1000", excluded="", rate="10")          # its own agreed rate wins
    _fronted(act, "ads", "500")                                                 # a reimbursement: never commissioned
    _receipt(act, "r1", "hall", "1200")
    _receipt(act, "r2", "brand", "1000")
    _receipt(act, "r3", "ads", "500")
    lines, checks = money.commission_lines(act, money._read(base), TODAY)
    assert [(ln["entry"], ln["amount"]) for ln in lines] == [("hall", "150.00"), ("brand", "100.00")]
    assert "less 200.00 excluded · 15%" in lines[0]["text"] and checks == []
    inv = money.create(act, "commission", lines=lines, bill_to="Harbor Lights", currency="USD")
    assert inv["total"] == "250.00"
    assert money.commission_lines(act, money._read(base), TODAY)[0] == []      # billed once
    _receipt(act, "r4", "hall", "800")
    again = money.commission_lines(act, money._read(base), TODAY)[0]
    assert [(ln["entry"], ln["amount"]) for ln in again] == [("hall", "120.00")]   # only what's new
    record(act, [{"kind": "reversal", "set": {"receipt": "r2", "date": TODAY.isoformat(),
                                              "reason": "Bounced payment", "evidence": "Bank notice 9"}}])
    credit = {ln["entry"]: ln for ln in money.commission_lines(act, money._read(base), TODAY)[0]}
    assert credit["brand"]["amount"] == "-100.00" and "credit" in credit["brand"]["text"]


def test_commission_needs_an_agreed_rate_and_one_currency(act, acts):
    other = new_act("atlas-choir", "Atlas Choir", "Dana", base=acts)
    _desk(act)
    record(other, [{"kind": "invoice", "id": "gig", "set": {"entry": "Club night", "counterparty": "Demo Club",
                    "amount": "900", "currency": "USD", "owner": "Dana", "evidence": "Settlement 9"}}])
    _receipt(other, "r1", "gig", "900")
    lines, checks = money.commission_lines(other, money._read(acts), TODAY)
    assert lines == [] and "no agreed rate" in checks[0]                         # never an assumed rate
    _receivable(act)
    record(act, [{"kind": "invoice", "id": "eu", "set": {"entry": "Paris", "counterparty": "Demo Salle",
                  "amount": "800", "currency": "EUR", "owner": "Dana", "evidence": "Settlement 12"}}])
    _receipt(act, "r1", "hall", "1200")
    _receipt(act, "r2", "eu", "800")
    assert main(["-a", "harbor-lights", "money", "invoice", "commission"]) == 2  # USD and EUR: bill each
    assert main(["-a", "harbor-lights", "money", "invoice", "commission", "--currency", "EUR"]) == 0


def test_tour_statement_reconciles_show_by_show(act, tmp_path):
    base = _desk(act)
    money.set_issuer("harbor-co", name="Harbor Lights Music Inc.", prefix="HLM", base=base)
    money.set_profile(act, artist_issuer="harbor-co")
    sheet = tmp_path / "statement.csv"
    sheet.write_text("Date,Show,Fee,Withheld,Deposit received,Agency commission,Tax on commission,Commission deducted\n"
                     '2026-10-02,Lisbon · Musicbox,"2,000.00",0,1000,200,26,\n'
                     "2026-10-04,Madrid · Sala Sol,1800,270,630,,,yes\n"
                     "2026-10-06,Paris · Petit Bain,2200,0,1100,,,\n")
    assert main(["-a", "harbor-lights", "money", "invoice", "tour", str(sheet), "--to", "North Star Agency",
                 "--currency", "USD", "--agency-rate", "10", "--tax-rate", "13", "--no-convert",
                 "--date", "2026-12-17"]) == 0
    inv = money._read(base)["invoices"]["HLM-2026-1217"]
    assert [ln["amount"] for ln in inv["lines"]] == ["774.00", "630.00", "851.40"]  # deducted once, never twice
    assert inv["total"] == "2255.40" and inv["issuer"]["name"] == "Harbor Lights Music Inc."
    assert inv["notes"] == ["Commission already deducted on 1 show.", "Pay in USD. Do not convert."]
    assert "withheld 270.00" in inv["text"] and "commission already deducted" in inv["text"]
    page = (money.folder(base) / "invoices" / "HLM-2026-1217.html").read_text()
    assert "Tax on commission" in page and "<script" not in page and "http" not in page
    # The payee name has to be the bank account's holder. No file for this issuer yet, then a mismatch.
    assert "no payment details" in money.holder_check(inv["issuer"], "harbor-co", base)[0]
    money.remittance_path("harbor-co", base).write_text("Account holder: Harbor Lights Music\nAccount: 1234567\n")
    assert "isn't the account holder" in money.holder_check(inv["issuer"], "harbor-co", base)[0]
    sheet.write_text("Date,Show,Deposit,Currency\n2026-10-02,Lisbon,1000,EUR\n")
    with pytest.raises(ValueError, match="One currency per invoice"):
        money.tour_lines(sheet, "USD")


def test_numbers_and_ai_wording_stay_off_invoices(act):
    _desk(act)
    for line in ("Fan pages, acct 000111222333=100", "Fan pages EIN 12-3456789=100", "SSN 123-45-6789=100",
                 "Card 4242 4242 4242 4242=100", "Written by Claude=100"):
        with pytest.raises(ValueError):
            money.free_lines([line], "USD")
    assert money.free_lines(["Fan pages, Nov 2026 (ZIP 90802-1234)=100"], "USD")[0]["amount"] == "100.00"
    with pytest.raises(ValueError, match="tax ID"):
        money.set_payee("Sam Rivera", evidence="W-9 with TIN 123456789")


# ---------------- approvals, send and the remittance file ----------------

def test_invoice_goes_out_only_after_a_yes_with_remittance_from_the_file(act, mailer, monkeypatch):  # noqa: F811
    base = _desk(act)
    _receivable(act)
    _receipt(act, "r1", "hall", "1200")
    inv = money.create(act, "commission", lines=money.commission_lines(act, money._read(base), TODAY)[0],
                       bill_to="Harbor Lights", currency="USD")
    q = money.queue(inv["number"], to="ops@harborlights.example", source="Contract notices clause", base=base)
    code = q["code"]
    act = _settings(act, **EMAIL_ON)
    with pytest.raises(ValueError):
        sending.deliver(act, code)                                              # no yes, nothing goes
    assert mailer.sent == []
    store = LocalStore(act.home, act)
    row = next(r for r in store.approvals() if r["id"] == code)
    assert row["kind"] == "invoice" and money.REMIT in row["body"] and SECRET not in json.dumps(row)
    agent_view = for_agent(row)
    assert agent_view["body"] == agent_view["to"] == agent_view["subject"] == ""
    batch = store.batch()                                     # the manager approves from a phone: who and how much
    assert "Bill to: Harbor Lights · Total due: USD 150.00 · emailed to ops@harborlights.example" in batch
    assert SECRET not in batch and "Example Bank" not in batch
    assert "150.00" not in json.dumps(for_agent(row))
    store.record_answer(code, "yes", by="Dana")
    req = sending.deliver(act, code)
    assert req["status"] == "sent" and len(mailer.sent) == 1
    mail = mailer.sent[0]
    assert mail["to"] == "ops@harborlights.example" and SECRET in mail["body"] and money.REMIT not in mail["body"]
    assert mail["subject"] == f"Invoice {inv['number']} from Harbor Management LLC"
    for word in ("Claude", "AI ", "agent"):
        assert word not in mail["body"]
    # The bank details live only in the remittance file and the printed copies in _money.
    for p in [act.root / "manager.sqlite3", money.folder(base) / "state.json", *act.root.rglob("*.json*")]:
        assert SECRET.encode() not in p.read_bytes(), p
    assert SECRET in (money.folder(base) / "invoices" / f"{inv['number']}.txt").read_text()
    assert money.status(money._read(base)["invoices"][inv["number"]], base) == "sent"
    with pytest.raises(ValueError, match="already went out"):
        money.queue(inv["number"], to="ops@harborlights.example", source="Contract notices clause", base=base)


def test_changed_payment_details_need_a_fresh_yes(act, mailer):  # noqa: F811
    base = _desk(act)
    inv = money.create(act, "lines", lines=money.free_lines(["Fan pages, November=1200"], "USD"),
                       bill_to="Harbor Lights", currency="USD")
    code = money.queue(inv["number"], to="ops@harborlights.example", source="Contract notices clause",
                       base=base)["code"]
    act = _settings(act, **EMAIL_ON)
    store = LocalStore(act.home, act)
    store.record_answer(code, "yes", by="Dana")
    money.remittance_path("hbm", base).write_text(REMIT.replace("000111222333", "999888777666"))
    with pytest.raises(ValueError, match="changed after"):
        sending.deliver(act, code)
    assert mailer.sent == []
    fresh = money.queue(inv["number"], to="ops@harborlights.example", source="Contract notices clause", base=base)
    assert fresh["code"] != code and fresh["status"] == "pending"
    assert next(r for r in store.approvals(None) if r["id"] == code)["status"] == "superseded"
    store.record_answer(fresh["code"], "yes", by="Dana")
    assert sending.deliver(act, fresh["code"])["status"] == "sent" and "999888777666" in mailer.sent[0]["body"]


def test_sending_off_is_a_handoff_and_a_void_invoice_cannot_be_approved(act):
    base = _desk(act)
    one = money.create(act, "lines", lines=money.free_lines(["Fan pages, November=1200"], "USD"),
                       bill_to="Harbor Lights", currency="USD")
    code = money.queue(one["number"], to="ops@harborlights.example", source="Contract notices clause",
                       base=base)["code"]
    store = LocalStore(act.home, act)
    store.record_answer(code, "yes", by="Dana")
    req = sending.deliver(act, code)
    assert req["status"] == "handoff" and req["printable"].endswith(f"{one['number']}.html")
    assert SECRET not in (act.root / "handoffs" / f"{code}.json").read_text()
    two = money.create(act, "lines", lines=money.free_lines(["Fan pages, December=900"], "USD"),
                       bill_to="Harbor Lights", currency="USD")
    code2 = money.queue(two["number"], to="ops@harborlights.example", source="Contract notices clause",
                        base=base)["code"]
    money.void(two["number"], reason="Billed on the wrong month", base=base)
    with pytest.raises(ValueError, match="void"):
        store.record_answer(code2, "yes", by="Dana")
    with pytest.raises(ValueError, match="Add your payment details"):
        money.remittance_path("hbm", base).unlink()
        money.queue(one["number"], to="ops@harborlights.example", source="Contract notices clause", base=base)


# ---------------- the getback float and splits ----------------

def test_float_bills_up_to_what_the_payer_authorized(act):
    base = _desk(act)
    _fronted(act, "fan", "500")
    _fronted(act, "ads", "2000")
    g = money.float_rows(act)[0]
    assert (g["bill_now"], g["hold"]) == (0, Decimal("2500.00"))               # nothing authorized, nothing billed
    money.set_cap(act, "North Star Records", "1500", "USD", "Label email 11/02")
    g = money.float_rows(act)[0]
    assert (g["bill_now"], g["hold"]) == (Decimal("1500.00"), Decimal("1000.00"))
    assert [e["bill_now"] for e in g["entries"]] == [Decimal("500.00"), Decimal("1000.00")]   # oldest first
    assert main(["-a", "harbor-lights", "money", "invoice", "getback", "North Star Records"]) == 0
    inv = next(iter(money._read(base)["invoices"].values()))
    assert inv["kind"] == "getback" and inv["total"] == "1500.00" and inv["bill_to"] == "North Star Records"
    assert "part: 1,000.00 of 2,000.00 open" in inv["lines"][1]["text"]
    g = money.float_rows(act)[0]
    assert (g["billed"], g["bill_now"], g["hold"]) == (Decimal("1500.00"), 0, Decimal("1000.00"))
    with pytest.raises(ValueError, match="proof"):
        money.mark_paid(inv["number"], reference="NSR-77", day=DAY, evidence="", base=base)
    with pytest.raises(ValueError, match="future"):
        money.mark_paid(inv["number"], reference="NSR-77", day=(TODAY + timedelta(days=2)).isoformat(),
                        evidence="Bank statement", base=base)
    money.mark_paid(inv["number"], reference="NSR-77", day=DAY, evidence="Bank statement Dec 16", base=base)
    book = read(act)
    assert sorted(r["amount"] for r in book.all("receipt")) == ["1000.00", "500.00"]   # the journal closes them
    money.set_cap(act, "North Star Records", "all", "USD", "Label email 12/01: all of it")
    g = money.float_rows(act)[0]
    assert (g["paid"], g["bill_now"], g["hold"]) == (Decimal("1500.00"), Decimal("1000.00"), 0)


def test_split_puts_one_vendor_bill_on_each_act(act, acts):
    new_act("atlas-choir", "Atlas Choir", "Dana", base=acts)
    args = ["money", "split", "Sam", "1000.01", "--currency", "USD", "--share", "harbor-lights=50",
            "--share", "atlas-choir=50", "--payer", "harbor-lights=North Star Records",
            "--payer", "atlas-choir=Atlas Choir LLC", "--evidence", "Sam invoice 14", "--entry", "Fan pages, November"]
    assert main(args) == 0
    hl = read(act).all("invoice")
    ac = read(Act.load("atlas-choir", acts)).all("invoice")
    assert [(r["amount"], r["stage"], r["counterparty"]) for r in hl] == [("500.01", "fronted", "North Star Records")]
    assert [(r["amount"], r["counterparty"]) for r in ac] == [("500.00", "Atlas Choir LLC")]
    assert "split Harbor Lights 50%, Atlas Choir 50%" in hl[0]["notes"]
    assert main(args) == 2                                                      # the same bill is never split twice
    assert len(read(act).all("invoice")) == 1
    bad = [x if x != "atlas-choir=50" else "atlas-choir=40" for x in args]
    assert main(bad) == 2
    with pytest.raises(ValueError, match="who pays"):
        money.split_cost("Sam", "100", "USD", {"harbor-lights": "50", "atlas-choir": "50"},
                         {"harbor-lights": "North Star Records"}, "Sam invoice 15", base=acts)


# ---------------- the year-end list ----------------

LEDGER = """Item,Direction,Counterparty,Amount,Currency,Desk,Due,Status,Last checked,Source,Notes
Zelle'd Sam 1500 for fan pages,out,Sam,1500.00,USD,Harbor Lights,,sent,2026-03-02,text,check: who
paid Sam $700 for fan pages,out,Sam,700.00,USD,Harbor Lights,,sent,2026-06-02,text,
paid Rio Edits 900 on PayPal,out,Rio Edits,900.00,USD,House,,sent,2026-05-01,text,
paid Rio Edits 1900 by card,out,Rio Edits,1900.00,USD,House,,paid,2026-07-01,text,
label owes us 2000,in,North Star Records,2000.00,USD,Harbor Lights,,expected,2026-07-01,text,
paid Mo 650,out,Mo Park,650.00,USD,House,,sent,2026-08-01,text,
paid Lena 2100 by wire,out,Lena Ortiz,2100.00,USD,House,,sent,2026-04-04,text,
paid Lena 650 by wire,out,Lena Ortiz,650.00,USD,House,,sent,2025-12-30,text,
paid 123-45-6789 by check,out,=cmd 123-45-6789,10.00,USD,House,,sent,2026-02-01,text,
paid Mo some cash,out,Mo Park,,,House,,sent,2026-09-01,text,check: amount
"""


def test_year_end_list_for_the_cpa(act, acts):
    base = acts
    (acts / "_accounting").mkdir()
    (acts / "_accounting" / "ledger.csv").write_text(LEDGER)
    record(act, [{"kind": "expense", "set": {"name": "Mixing, Night Swim", "partner": "Lena Ortiz", "owner": "Dana",
                  "amount": "2100", "currency": "USD", "stage": "paid", "paid": "2026-04-03",
                  "reference": "ACH 4471", "evidence": "Lena invoice 3"}}])
    money.set_payee("Sam", w9="yes", method="zelle", evidence="W-9 received 2026-02-01", base=base)
    assert main(["money", "1099", "2026"]) == 0
    res = money.year_end(2026, base=base)
    rows = {r["Payee"]: r for r in res["rows"]}
    assert rows["Sam"]["Zelle/ACH/wire/check/cash"] == "2,200.00"              # the payee's usual way fills a gap
    assert (rows["Sam"]["Over USD 2,000"], rows["Sam"]["W-9 on file"]) == ("yes", "yes")
    assert rows["Rio Edits"]["Card/PayPal/Venmo/Cash App"] == "2,800.00" and rows["Rio Edits"]["Over USD 600"] == "no"
    assert rows["Mo Park"]["Over USD 600"] == "check: method unknown"
    lena = rows["Lena Ortiz"]
    assert lena["Payments"] == 2 and lena["Sources"] == "journal, ledger" and "possible repeat" in lena["Check"]
    assert "get a W-9" in lena["Check"] and lena["W-9 on file"] == "unknown"
    assert "North Star Records" not in rows                                     # money in is not a payment
    text = (money.folder(base) / "1099-2026.csv").read_text()
    assert "123-45-6789" not in text and "[tax ID removed]" in text and "\n'=cmd" in text
    assert res["threshold"] == 2000 and "not tax advice" in res["summary"]
    assert "1 ledger line(s) paid out in 2026 have no amount" in res["summary"]   # listed, never guessed
    assert main(["money", "1099", "2026", "--out", str(act.work / "1099.csv")]) == 2   # agents read work/
    old = money.year_end(2025, base=base)
    assert old["threshold"] == 600 and [r["Payee"] for r in old["rows"]] == ["Lena Ortiz"]
    assert money.year_end(2026, threshold="600", base=base)["threshold"] == 600


def test_old_money_commands_still_work(act, capsys):
    assert main(["money"]) == 1                                                 # owed in needs an act
    assert main(["-a", "harbor-lights", "money", "add", "Fall settlement", "Demo Hall", "3000",
                 "--evidence", "Settlement 41"]) == 0
    assert "USD 3,000.00 outstanding" in capsys.readouterr().out


# ---------------- council review fixes ----------------
@pytest.mark.parametrize("line", ["OpenAI API credits, November", "Anthropic API usage", "GPT-4o tokens",
                                  "Edits generated by AI", "Artificial intelligence tools", "AI tools, November",
                                  "Midjourney seats", "DALL-E images", "ElevenLabs voice"])
def test_ai_vendors_models_and_any_ai_mention_stay_off_invoices(act, line):
    _desk(act)
    with pytest.raises(ValueError, match="AI wording"):
        money.free_lines([f"{line}=120"], "USD")


def test_the_ai_rule_leaves_ordinary_words_alone(act):
    _desk(act)
    ok = money.free_lines(["Air travel, Paris=120", "Maine show deposit=50", "Gemini Club rental=80",
                           "Teatro dalle Vigne=10", "Paid ads, Night Swim=60"], "USD")
    assert len(ok) == 5
    assert any("AI wording" in x for x in act.lint("Loved the cut. It was made with AI, right?", kind="email"))
    assert any("AI wording" in x for x in act.lint("We'll cover your GPT-4o tokens.", kind="email"))
    assert not act.lint("Is AI Bad? Episode 3 is live", kind="post")      # a show title is not a disclosure


def test_no_rate_prints_the_check_line_never_a_guess(act, capsys):
    base = act.root.parent
    money.set_issuer("hbm", name="Harbor Management LLC", prefix="HBM", base=base)
    money.set_profile(act, issuer="hbm")                                      # no commission rate anywhere
    _receivable(act)
    _receipt(act, "r1", "hall", "1200")
    capsys.readouterr()
    assert main(["-a", "harbor-lights", "money", "invoice", "commission"]) == 2
    err = capsys.readouterr().err
    assert "Nothing new to bill" in err and "check: no agreed rate for Fall settlement" in err


def test_a_reversal_below_zero_makes_a_labeled_credit_note(act, mailer):  # noqa: F811
    base = _desk(act)
    _receivable(act, "brand", amount="1000", excluded="", rate="10")
    _receipt(act, "r1", "brand", "1000")
    money.create(act, "commission", lines=money.commission_lines(act, money._read(base), TODAY)[0],
                 bill_to="Harbor Lights", currency="USD")
    record(act, [{"kind": "reversal", "set": {"receipt": "r1", "date": TODAY.isoformat(),
                                              "reason": "Bounced payment", "evidence": "Bank notice 9"}}])
    lines = money.commission_lines(act, money._read(base), TODAY)[0]
    assert [ln["amount"] for ln in lines] == ["-100.00"]
    credit = money.create(act, "commission", lines=lines, bill_to="Harbor Lights", currency="USD")
    text = credit["text"]
    assert credit["credit"] is True and credit["total"] == "-100.00"
    assert text.startswith(f"CREDIT NOTE {credit['number']}") and "Credit to: Harbor Lights" in text
    assert "Total credit: USD 100.00" in text and "Nothing to pay" in text
    assert "Total due" not in text and money.REMIT not in text and "Payment details" not in text
    page = (money.folder(base) / "invoices" / f"{credit['number']}.html").read_text()
    assert "<h1>Credit note</h1>" in page and SECRET not in page and "Payment details" not in page
    assert money.commission_lines(act, money._read(base), TODAY)[0] == []    # credited once
    code = money.queue(credit["number"], to="ops@harborlights.example", source="Contract notices clause",
                       base=base)["code"]
    store = LocalStore(act.home, act)
    assert "Credit to: Harbor Lights · Total credit: USD 100.00" in store.batch()
    store.record_answer(code, "yes", by="Dana")
    act = _settings(act, **EMAIL_ON)
    assert sending.deliver(act, code)["status"] == "sent"
    assert mailer.sent[0]["subject"].startswith("Credit note") and SECRET not in mailer.sent[0]["body"]
    with pytest.raises(ValueError, match="Nothing to bill"):
        money.create(act, "lines", lines=[{"text": "Even", "amount": "0.00", "currency": "USD"}],
                     bill_to="Harbor Lights", currency="USD")


def test_1099_threshold_is_checked_and_later_years_say_check_the_index(act, acts, capsys):
    for bad in ("abc", "-5", "0"):
        assert main(["money", "1099", "2026", "--threshold", bad]) == 2
        assert "--threshold: a positive amount" in capsys.readouterr().err
    assert money.year_end(2026, threshold="1,000", base=acts)["threshold"] == 1000
    now = money.year_end(2026, base=acts)["summary"]
    assert "USD 600 through 2025, USD 2,000 for 2026, indexed for inflation after" in now
    assert "indexed threshold" not in now
    later = money.year_end(2027, base=acts)
    assert later["threshold"] == 2000 and "Check 2027's indexed threshold." in later["summary"]
    assert "indexed threshold" not in money.year_end(2027, threshold="2100", base=acts)["summary"]


def test_1099_out_never_writes_inside_the_harness_checkout(act, acts):
    repo = Path(money.__file__).resolve().parents[1]
    assert (repo / "pyproject.toml").is_file()
    target = repo / "1099-council-check.csv"
    assert main(["money", "1099", "2026", "--out", str(target)]) == 2
    assert not target.exists() and not target.with_suffix(".txt").exists()
    assert main(["money", "1099", "2026", "--out", str(acts.parent / "cpa" / "1099.csv")]) == 0


def test_a_split_vendor_is_on_the_1099_list_once_the_payment_is_logged(act, acts, capsys):
    new_act("atlas-choir", "Atlas Choir", "Dana", base=acts)
    assert main(["money", "split", "Sam", "1000", "--currency", "USD", "--share", "harbor-lights=50",
                 "--share", "atlas-choir=50", "--payer", "harbor-lights=North Star Records",
                 "--payer", "atlas-choir=Atlas Choir LLC", "--evidence", "Sam invoice 14"]) == 0
    assert "Your payment to Sam goes on the 1099 list only once you log it as paid" in capsys.readouterr().out
    year = int(DAY[:4])
    assert "Sam" not in {r["Payee"] for r in money.year_end(year, base=acts)["rows"]}   # owed back isn't paid out
    record(act, [{"kind": "expense", "set": {"name": "Fan pages, November", "partner": "Sam", "owner": "Dana",
                                             "amount": "1000", "currency": "USD", "stage": "paid", "paid": DAY,
                                             "reference": "Zelle 4471", "evidence": "Sam invoice 14"}}])
    rows = {r["Payee"]: r for r in money.year_end(year, base=acts)["rows"]}
    assert rows["Sam"]["Zelle/ACH/wire/check/cash"] == "1,000.00"
