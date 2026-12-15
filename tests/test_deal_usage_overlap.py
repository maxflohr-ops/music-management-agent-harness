"""Exclusivity checks must count a campaign's paid media and usage, not only its posting dates."""
from mimh.boards import deal_board
from mimh.records import read

from test_management import TODAY, deal, save

HOLD = dict(partner="Strideworks", stage="contracted", start="2026-12-10", end="2027-01-01",
            exclusive_start="2026-12-10", exclusive_end="2027-01-23")


def conflicts(act, rid):
    return next(d for d in deal_board(read(act), TODAY) if d["id"] == rid)["conflicts"]


def test_paid_usage_inside_a_competitor_hold_is_a_conflict(act):
    # Mile Eight posts before the hold starts, but its paid cutdowns run until February.
    save(act, deal("sw", **HOLD),
         deal("me", partner="Mile Eight", exclusive="no", territory="US", start="2026-11-20",
              end="2026-12-05", usage_end="2027-02-12"))
    [risk] = conflicts(act, "me")
    assert risk["windows"] == [{"restricted_by": "Strideworks", "start": "2026-12-10", "end": "2027-01-23"}]


def test_window_runs_to_the_end_of_paid_media(act):
    save(act, deal("sw", **HOLD),
         deal("me", partner="Mile Eight", exclusive="no", territory="US", start="2026-12-24",
              end="2027-01-18", paid_until="2027-02-12"))
    [risk] = conflicts(act, "me")
    assert risk["windows"][0]["end"] == "2027-01-23"   # not the posting end, 2027-01-18


def test_posting_dates_still_decide_when_no_usage_is_recorded(act):
    save(act, deal("sw", **HOLD),
         deal("me", partner="Mile Eight", exclusive="no", territory="US", start="2026-11-20", end="2026-12-05"))
    assert conflicts(act, "me") == []


def test_order_of_records_does_not_hide_the_conflict(act):
    # Same facts, competing deal saved first: both deals still see each other.
    save(act, deal("me", partner="Mile Eight", exclusive="no", territory="US", start="2026-11-20",
                   end="2026-12-05", usage_end="2027-02-12"),
         deal("sw", **HOLD))
    assert [r["id"] for r in conflicts(act, "sw")] == ["me"]
    assert [r["id"] for r in conflicts(act, "me")] == ["sw"]


def test_usage_ending_on_the_first_held_day_overlaps(act):
    # Endpoints are inclusive: one shared day is still a conflict.
    save(act, deal("sw", **HOLD),
         deal("me", partner="Mile Eight", exclusive="no", territory="US", start="2026-11-20",
              end="2026-12-05", paid_until="2026-12-10"))
    [risk] = conflicts(act, "me")
    assert risk["windows"] == [{"restricted_by": "Strideworks", "start": "2026-12-10", "end": "2026-12-10"}]


def test_usage_ending_the_day_before_the_hold_is_clear(act):
    save(act, deal("sw", **HOLD),
         deal("me", partner="Mile Eight", exclusive="no", territory="US", start="2026-11-20",
              end="2026-12-05", paid_until="2026-12-09"))
    assert conflicts(act, "me") == []


def test_open_ended_campaign_is_not_narrowed_by_a_usage_date(act):
    # No posting end means the campaign is open-ended; a usage date must not close it
    # before the hold. The shared window stays unbounded ("") as elsewhere on the desk.
    save(act, deal("sw", **HOLD),
         deal("me", partner="Mile Eight", exclusive="no", territory="US", start="2026-11-20",
              end="", usage_end="2026-11-30"))
    [risk] = conflicts(act, "me")
    assert risk["windows"] == [{"restricted_by": "Strideworks", "start": "2026-12-10", "end": ""}]
