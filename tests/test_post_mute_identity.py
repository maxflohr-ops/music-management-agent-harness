"""A restoration report must find its post however the manager typed the platform name."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from mimh import Act
from mimh.cli import main
from mimh.post_mutes import reviews

NOW = datetime(2026, 2, 18, 16, tzinfo=timezone.utc)
MUTE = dict(by="artist", audio="muted", platform="Clipweft", post="CW-901", release_id="QC-318")
RESTORED = dict(by="platform", audio="audible", platform="Clipweft", post="CW-901", release_id="QC-318")


@pytest.fixture
def comet(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MIMH_ACTS", str(tmp_path / "acts"))
    assert main(["act", "new", "quilt-comet", "--name", "Quilt Comet", "--decider", "Sable Rill"]) == 0
    capsys.readouterr()
    return Act.load("quilt-comet")


def cards(act, *reports):
    start = NOW - timedelta(hours=3)
    rows = [{"artist": act.slug, "at": (start + timedelta(minutes=m)).isoformat(), "source": "support",
             "ref": ref, "kind": "playback", **fields} for m, ref, fields in reports]
    (act.root / "post-reports.json").write_text(json.dumps(rows))
    return reviews(act, {}, NOW.timestamp())


def test_restoration_matches_the_platform_whatever_the_casing(comet):
    exact = cards(comet, (10, "m2", MUTE), (60, "m3", RESTORED))
    typed = cards(comet, (10, "m2", MUTE), (60, "m3", dict(RESTORED, platform="clipweft")))
    assert [c["state"] for c in typed] == ["resolved"]
    assert typed[0]["resolution"]["ref"] == "support/m3"
    assert typed[0]["id"] == exact[0]["id"]          # the case keeps its ID
    assert typed[0]["platform"] == "Clipweft"        # shown as the mute report spelled it


def test_post_ids_stay_case_sensitive(comet):
    # Some platforms' post IDs are case-sensitive (YouTube video IDs are), so a report
    # for "cw-901" is a different post and must not close the case for "CW-901".
    [card] = cards(comet, (10, "m2", MUTE), (60, "m3", dict(RESTORED, post="cw-901")))
    assert card["state"] == "open" and card["post"] == "CW-901"


def test_mute_reports_in_mixed_casing_make_one_case(comet):
    [card] = cards(comet, (10, "m2", MUTE), (20, "m4", dict(MUTE, platform="CLIPWEFT")))
    assert card["state"] == "open" and card["platform"] == "Clipweft"


def test_replay_keeps_one_case_and_writes_nothing(comet):
    reports = ((10, "m2", MUTE), (60, "m3", dict(RESTORED, platform="clipweft")))
    first, second = cards(comet, *reports), cards(comet, *reports)
    assert first == second and len(first) == 1
    assert not any(p.exists() for p in (comet.home / "outbox", comet.work / "drafts", comet.root / "handoffs"))


def test_a_restore_for_another_release_does_not_close_the_case(comet):
    [card] = cards(comet, (10, "m2", MUTE), (60, "m3", dict(RESTORED, platform="clipweft", release_id="QC-999")))
    assert card["state"] == "open" and card["release_id"] == "QC-318"
