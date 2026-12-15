"""Offline creative comparisons with fictional profiles, cuts and event counts."""
import json
from datetime import date

import pytest

from mimh.cli import main
from mimh.laboratory import board
from mimh.records import read, record

DAY = date(2025, 8, 20)
HEADER = "artist,experiment,variant,channel,start,date,views,streams,saves,evidence\n"
BLUE = "harbor-lights,opening,Blue,Reels,2025-08-14,2025-08-20,200,4,,link report 04\n"
GOLD = "harbor-lights,opening,Gold,Reels,2025-08-14,2025-08-20,1000,5,0,link report 05\n"


def change(kind, rid, edit=False, **fields):
    return {"kind": kind, "id": rid, "edit": edit, "set": {"evidence": "memo 01", **fields}}


def setup_experiment(act, **changes):
    exp = {"name": "Opening test", "hypothesis": "Motion in frame one might increase response.",
           "owner": "Lee", "due": DAY.isoformat(), "stage": "active", **changes}
    record(act, [change("experiment", "opening", **exp)], today=DAY)


def cut(name, **changes):
    values = {"experiment": "opening", "name": name, "channel": "Reels", "start": "2025-08-14",
              "date": DAY.isoformat(), "views": "200", "streams": "2", "stage": "measured", **changes}
    return change("variant", name.lower(), **values)


def test_lab_cli_import_review_compare_refresh_and_close(act, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("mimh.records.local_day", lambda a: DAY)
    setup_experiment(act)
    entries = [{"variant": "Blue", "hook": "First frame", "exportSha256": "a" * 64,
                "account": "DO-NOT-COPY", "caption": "DO-NOT-COPY", "scheduledDate": "DO-NOT-COPY",
                "publishingEligible": True, "path": "DO-NOT-COPY"},
               {"variant": "Gold", "sha256": "b" * 64}]
    doc = {"artist": "Harbor Lights", "entries": [*entries, entries[0]]}
    source = tmp_path / "queue.json"
    source.write_text(json.dumps(doc))
    before = source.read_bytes()

    def lab(*args):
        assert main(["-a", act.slug, "lab", "--experiment", "opening", *map(str, args)]) == 0
        result = capsys.readouterr()
        assert "DO-NOT-COPY" not in result.out
        return json.loads(result.out)

    preview = lab("--queue", source)
    assert not preview["saved"] and preview["changes"] == 2 and read(act).revision == 1
    assert lab("--queue", source, "--commit")["saved"]
    assert lab("--queue", source, "--commit")["skipped"] == 3
    assert read(act).revision == 3
    exp, = lab()["experiments"]
    assert exp["status"] == "needs results"
    assert all(x["stage"] == "review" and x["rate"] is None for x in exp["variants"])
    results = tmp_path / "results.csv"
    results.write_text(HEADER + BLUE + GOLD + BLUE.replace(",200,", ",0200,"))
    out = lab("--results", results, "--commit")
    assert out["changes"] == 2 and out["skipped"] == 1
    assert lab("--results", results, "--commit")["changes"] == 0
    assert lab("--queue", source, "--commit")["changes"] == 0
    assert source.read_bytes() == before and read(act).revision == 5
    exp, = lab()["experiments"]
    blue, gold = exp["variants"]
    assert exp["leader"] == blue["id"] and blue["rate"] == 20 and gold["rate"] == 5
    assert blue["saves"] == "" and gold["saves"] == "0"
    assert "causation" in exp["recommendation"]
    assert not (act.home / "outbox").exists() and not (act.root / "handoffs").exists()
    stale, = board(read(act), date(2025, 8, 28))
    assert not stale["leader"] and stale["status"] == "refresh"
    record(act, [change("experiment", "opening", True, stage="closed", learning="Test motion again")])
    final, = lab()["experiments"]
    assert not final["leader"] and final["recommendation"] == "Test motion again"
    with pytest.raises(ValueError, match="Reopen"):
        record(act, [change("variant", blue["id"], True, views="201")])


def test_lab_queue_scoping_and_conflict(act, tmp_path, capsys):
    setup_experiment(act)
    path = tmp_path / "review.json"
    cmd = ["-a", act.slug, "lab", "--experiment", "opening", "--queue", str(path), "--commit"]
    confirm = ["--confirm-artist", act.slug]
    cut1 = {"variant": "First", "sha256": "a" * 64}
    path.write_text(json.dumps({"entries": [cut1]}))
    assert main(cmd) == 2
    assert main(cmd + ["--confirm-artist", "other"]) == 2
    for doc in ({"artist": "Other", "entries": [cut1]},
                {"artist": act.slug, "entries": [cut1, dict(cut1, artist="Other")]},
                {"artist": act.slug, "entries": [cut1, dict(cut1, hook="changed")]},
                {"artist": act.slug, "entries": [cut1, dict(cut1, variant="Second")]},
                {"artist": act.slug, "entries": [dict(cut1, sha256="missing")]}):
        path.write_text(json.dumps(doc))
        assert main(cmd + confirm) == 2
    assert read(act).revision == 1
    path.write_text(json.dumps({"entries": [cut1]}))
    assert main(cmd + confirm) == 0
    path.write_text(json.dumps({"entries": [dict(cut1, sha256="b" * 64)]}))
    assert main(cmd + confirm) == 2
    assert "Changed queue entry" in capsys.readouterr().err
    assert read(act).revision == 2


def test_lab_rejects_mixed_or_stale_results(act, tmp_path, capsys):
    setup_experiment(act)
    record(act, [change("variant", name, experiment="opening", name=name) for name in ("blue", "gold")])
    path = tmp_path / "measurements.csv"
    cmd = ["-a", act.slug, "lab", "--experiment", "opening", "--results", str(path), "--commit"]
    for row in (GOLD.replace("harbor-lights", "wrong-profile"), GOLD.replace("opening", "wrong-test"),
                GOLD.replace("Gold", "unlisted"), GOLD.replace("1000", "-2"),
                BLUE.replace("200", "250"), GOLD.replace("2025-08-20", "2025-08-12")):
        path.write_text(HEADER + BLUE + row)
        assert main(cmd) == 2
        assert read(act).revision == 3
    path.write_text(HEADER + BLUE)
    assert main(cmd) == 0
    path.write_text(HEADER + BLUE.replace("2025-08-20", "2025-08-21"))
    assert main(cmd) == 0
    path.write_text(HEADER + BLUE)
    assert main(cmd) == 2
    assert "extend the same window" in capsys.readouterr().err
    assert read(act).revision == 5


@pytest.mark.parametrize(("overrides", "status"), [
    ({"channel": "Shorts"}, "different windows"), ({"start": "2025-08-12"}, "different windows"),
    ({"views": "99"}, "low views"), ({"streams": "2"}, "tie"), ({"stage": "excluded"}, "needs cuts"),
])
def test_lab_suspends_unsupported_lead(act, overrides, status):
    setup_experiment(act)
    record(act, [cut("Blue"), cut("Gold", **overrides)], today=DAY)
    exp, = board(read(act), DAY)
    assert exp["status"] == status and not exp["leader"]


def test_lab_preserves_experiment_and_asset_basis(act):
    setup_experiment(act, metric="follows")
    with pytest.raises(ValueError, match="follows"):
        record(act, [cut("Blue")], today=DAY)
    record(act, [cut("Blue", asset="a" * 64, follows="0"), cut("Gold", follows="3")], today=DAY)
    exp, = board(read(act), DAY)
    assert exp["leader"] == "gold" and "follows" in exp["recommendation"]
    for bad in (change("experiment", "opening", True, metric="saves"),
                change("experiment", "opening", True, minimum="50"),
                change("experiment", "opening", True, stage="closed"),
                change("variant", "blue", True, asset="c" * 64),
                change("variant", "gold", True, hook="Another cut"),
                change("variant", "gold", True, date="2025-08-21"),
                change("variant", "gold", True, views="0")):
        with pytest.raises(ValueError):
            record(act, [bad], today=DAY)
    assert read(act).revision == 3
