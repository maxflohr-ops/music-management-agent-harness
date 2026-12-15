"""Offline, synthetic manager intake, verification and opportunity tracking."""
import json
import socket
import time
from datetime import date, datetime, timezone

import pytest

from mimh.cli import main
from mimh.exports import artist_update, calendar
from mimh.followup import board, ingest
from mimh.records import history, read, record

STAMP = datetime(2026, 12, 14, 20, tzinfo=timezone.utc).timestamp()
TODAY = date(2026, 12, 14)
ARTIST = "harbor-lights"
OPEN = dict(kind="email", artist=ARTIST, ref="m1", thread="t1", at="2026-12-12T12:13:00Z",
            name="Check stem delivery", partner="Sable", due="2026-12-17", waiting=True)
LEAD = dict(kind="opportunity", artist=ARTIST, ref="m2", thread="t2", at="2026-12-12T12:13:00Z",
            name="Night slot", partner="Fictional Hall", channel="live", deadline="2026-12-15", due="2026-12-17")


def feed(*events, hour=15, health="current"):
    return dict(format="mimh-inbox-1", artist=ARTIST, source="team", availability=health,
                checked_at=f"2026-12-14T{hour}:00:00Z", events=list(events))


def save(act, data):
    preview = ingest(act, data, stamp=STAMP)
    return ingest(act, data, stamp=STAMP, commit=preview["digest"])


def edit(act, row, evidence, **patch):
    kind = "opportunity" if "channel" in row else "commitment"
    return record(act, [dict(kind=kind, id=row["id"], edit=True, set=dict(evidence=evidence, **patch))], today=TODAY)


def test_cli_inbox_roundtrip_private(act, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: STAMP)
    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("Network"))
    p = tmp_path / "feed.json"
    p.write_text(json.dumps(feed(OPEN, OPEN, LEAD)))
    cmd = ["-a", act.slug, "inbox", str(p)]
    assert main(cmd) == 0
    preview = json.loads(capsys.readouterr().out)
    assert len(preview["results"]) == 2 and not preview["saved"] and preview["skipped"] == 1
    assert not (act.root / "manager.sqlite3").exists()
    commit = [*cmd, "--commit", preview["digest"]]
    p.write_text(json.dumps(feed(dict(OPEN, name="Something else"), LEAD)))
    assert main(commit) == 2 and read(act).revision == 0
    capsys.readouterr()
    p.write_text(json.dumps(feed(OPEN, OPEN, LEAD)))
    assert main(commit) == 0
    assert json.loads(capsys.readouterr().out)["saved"]
    assert main(commit) == 0 and read(act).revision == 2
    capsys.readouterr()
    p.unlink()
    view = board(read(act), TODAY)
    assert view["commitments"][0]["review_on"] == "2026-12-17"
    assert not view["commitments"][0]["urgent"]
    assert view["opportunities"][0]["review_on"] == "2026-12-15"
    assert main(["-a", act.slug, "brief", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert {r["kind"] for r in rows} >= {"commitment", "opportunity"}
    for body in (artist_update(act, stamp=STAMP), calendar([act], stamp=STAMP)):
        assert all(secret not in body for secret in ("Sable", "Fictional Hall", "team/m1", "Check stem delivery"))
    assert not (act.home / "outbox").exists() and not (act.work / "drafts").exists()


def test_unavailable_recovery_reply_and_proof(act):
    save(act, feed(OPEN))
    save(act, feed(hour=16, health="unavailable"))
    row, = board(read(act), TODAY)["commitments"]
    assert row["status"] == "source unavailable" and row["urgent"] and row["stage"] == "waiting"
    assert not save(act, feed(OPEN))["saved"]
    assert board(read(act), TODAY)["commitments"][0]["source_status"] == "unavailable"
    save(act, feed(hour=17))
    assert board(read(act), date(2026, 12, 22))["commitments"][0]["source_status"] == "stale"
    reply = dict(kind="reply", artist=ARTIST, thread="t1", ref="r2", at="2026-12-14T17:09:00Z", notes="Ready for review")
    save(act, feed(reply, hour=18))
    row, = board(read(act), TODAY)["commitments"]
    assert row["stage"] == "replied" and row["review_on"] == TODAY.isoformat()
    with pytest.raises(ValueError, match="proof"):
        edit(act, row, "Manager read", stage="verified")
    edit(act, row, "Session check", stage="verified", proof="Mix engineer receipt 23")
    closed, = board(read(act), TODAY)["commitments"]
    assert closed["stage"] == "verified" and not closed["review_on"]
    assert not save(act, feed(OPEN, reply, hour=19))["saved"]
    assert len(history(act, row["id"])) == 5


def test_lead_decision_conflict_and_outcome(act):
    save(act, feed(LEAD))
    lead, = board(read(act), TODAY)["opportunities"]
    assert lead["status"] == "missing contact"
    with pytest.raises(ValueError, match="fit"):
        edit(act, lead, "Reviewed offer", stage="qualified")
    with pytest.raises(ValueError, match="policy"):
        edit(act, lead, "Reviewed offer", stage="qualified", contact="a@oldlabel.example", fit="Local crowd")
    edit(act, lead, "Reviewed venue listing", stage="qualified", contact="Venue booker", fit="Local crowd")
    other = dict(LEAD, ref="new", thread="new", partner=" fictional  HALL ")
    assert save(act, feed(other))["skipped"] == 1
    conflict = dict(kind="conflict", artist=ARTIST, thread="t2", ref="m4", at="2026-12-14T14:00:00Z",
                    notes="Another opener announced")
    save(act, feed(conflict, hour=16))
    contested, = board(read(act), TODAY)["opportunities"]
    assert contested["status"] == "conflicting evidence" and contested["source_status"] == "current"
    with pytest.raises(ValueError, match="conflicting"):
        edit(act, lead, "Review booking", stage="won", outcome="Support slot")
    with pytest.raises(ValueError, match="outcome"):
        edit(act, lead, "Promoter confirms", stage="lost")
    edit(act, lead, "Promoter confirms", stage="lost", outcome="Slot filled", disputed="no")
    assert not board(read(act), TODAY)["opportunities"][0]["review_on"]
    assert not read(act).all("deal") and not read(act).all("invoice")


@pytest.mark.parametrize("bad", [
    feed(dict(OPEN, artist="another")), feed(dict(OPEN, at="2026-12-15T12:00:00Z")),
    feed(dict(OPEN, at="2026-12-13T12:00:00")), feed(OPEN, dict(OPEN, name="Conflict")),
    feed(dict(OPEN, body="PRIVATE")), feed(dict(OPEN, stage="verified")), feed(OPEN, health="unavailable"),
    feed(dict(OPEN, thread="bad/id")), feed(OPEN, hour=22), dict(feed(OPEN), artist="another"),
    feed(dict(OPEN, deal="absent")), feed(dict(OPEN, kind="reply")),
])
def test_reject_bad_event(act, bad):
    with pytest.raises(ValueError):
        ingest(act, bad, stamp=STAMP)
    assert read(act).revision == 0


def test_history_ref_and_same_batch_reply(act):
    reply = dict(kind="reply", artist=ARTIST, thread="t1", ref="m5", at="2026-12-14T11:09:00Z")
    save(act, feed(reply, OPEN))
    row, = board(read(act), TODAY)["commitments"]
    assert row["stage"] == "replied"
    edit(act, row, "Checked yesterday", stage="waiting")
    assert not save(act, feed(OPEN, reply))["saved"]
    with pytest.raises(ValueError, match="Conflicting copies"):
        save(act, feed(dict(OPEN, name="A different request")))
    assert read(act).revision == 2


def test_partial_event_does_not_refresh_other_threads(act):
    save(act, feed(LEAD))
    save(act, feed(hour=16, health="unavailable"))
    data = feed(OPEN, hour=17)
    preview = ingest(act, data, stamp=STAMP, partial=True)
    assert len(preview["results"]) == 1
    with pytest.raises(ValueError, match="preview changed"):
        ingest(act, data, stamp=STAMP, commit=preview["digest"])
    ingest(act, data, stamp=STAMP, commit=preview["digest"], partial=True)
    view = board(read(act), TODAY)
    assert view["commitments"][0]["source_status"] == "current"
    assert view["opportunities"][0]["source_status"] == "unavailable"


def test_show_date_is_optional_and_expired_shows_stop_qualification(act):
    event = dict(LEAD, market="Portland", show_date="2026-12-13", rating="strong",
                 contact="Promoter", fit="Local audience")
    save(act, feed(event))
    row, = board(read(act), TODAY)["opportunities"]
    assert row["rating"] == "strong" and row["market"] == "Portland"
    assert row["urgent"] and "close" in row["recommendation"]
    with pytest.raises(ValueError, match="show date has passed"):
        edit(act, row, "Reviewed listing", stage="qualified")
    edit(act, row, "Confirmed reschedule", show_date="2026-12-24", stage="qualified")
    other = dict(LEAD, name="Another show", thread="t3", ref="r4")
    save(act, feed(other))
    unknown, = (x for x in board(read(act), TODAY)["opportunities"] if x["thread"] == "t3")
    assert unknown["rating"] == "unassessed" and unknown["show_date"] == "" and unknown["market"] == ""


def test_grouped_cases_keep_individual_proof_and_next_check(act):
    save(act, feed(LEAD))
    lead, = read(act).all("opportunity")
    first = dict(OPEN, case_name="Echo Room", opportunity=lead["id"])
    second = dict(first, thread="t3", ref="m3", name="Confirm set length", due="2026-12-16")
    other = dict(OPEN, thread="t4", ref="m4", name="Unrelated delivery")
    save(act, feed(first, second, other))
    view = board(read(act), TODAY)
    assert len(view["commitments"]) == 3
    a, b = [x for x in view["commitments"] if x["case_name"]]
    assert view["cases"] == [dict(name="Echo Room", open=2, total=2, verified=0,
                                  next_id=a["id"], ids=[a["id"], b["id"]])]
    assert a["thread"] == "t3" and a["opportunity"] == b["opportunity"] == lead["id"]
    edit(act, a, "Venue confirmation 3", stage="verified", proof="Set sheet 3")
    case, = board(read(act), TODAY)["cases"]
    assert case["verified"] == case["open"] == 1 and case["next_id"] == b["id"]
    edit(act, b, "Stems unnecessary", stage="cancelled", case_name="echo   ROOM")
    case, = board(read(act), TODAY)["cases"]
    assert case["open"] == 0 and case["verified"] == 1 and case["total"] == 2 and not case["next_id"]
    assert read(act).all("opportunity") == [lead]


def test_case_link_is_artist_scoped_and_legacy_rows_survive(act):
    import sqlite3
    from mimh.act import new_act
    other = new_act("second", "Second Artist", "Manager")
    save(other, dict(feed(dict(LEAD, artist=other.slug)), artist=other.slug))
    lead, = read(other).all("opportunity")
    with pytest.raises(ValueError, match="No opportunity"):
        save(act, feed(dict(OPEN, case_name="Echo Room", opportunity=lead["id"])))
    save(act, feed(OPEN))
    old, = read(act).all("commitment")
    del old["case_name"], old["opportunity"]
    with sqlite3.connect(act.root / "manager.sqlite3") as db:
        db.execute("UPDATE journal SET body=? WHERE rid=?", (json.dumps(old), old["id"]))
    view = board(read(act), TODAY)
    assert view["cases"] == [] and view["commitments"][0]["case_name"] == ""
    save(act, feed(hour=16, health="unavailable"))
    updated, = read(act).all("commitment")
    assert updated["case_name"] == updated["opportunity"] == "" and updated["availability"] == "unavailable"
