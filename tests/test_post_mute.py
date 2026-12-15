"""One fictional, offline journey through the actual manager CLI and generated desk."""
import json
import socket
import time
from datetime import datetime, timedelta, timezone

import pytest

from mimh import Act, Brain
from mimh.cli import main
from mimh.sources import load, read_view
from mimh.store import LocalStore


def test_cross_source_post_mute(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("No network or model calls during a manager review")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(Brain, "think", forbidden)
    monkeypatch.setenv("MIMH_ACTS", str(tmp_path / "acts"))
    monkeypatch.delenv("MIMH_CALLS_DIR", raising=False)
    slug = "quilt-comet"
    now = datetime(2026, 2, 18, 16, tzinfo=timezone.utc)
    monkeypatch.setattr(time, "time", now.timestamp)

    def cli(*args):
        code = main(list(args))
        output = capsys.readouterr()
        assert code == 0 and not output.err, output.err
        return output.out

    cli("act", "new", slug, "--name", "Quilt Comet", "--decider", "Sable Rill")
    act = Act.load(slug)

    def run(*args):
        return cli("-a", slug, *args)

    # Keep the raw roster file outside agent file access. Use both real local CSV
    # readers. The empty second folder produces a saved, explicit failed read.
    profile = act.root / "act.json"
    settings = json.loads(profile.read_text())
    settings["sources"]["spotify_for_artists"]["csv_dir"] = ".mimh/roster"
    profile.write_text(json.dumps(settings))
    folder = act.home / "roster"
    folder.mkdir(parents=True)
    (folder / "week.csv").write_text(
        "Artist slug,Release ID,Streams,Previous streams\n"
        "plum-kestrel,PK-719,887642,997642\n"
        "quilt-comet,QC-318,314,\n"
        "cobalt-wisp,QC-318,774521,114521\n")  # same release code, wrong profile
    pull = ("pull", "--only", "spotify_for_artists", "apple_music_for_artists", "--no-calls")
    run(*pull)
    snapshots = load(act.home)
    assert snapshots["spotify_for_artists"]["ok"]
    unavailable = snapshots["apple_music_for_artists"]
    assert unavailable["ok"] is False and "no CSV files" in unavailable["error"]

    start = now - timedelta(hours=3)

    def row(minutes, source, ref, kind, **fields):
        return {"artist": slug, "at": (start + timedelta(minutes=minutes)).isoformat(),
                "source": source, "ref": ref, "kind": kind, **fields}

    identity = {"thread": "T-19", "platform": "Clipweft", "post": "CW-901", "release_id": "QC-318"}
    report = row(10, "support", "m2", "playback", by="artist", audio="muted", **identity,
                 url="https://clipweft.invalid/post/CW-901", body="PRIVATE-BODY-771")
    events = [
        row(5, "support", "m1", "distributor", thread="T-19", strikes=0, requested="release_id"),
        report,
        row(12, "second-inbox", "m1", "signup", status="sent", link="https://join.invalid/token-511"),
        row(17, "schedule", "ev7", "meeting", response="accepted", title="Introduction"),
    ]
    path = act.root / "post-reports.json"

    def save(rows):
        path.write_text(json.dumps(rows))

    def brief():
        return json.loads(run("brief", "--json"))

    def desk():
        run("desk")
        html = (act.root / "desk.html").read_text()
        data = json.loads(html.split('id="dataset">', 1)[1].split("</script>", 1)[0])
        assert not data["vault"].get("error")
        return data["acts"][0]

    def private_and_quiet():
        store = LocalStore(act.home, act)
        assert store.approvals(None) == []
        assert not any(p.exists() for p in (act.home / "outbox", act.home / "runs", act.root / "handoffs",
                                            act.home / "store/todos.jsonl", act.work / "drafts"))
        assert json.loads(run("book", "deals"))["deals"] == []
        assert json.loads(run("book", "tasks"))["tasks"] == []
        run("artist-update")
        update = (act.root / "artist-update.html").read_text()
        priorities = store.read_view("priorities")
        for marker in ("QC-318", "CW-901", "support/m1", "second-inbox", "schedule/ev7"):
            assert marker not in priorities and marker not in update
        views = [run("brief"), run("brief", "--json"), run("book", "mutes"), update,
                 read_view(act.home, "spotify_for_artists"), priorities,
                 (act.root / "desk.html").read_text(), (act.work / "dashboard.html").read_text(),
                 *(p.read_text() for p in (act.root / "Vault").rglob("*.md"))]
        for marker in ("plum-kestrel", "cobalt-wisp", "PK-719", "887642", "774521",
                       "997642", "114521", "PRIVATE-BODY-771", "join.invalid", "clipweft.invalid"):
            assert all(marker not in text for text in views), marker

    save(events)
    rows = brief()
    assert len([r for r in rows if r.get("card")]) == 1
    decision = rows[0]
    card = decision["card"]
    assert decision["priority"] == 0 and decision["id"] == card["id"]
    assert card["state"] == "open" and card["act"] == slug
    assert card["recommendation"] == "Verify playback on Clipweft post CW-901 using release QC-318."
    assert {r["ref"] for r in card["facts"]} == {"support/m1", "support/m2"}
    sources = card["facts"] + card["context"]
    facts = {r["ref"]: r["fact"] for r in sources}
    assert len(facts) == len(sources) == 5 and all(facts)
    assert "zero strikes in its own system" in facts["support/m1"]
    assert "requested" in facts["support/m1"] and "release ID" in facts["support/m1"]
    assert "muted" in facts["support/m2"] and "supplied release ID QC-318" in facts["support/m2"]
    assert "Signup link sent" in facts["second-inbox/m1"]
    assert "Meeting accepted" in facts["schedule/ev7"]
    assert "314 streams" in facts["spotify_for_artists/week/QC-318"]
    gaps = " ".join(card["missing"]).lower()
    for gap in ("platform confirmation", "conversion", "signed agreement", "previous streams",
                "apple music for artists unavailable"):
        assert gap in gaps
    assert [(r["area"], r["title"]) for r in rows[1:]] == [("Data", "Refresh Apple Music for Artists")]
    assert json.loads(run("brief", "--days", "7", "--json")) == [decision]
    text = run("brief")
    assert all(ref in text for ref in facts) and card["recommendation"] in text
    assert not any(word in text.lower() for word in ("ask for", "request the release id", "resend", "send the signup"))
    table = snapshots["spotify_for_artists"]["tables"]["week"]
    assert table["artist_slug"] == slug and table["rows"] == [["QC-318", 314, None]]
    view = desk()
    assert view["queue"] == rows
    assert [(s["source"], s["status"]) for s in view["sources"]] == [
        ("Spotify for Artists", "current"), ("Apple Music for Artists", "error")]
    private_and_quiet()

    # An earlier incomplete report cannot cause a second request once the artist supplies the ID.
    early = dict(report, ref="m0", at=(start + timedelta(minutes=1)).isoformat())
    del early["release_id"]
    save([early])
    incomplete = brief()[0]["card"]
    assert incomplete["release_id"] is None and "existing thread" in incomplete["recommendation"]
    save([early, *events])
    assert brief() == rows and incomplete["id"] == card["id"]
    save(events)

    # Full re-import, repeated inputs and changed order cannot create more work.
    run(*pull)
    assert brief() == rows
    save(list(reversed(events)) + events)
    assert brief() == rows and desk()["queue"] == rows
    private_and_quiet()

    restored = row(60, "platform", "p9", "playback", by="platform", audio="audible", **identity)
    unrelated = [dict(restored, ref="p1", artist="plum-kestrel"),
                 dict(restored, ref="p2", release_id="PK-719"),
                 dict(restored, ref="p3", post="CW-902"),
                 dict(restored, ref="p4", platform="Loopfirth"),
                 dict(restored, ref="p5", at=start.isoformat()),
                 dict(restored, ref="p6", at=report["at"]),
                 dict(restored, ref="p7", at=(now + timedelta(days=1)).isoformat())]
    save(events + unrelated)
    assert brief() == rows
    # A conflicting copy of a message is a data problem. It cannot resolve the post.
    save(events + [dict(report, audio="audible", at=restored["at"])])
    warning = brief()[0]
    assert warning["area"] == "Data" and "Playback status unknown" in warning["detail"]
    assert "PRIVATE-BODY-771" not in str(warning)
    save([*events, restored, dict(report, ref="m3", release_id="QC-909")])
    contested = brief()[0]["card"]
    assert contested["id"] == card["id"] and contested["state"] == "open"
    assert contested["resolution"] is None and "conflicting release IDs" in " ".join(contested["missing"])
    save([restored, *events, *unrelated, restored])
    for _ in range(2):
        closed, = json.loads(run("book", "mutes"))["mutes"]
        assert closed["id"] == card["id"] and closed["state"] == "resolved"
        assert closed["resolution"]["ref"] == "platform/p9" and closed["recommendation"] is None
        assert brief() == rows[1:] == desk()["queue"]
        assert json.loads(run("brief", "--days", "7", "--json")) == []
        private_and_quiet()

    # The one remaining item tracks a genuine failed import, independently of the post.
    (act.work / "imports/apple/plays.csv").write_text("Song,Plays\nGlass Marigold,12\n")
    run(*pull)
    assert brief() == [] and desk()["queue"] == []
    assert json.loads(run("book", "mutes"))["mutes"] == [closed]
    private_and_quiet()
