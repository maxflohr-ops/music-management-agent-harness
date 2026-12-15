"""A brand lead must not reach qualification or outreach blind to an active exclusive hold."""
from datetime import date

import pytest

from mimh.followup import board
from mimh.records import read, record

from test_management import TODAY, deal, save

HOLD = dict(partner="Strideworks", stage="contracted", category="Footwear", territory="US,CA",
            start="2026-12-10", end="2027-01-01", exclusive_start="2026-12-10", exclusive_end="2027-01-23")


def lead(rid="mile", **kw):
    return {"kind": "opportunity", "id": rid, "edit": False, "set": {
        "name": "Winter runner spot", "partner": "Mile Eight", "channel": "brand", "stage": "lead",
        "market": "US", "owner": "Dana", "due": "2026-12-18", "date": "2026-12-14",
        "evidence": "demo brief 1", **kw}}


def qualify(act, rid="mile", evidence="demo call 2", **kw):
    return record(act, [{"kind": "opportunity", "id": rid, "edit": True, "set": dict(
        stage="qualified", contact="partnerships desk", fit="Runner audience matches the single",
        evidence=evidence, **kw)}], today=TODAY)


def card(act, rid="mile", day=TODAY):
    return next(r for r in board(read(act), day)["opportunities"] if r["id"] == rid)


def test_brand_lead_in_a_held_category_and_market_is_flagged(act):
    save(act, deal("sw", **HOLD))
    record(act, [lead(category="footwear")], today=TODAY)
    row = card(act)
    assert row["status"] == "exclusive hold"
    assert "Strideworks" in row["recommendation"] and "2027-01-23" in row["recommendation"]


def test_qualifying_against_an_active_hold_is_refused(act):
    save(act, deal("sw", **HOLD))
    record(act, [lead(category="Footwear")], today=TODAY)
    with pytest.raises(ValueError, match="Strideworks"):
        qualify(act)
    assert read(act).get("opportunity", "mile")["stage"] == "lead"


def test_brand_lead_without_a_category_asks_for_one_while_a_hold_is_active(act):
    save(act, deal("sw", **HOLD))
    record(act, [lead()], today=TODAY)
    assert card(act)["status"] == "category unknown"
    with pytest.raises(ValueError, match="category"):
        qualify(act)


CLEAR = {"exclusive hold", "category unknown"}


def test_other_markets_and_categories_stay_clear(act):
    save(act, deal("sw", **HOLD))
    record(act, [lead("uk", category="Footwear", market="UK", partner="North Lane"),
                 lead("bev", category="Beverage", partner="Fizz Co")], today=TODAY)
    assert card(act, "uk")["status"] not in CLEAR
    assert card(act, "bev")["status"] not in CLEAR
    qualify(act, "uk")
    qualify(act, "bev")


def test_hold_stops_applying_after_its_last_day(act):
    save(act, deal("sw", **HOLD))
    record(act, [lead(category="Footwear")], today=TODAY)
    assert card(act, day=date(2027, 1, 23))["status"] == "exclusive hold"
    assert card(act, day=date(2027, 1, 24))["status"] not in CLEAR


def test_the_holding_partner_and_non_brand_leads_are_not_blocked(act):
    save(act, deal("sw", **HOLD))
    record(act, [lead("own", category="Footwear", partner="Strideworks"),
                 lead("gig", channel="live", partner="Fictional Hall", market="US")], today=TODAY)
    assert card(act, "own")["status"] not in CLEAR
    assert card(act, "gig")["status"] not in CLEAR
    qualify(act, "own")
    qualify(act, "gig")


def test_a_documented_clearance_lets_the_manager_proceed(act):
    save(act, deal("sw", **HOLD))
    record(act, [lead(category="Footwear")], today=TODAY)
    record(act, [{"kind": "opportunity", "id": "mile", "edit": True, "set": dict(
        hold_check="cleared", evidence="Strideworks waiver email 3")}], today=TODAY)
    assert card(act)["status"] not in CLEAR
    qualify(act, evidence="demo call 4")
    assert read(act).get("opportunity", "mile")["stage"] == "qualified"


def test_cancelled_or_passed_holds_do_not_block(act):
    save(act, deal("sw", **dict(HOLD, stage="cancelled")))
    record(act, [lead(category="Footwear")], today=TODAY)
    assert card(act)["status"] not in CLEAR
    qualify(act)
