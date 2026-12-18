"""Hardening of the Research Brain reader and research handoffs (mimh/research.py).

Links planted in a relay folder, access and existence oracles, FIFOs and sockets in a Brain, unbounded
reads, check-then-read races, copies that drift from the Brain, front matter comments, plural stems,
image embeds, label spelling, the control room's manager-only count and CLI hints. Everything is
fictional (the eval fixture: Dana manager and research, Sam research, Lee coworker) and lives in a
fresh temporary folder. No network."""
import datetime as dt
import errno
import json
import os
import socket
import threading
import time
import tracemalloc
from pathlib import Path

import pytest

from mimh import research as R, suite as S
from mimh.cli import main

TODAY = dt.date(2026, 12, 17)


@pytest.fixture
def fx(tmp_path):
    f = R.eval_fixture(tmp_path)   # brain: open.md everyone, team.md research, private.md manager, unsourced.md
    f["tmp"] = tmp_path
    return f


def tree(folder: Path) -> list:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")) if folder.exists() else []


def meta(fx, rel: str) -> dict:
    return R.parse_note(rel, (fx["brain"] / rel).read_bytes()).meta()


def fake(path: str, access=("everyone",), sha="0" * 64) -> dict:
    return {"path": path, "sha256": sha, "title": "x", "sources": [], "source_date": "", "retrieved": "",
            "access": list(access)}


def handmade(fx, pid, entries, *, to="Lee", by="Lee", copies=None, card_to=None, manifest=None) -> dict:
    """A pack written by hand (as a careless or hostile sender could), and its card."""
    folder = fx["relay"] / "packs" / pid
    folder.mkdir(parents=True)
    for rel, data in (copies or {}).items():
        p = folder / "notes" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    body = json.dumps(manifest if manifest is not None else
                      {"v": 1, "id": pid, "by": by, "to": to, "notes": entries}).encode()
    (folder / "manifest.json").write_bytes(body)
    return {"v": 1, "id": pid, "kind": "research_handoff", "status": "queued", "title": "t", "owner": by,
            "from": by, "to": card_to or to, "payload": {"path": f"packs/{pid}/manifest.json", "sha256": S.digest(body)}}


def in_thread(fn, timeout=15):
    """Run fn in a thread; fail (instead of hanging the suite) if it doesn't come back."""
    out = {}

    def go():
        try:
            out["value"] = fn()
        except BaseException as exc:                                   # noqa: BLE001
            out["error"] = exc
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), "hung"
    if "error" in out:
        raise out["error"]
    return out.get("value")


# ---------------------------------------------------------------- 1. pack never writes through a link


def test_pack_refuses_a_planted_packs_link_and_writes_nothing(fx):
    outside = fx["tmp"] / "outside-public"
    outside.mkdir()
    (fx["relay"] / "packs").symlink_to(outside)
    with pytest.raises(ValueError, match="packs/ .* link or not a folder: not followed"):
        R.pack(fx["brain"], "leak-1", ["team.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True, acts=fx["acts"])
    assert tree(outside) == [] and tree(fx["relay"] / "inbox") == []


def test_pack_refuses_a_planted_pack_folder_link(fx):
    outside = fx["tmp"] / "outside"
    outside.mkdir()
    (fx["relay"] / "packs").mkdir()
    (fx["relay"] / "packs" / "leak-2").symlink_to(outside)
    (fx["relay"] / "packs" / "leak-3").symlink_to(fx["tmp"] / "nowhere")           # dangling
    for name in ("leak-2", "leak-3"):
        with pytest.raises(ValueError, match="already exists"):
            R.pack(fx["brain"], name, ["open.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True, acts=fx["acts"])
    assert tree(outside) == [] and not (fx["tmp"] / "nowhere").exists() and tree(fx["relay"] / "inbox") == []


def test_pack_refuses_a_linked_relay_or_inbox(fx):
    linked = fx["tmp"] / "relay-link"
    linked.symlink_to(fx["relay"])
    with pytest.raises(ValueError, match="python3 -m mimh relay init"):
        R.pack(fx["brain"], "p-001", ["open.md"], to="Sam", by="Dana", relay=linked, acts=fx["acts"])
    other = fx["tmp"] / "other"
    (other / "real-inbox").mkdir(parents=True)
    (other / "inbox").symlink_to(other / "real-inbox")
    with pytest.raises(ValueError, match="has no inbox/ folder, or it is a link"):
        R.pack(fx["brain"], "p-002", ["open.md"], to="Sam", by="Dana", relay=other, acts=fx["acts"])
    assert tree(other / "real-inbox") == [] and tree(fx["relay"] / "inbox") == []


def test_a_link_swapped_in_after_mkdir_is_refused(fx, monkeypatch):
    """The re-check after mkdir: notes/ replaced by a link between mkdir and open is never written through."""
    outside = fx["tmp"] / "outside"
    outside.mkdir()
    real_mkdir = os.mkdir

    def racing_mkdir(name, mode=0o777, *, dir_fd=None):
        real_mkdir(name, mode, dir_fd=dir_fd)
        if name == "notes":
            os.rmdir(name, dir_fd=dir_fd)
            os.symlink(str(outside), name, dir_fd=dir_fd)
    monkeypatch.setattr(R.os, "mkdir", racing_mkdir)
    with pytest.raises(ValueError, match="not followed"):
        R.pack(fx["brain"], "race-1", ["team.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True, acts=fx["acts"])
    monkeypatch.undo()
    assert tree(outside) == [] and tree(fx["relay"] / "inbox") == []          # no card for a broken pack


def test_the_card_is_written_to_a_hidden_temp_file_then_put_in_place(fx, monkeypatch):
    made = []
    real = R._create_at

    def spy(dir_fd, name, data):
        made.append(name)
        return real(dir_fd, name, data)
    monkeypatch.setattr(R, "_create_at", spy)
    R.pack(fx["brain"], "pl-001", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True, acts=fx["acts"])
    card_tmp = made[-1]
    assert card_tmp.startswith(".pl-001.json.") and card_tmp.endswith(".tmp")   # relay skips dotfiles
    assert made[:-1] == ["open.md", "manifest.json"]                         # the card comes last
    assert [p.name for p in (fx["relay"] / "inbox").iterdir()] == ["pl-001.json"]
    card = json.loads((fx["relay"] / "inbox" / "pl-001.json").read_text())
    assert S.validate_card(card) == [] and card["payload"]["path"] == "packs/pl-001/manifest.json"
    # a file system without hard links: the card is still put in place, and still never overwrites
    monkeypatch.setattr(R.os, "link", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, "no links")))
    R.pack(fx["brain"], "pl-002", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], acts=fx["acts"])
    assert sorted(p.name for p in (fx["relay"] / "inbox").iterdir()) == ["pl-001.json", "pl-002.json"]
    (fx["relay"] / "inbox" / "pl-003.json").write_text("{}")
    with pytest.raises(ValueError, match="already exists"):
        R.pack(fx["brain"], "pl-003", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], acts=fx["acts"])
    assert (fx["relay"] / "inbox" / "pl-003.json").read_text() == "{}" and not (fx["relay"] / "packs" / "pl-003").exists()


# ---------------------------------------------------------------- 2. verify never reads through a link


def test_verify_refuses_a_linked_notes_folder(fx):
    elsewhere = fx["tmp"] / "elsewhere-private"
    elsewhere.mkdir()
    secret = b"---\naccess: [everyone]\nsources: [https://example.org/s]\nsource_date: 2026-01-01\n---\nsalary\n"
    (elsewhere / "salary.md").write_bytes(secret)
    m = R.parse_note("salary.md", secret).meta()                 # a manifest that would match the outside file
    card = handmade(fx, "probe", [m])
    (fx["relay"] / "packs" / "probe" / "notes").symlink_to(elsewhere)
    res = R.verify_card(card, fx["relay"], "Lee", acts=fx["acts"])
    assert res["status"] == "failed" and not res["transient"]
    assert res["notes"][0]["reasons"] == ["copy: linked file or folder: not followed"]
    assert "checked_from" not in res["notes"][0]


def test_verify_refuses_a_linked_packs_folder_pack_folder_or_relay(fx):
    R.pack(fx["brain"], "pl-001", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True, acts=fx["acts"])
    card = json.loads((fx["relay"] / "inbox" / "pl-001.json").read_text())
    assert R.verify_card(card, fx["relay"], "Sam", acts=fx["acts"])["status"] == "verified"
    linked_relay = fx["tmp"] / "relay-link"
    linked_relay.symlink_to(fx["relay"])
    assert R.verify_card(card, linked_relay, "Sam", acts=fx["acts"])["problems"] == ["manifest is a link: not followed"]
    moved = fx["tmp"] / "moved-packs"
    (fx["relay"] / "packs").rename(moved)
    (fx["relay"] / "packs").symlink_to(moved)
    res = R.verify_card(card, fx["relay"], "Sam", acts=fx["acts"])
    assert res["status"] == "failed" and not res["transient"] and res["problems"] == ["manifest is a link: not followed"]
    # the folder holding a manifest checked directly may not be a link either
    (fx["tmp"] / "pack-link").symlink_to(moved / "pl-001")
    res = R.verify_manifest(fx["tmp"] / "pack-link" / "manifest.json", "Sam", acts=fx["acts"])
    assert res["status"] == "failed" and res["problems"] == ["manifest is a link: not followed"]
    assert R.verify_manifest(moved / "pl-001" / "manifest.json", "Sam", acts=fx["acts"])["status"] == "verified"


def test_a_link_swapped_in_between_check_and_read_is_never_followed(fx):
    outside = fx["tmp"] / "outside.md"
    outside.write_text("---\naccess: [everyone]\n---\nread through a link\n")
    m = R.parse_note("n.md", outside.read_bytes()).meta()
    card = handmade(fx, "race", [m])
    notes = fx["relay"] / "packs" / "race" / "notes"
    notes.mkdir()
    f, tmp = notes / "n.md", notes / "tmp.md"
    stop = threading.Event()

    def flip():
        while not stop.is_set():
            tmp.write_text("decoy")
            os.replace(tmp, f)
            os.symlink(outside, tmp)
            os.replace(tmp, f)
    t = threading.Thread(target=flip, daemon=True)
    t.start()
    try:
        hits, end = 0, time.time() + 2
        while time.time() < end:
            hits += R.verify_card(card, fx["relay"], "Lee", acts=fx["acts"])["status"].startswith("verified")
    finally:
        stop.set()
        t.join(5)
    assert hits == 0
    os.symlink(outside, notes / "plain.md")
    with pytest.raises(ValueError, match="linked file or folder: not followed"):
        R._read_under(fx["relay"], "packs/race/notes/plain.md")


# ---------------------------------------------------------------- 3. no access or existence oracles


def test_pack_gives_one_answer_for_missing_and_not_yours(fx):
    brain = fx["brain"]
    os.mkfifo(brain / "pipe.md")
    (brain / "linked.md").symlink_to(brain / "team.md")
    with open(brain / "huge.md", "wb") as f:
        f.truncate(R.MAX_NOTE_BYTES + 10)
    answers = set()
    for rel in ("private.md", "no-such.md", "pipe.md", "linked.md", "huge.md", "team.md"):
        with pytest.raises(ValueError) as exc:
            in_thread(lambda: R.pack(brain, "p-001", [rel], to="Lee", by="Lee", relay=fx["relay"], acts=fx["acts"]))
        answers.add(str(exc.value).replace(rel, "NOTE"))
    assert answers == {"NOTE: not found, or not yours to share"}
    # the receiver check names the note: the packer may already read it
    with pytest.raises(ValueError, match="Lee may not read team.md"):
        R.pack(brain, "p-002", ["team.md"], to="Lee", by="Sam", relay=fx["relay"], acts=fx["acts"])


def test_verify_gives_one_answer_for_missing_and_unreadable_brain_notes(fx):
    real_sha = S.digest((fx["brain"] / "private.md").read_bytes())
    entries = [fake("private.md"), fake("no-such.md"), fake("private.md", sha=real_sha), fake("team.md")]
    card = handmade(fx, "guess", entries)
    res = R.verify_card(card, fx["relay"], "Lee", brain=fx["brain"], acts=fx["acts"])
    rows = [{k: v for k, v in r.items() if k not in ("n", "path", "sha256")} for r in res["notes"]]
    assert all(r == rows[0] for r in rows), rows
    assert rows[0]["reasons"] == [R.NOT_READABLE] and "checked_from" not in rows[0]
    assert res["status"] == "failed" and not res["transient"]
    # a manifest that says the note is not Lee's: not named, no hash, no file opened
    res = R.verify_card(handmade(fx, "guess2", [fake("private.md", access=[]), fake("no-such.md", access=["manager"])]),
                        fx["relay"], "Lee", brain=fx["brain"], acts=fx["acts"])
    for r in res["notes"]:
        assert r["path"] == r["title"] == r["sha256"] == "" and r["reasons"] == [R.NOT_READABLE]


def test_a_manager_verifying_a_pack_to_lee_still_fails_a_research_note(fx):
    team = (fx["brain"] / "team.md").read_bytes()
    card = handmade(fx, "to-lee", [meta(fx, "team.md")], to="Lee", by="Sam", copies={"team.md": team})
    res = R.verify_card(card, fx["relay"], "Dana", brain=fx["brain"], acts=fx["acts"])
    assert res["status"] == "failed" and res["notes"][0]["reasons"] == [R.NOT_READABLE]
    assert res["checked_for"] == ["Dana", "Lee"] and res["to"] == "Lee"
    assert R.verify_card(card, fx["relay"], "Lee", acts=fx["acts"])["status"] == "failed"
    # a pack Dana made for Sam: fine for Sam, refused when verified for Lee as the receiver
    R.pack(fx["brain"], "for-sam", ["team.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True, acts=fx["acts"])
    card = json.loads((fx["relay"] / "inbox" / "for-sam.json").read_text())
    assert R.verify_card(card, fx["relay"], "Sam", acts=fx["acts"])["status"] == "verified"
    assert R.verify_card(card, fx["relay"], "Dana", acts=fx["acts"])["status"] == "verified with warnings"
    res = R.verify_card(card, fx["relay"], "Dana", receiver="Lee", acts=fx["acts"])
    assert res["status"] == "failed" and res["checked_for"] == ["Dana", "Sam", "Lee"]
    assert res["notes"][0]["path"] == "team.md"                 # Dana may read it, so it is named for her


def test_a_card_and_its_pack_must_name_the_same_receiver(fx):
    card = handmade(fx, "mixed", [meta(fx, "open.md")], to="Lee", card_to="Sam",
                    copies={"open.md": (fx["brain"] / "open.md").read_bytes()})
    res = R.verify_card(card, fx["relay"], "Sam", acts=fx["acts"])
    assert res["status"] == "failed" and "the card and its pack name different receivers" in res["problems"]


# ---------------------------------------------------------------- 4 and 5. odd files and bounded reads


def test_a_fifo_or_socket_named_md_does_not_hang_the_brain(fx):
    brain = fx["brain"]
    os.mkfifo(brain / "zz.md")
    sock = None
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(brain / "sock.md"))
    except OSError:                                    # a path too long for a socket on this system
        sock = None
    paths = {n.path for n in in_thread(lambda: R.load_brain(brain))}
    assert paths == {"open.md", "team.md", "private.md", "unsourced.md"}
    assert {h["path"] for h in in_thread(lambda: R.ask(brain, "posting", "Dana", acts=fx["acts"]))} == {"open.md", "private.md"}
    assert len(in_thread(lambda: R.index(brain))) == 4
    with pytest.raises(ValueError, match="not a regular file"):
        in_thread(lambda: R.read_note(brain, "zz.md"))
    if sock:
        sock.close()


def test_a_fifo_copy_in_a_pack_does_not_hang_verify(fx):
    card = handmade(fx, "fifo", [meta(fx, "open.md")])
    (fx["relay"] / "packs" / "fifo" / "notes").mkdir()
    os.mkfifo(fx["relay"] / "packs" / "fifo" / "notes" / "open.md")
    res = in_thread(lambda: R.verify_card(card, fx["relay"], "Lee", acts=fx["acts"]))
    assert res["status"] == "failed" and res["notes"][0]["reasons"] == ["copy: not a regular file"]


def test_reads_are_bounded_before_anything_is_loaded(fx):
    big = 200 * 1024 * 1024
    folder = fx["relay"] / "packs" / "big"
    folder.mkdir(parents=True)
    with open(folder / "manifest.json", "wb") as f:
        f.truncate(big)                                                       # sparse: no disk used
    card = {"v": 1, "id": "big", "kind": "research_handoff", "status": "queued", "title": "t", "owner": "Lee",
            "to": "Dana", "payload": {"path": "packs/big/manifest.json", "sha256": "0" * 64}}
    copy_card = handmade(fx, "bigcopy", [fake("open.md")])
    (fx["relay"] / "packs" / "bigcopy" / "notes").mkdir()
    with open(fx["relay"] / "packs" / "bigcopy" / "notes" / "open.md", "wb") as f:
        f.truncate(big)
    with open(fx["tmp"] / "card.json", "wb") as f:
        f.truncate(big)
    tracemalloc.start()
    try:
        res = R.verify_card(card, fx["relay"], "Dana", acts=fx["acts"])
        res2 = R.verify_card(copy_card, fx["relay"], "Lee", acts=fx["acts"])
        with pytest.raises(ValueError, match="file too large"):
            R.verify_path(fx["tmp"] / "card.json", "Dana", acts=fx["acts"])
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert res["status"] == "failed" and res["problems"] == ["manifest: file too large"]
    assert res2["notes"][0]["reasons"] == ["copy: file too large"]
    assert peak < 8 * 1024 * 1024, peak


# ---------------------------------------------------------------- 7. copies against the Brain


def test_a_copy_is_compared_with_the_brains_current_note(fx):
    R.pack(fx["brain"], "pl-001", ["open.md", "team.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True,
           acts=fx["acts"])
    card = json.loads((fx["relay"] / "inbox" / "pl-001.json").read_text())
    check = lambda **kw: R.verify_card(card, fx["relay"], "Sam", acts=fx["acts"], **kw)  # noqa: E731
    assert check(brain=fx["brain"])["status"] == "verified"
    team = fx["brain"] / "team.md"
    team.write_text(team.read_text() + "Edited in the Brain after packing.\n")
    res = check(brain=fx["brain"])
    row = next(r for r in res["notes"] if r["path"] == "team.md")
    assert res["status"] == "verified with warnings" and row["checked_from"] == "copy"
    assert row["status"] == "warning" and row["reasons"] == ["changed in the Brain since packing"]
    assert check()["status"] == "verified"                                  # without a Brain: copies only
    # gone from the Brain, or no longer readable there: one warning, never "changed"
    team.write_text(team.read_text().replace("access: [research]", "access: [manager]"))
    (fx["brain"] / "open.md").rename(fx["tmp"] / "aside.md")
    res = check(brain=fx["brain"])
    assert [r["reasons"] for r in res["notes"]] == [[R.GONE_FROM_BRAIN], [R.GONE_FROM_BRAIN]]
    # a copy that differs from the manifest fails, whatever the Brain says
    copy = fx["relay"] / "packs" / "pl-001" / "notes" / "team.md"
    copy.write_text(copy.read_text() + "tampered\n")
    res = check(brain=fx["brain"])
    assert res["status"] == "failed"
    assert "sha256 does not match (copy)" in next(r for r in res["notes"] if r["path"] == "team.md")["reasons"][0]


def test_a_brain_folder_that_is_missing_is_transient_and_a_linked_one_is_refused(fx):
    R.pack(fx["brain"], "pl-001", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], acts=fx["acts"])
    card = json.loads((fx["relay"] / "inbox" / "pl-001.json").read_text())
    res = R.verify_card(card, fx["relay"], "Sam", brain=fx["tmp"] / "not-mounted", acts=fx["acts"])
    assert res["status"] == "failed" and res["transient"]
    assert res["notes"][0]["reasons"] == ["no copy in the pack, and the Brain folder isn't there yet"]
    (fx["tmp"] / "brain-link").symlink_to(fx["brain"])
    res = R.verify_card(card, fx["relay"], "Sam", brain=fx["tmp"] / "brain-link", acts=fx["acts"])
    assert res["status"] == "failed" and not res["transient"] and "link" in res["notes"][0]["reasons"][0]
    assert R.verify_card(card, fx["relay"], "Sam", brain=fx["brain"], acts=fx["acts"])["status"] == "verified"


# ---------------------------------------------------------------- 8. front matter


def test_front_matter_comments_bom_and_quotes():
    doc = ("\ufeff---\ntitle: Posting windows # the working title\nsources:\n"
           "  - https://example.com/reports/posting-windows#table-2   # section anchor kept\n"
           "source_date: 2026-11-20      # when the source was published\n"
           "retrieved: 2026-12-12        # when someone read it\n"
           "access: [research, agents]   # people, roles, agents or everyone. None means the manager only\n"
           "tags: [\"a, b\", 'c # not a comment', d]  # trailing\n"
           "quote: \"keep # this\"\n"
           "---\nBody\n")
    n = R.parse_note("a.md", doc.encode("utf-8"))
    assert n.title == "Posting windows"
    assert n.sources == ["https://example.com/reports/posting-windows#table-2"]
    assert n.source_date == "2026-11-20" and n.retrieved == "2026-12-12"
    assert n.access == ["research", "agents"] and n.tags == ["a, b", "c # not a comment", "d"]
    assert R.parse_front_matter(doc)[0]["quote"] == "keep # this"
    assert R.flags(n, today=TODAY) == []
    crlf = doc.replace("\n", "\r\n").encode()
    assert R.parse_note("b.md", crlf).access == ["research", "agents"]


# ---------------------------------------------------------------- 9. manifests with the wrong types


@pytest.mark.parametrize("change", [
    {"to": 123}, {"by": None}, {"id": 5}, {"v": True}, {"to": "everyone "}, {"to": "agents"}, {"copied": "yes"},
    {"note": {"path": ["a.md"]}}, {"note": {"sha256": 5}}, {"note": {"title": None}},
    {"note": {"sources": [1]}}, {"note": {"access": "everyone"}}, {"note": {"retrieved": 20261212}},
])
def test_a_manifest_with_the_wrong_types_fails_cleanly(fx, change):
    entry = meta(fx, "open.md")
    m = {"v": 1, "id": "typed", "by": "Dana", "to": "Sam", "notes": [entry]}
    if "note" in change:
        entry.update(change["note"])
    else:
        m.update(change)
    card = handmade(fx, "typed", [], manifest=m, card_to="Sam")
    res = R.verify_card(card, fx["relay"], "Sam", brain=fx["brain"], acts=fx["acts"])
    assert res["status"] == "failed" and res["problems"] and not res["transient"]
    res = R.verify_manifest(fx["relay"] / "packs" / "typed" / "manifest.json", "Sam", acts=fx["acts"])
    assert res["status"] == "failed" and res["problems"]


# ---------------------------------------------------------------- 10 and 11. stems and embeds


def test_plurals_meet_their_singulars():
    for a, b in [("setting", "settings"), ("listing", "listings"), ("speed", "speeds"), ("morning", "mornings"),
                 ("post", "postings"), ("post", "posted"), ("string", "strings")]:
        assert R._stem(a) == R._stem(b), (a, b)
    n = R.Note(path="n.md", sha256="0" * 64, title="Upload setting", body="The upload setting for the phone.",
               sources=["https://example.org/x"], access=["everyone"])
    assert [x.path for _, x in R.rank([n], "settings")] == ["n.md"]


def test_image_embeds_and_existing_attachments_are_not_broken_links(tmp_path):
    brain = tmp_path / "brain"
    (brain / "img").mkdir(parents=True)
    (brain / "img" / "chart.png").write_bytes(b"\x89PNG")
    (brain / "report.pdf").write_bytes(b"%PDF")
    (brain / "other.md").write_text("# Other\n")
    (brain / "a.md").write_text("---\naccess: [everyone]\n---\nSee ![[photo.png]] and ![[img/chart.png|300]], "
                                "[[report.pdf]], [[img/chart.png]], ![[other]] and [[missing note]].\n")
    n = R.read_note(brain, "a.md")
    assert "photo.png" not in n.links and "other" in n.links
    row = next(r for r in R.index(brain) if r["path"] == "a.md")
    assert "1 link(s) to a missing note" in row["flags"]


# ---------------------------------------------------------------- 12. labels and unknown names


def test_labels_are_compared_one_way(fx):
    for bad in ("everyone ", "Everyone", "agents", " Manager"):
        for role in ("to", "by"):
            kw = {"to": "Sam", "by": "Dana", role: bad}
            with pytest.raises(ValueError, match="name one person"):
                R.pack(fx["brain"], "p-001", ["open.md"], relay=fx["relay"], acts=fx["acts"], **kw)
    assert tree(fx["relay"] / "inbox") == []
    (fx["brain"] / "agents.md").write_text("---\ntitle: Agents note\nsources: [https://example.org/z]\n"
                                           "access: [' Agents ']\n---\nPosting cadence.\n")
    (fx["brain"] / "all.md").write_text("---\ntitle: All note\nsources: [https://example.org/y]\n"
                                        "access: [EVERYONE]\n---\nPosting cadence.\n")
    assert {h["path"] for h in R.agent_search(fx["brain"], "posting cadence")} >= {"agents.md", "all.md"}
    R.pack(fx["brain"], "pl-001", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], copy=True, acts=fx["acts"])
    card = json.loads((fx["relay"] / "inbox" / "pl-001.json").read_text())
    assert R.verify_card(card, fx["relay"], " sam", acts=fx["acts"])["warnings"] == []


def test_cli_warns_about_names_not_in_suite_json(fx, monkeypatch, capsys):
    monkeypatch.setenv("MIMH_ACTS", str(fx["acts"]))
    brain = str(fx["brain"])
    assert main(["research", "ask", "posting", "--as", "Nobody", "--brain", brain]) == 0
    err = capsys.readouterr().err
    assert "Nobody isn't in suite.json" in err and "python3 -m mimh setup" in err
    assert main(["research", "ask", "posting", "--as", "Sam", "--brain", brain]) == 0
    assert "isn't in suite.json" not in capsys.readouterr().err
    assert main(["research", "pack", "pl-009", "--notes", "open.md", "--to", "Stranger", "--by", "Dana",
                 "--out", str(fx["relay"]), "--brain", brain]) == 0
    out = capsys.readouterr()
    assert "Stranger isn't in suite.json" in out.err and "Dana isn't" not in out.err
    assert "python3 -m mimh research verify" in out.out
    card = fx["relay"] / "inbox" / "pl-009.json"
    assert main(["research", "verify", str(card), "--as", "Ghost"]) == 2
    assert "Ghost isn't in suite.json" in capsys.readouterr().err


# ---------------------------------------------------------------- 13 and 14. control room and hints


def test_control_status_counts_notes_only_the_manager_can_read(fx):
    S.save_config({"components": {"research_brain": {"path": str(fx["brain"])}},
                   "people": {"Dana": {"roles": ["manager"]}}}, fx["acts"])
    (fx["brain"] / "empty.md").write_text("---\ntitle: No list\n---\nx\n")
    (fx["brain"] / "spaced.md").write_text("---\ntitle: Spaced\naccess: [' Manager']\n---\nx\n")
    (fx["brain"] / "shared.md").write_text("---\ntitle: Shared\naccess: [manager, research]\n---\nx\n")
    st = R.control_status(fx["acts"])
    assert st["brain"] == "set" and st["notes"] == 7
    assert st["manager only"] == 3                        # private.md [manager], empty.md, spaced.md


def test_hints_say_python3_m_mimh_and_stay_one_line(fx):
    out = R.pack(fx["brain"], "pl-001", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], acts=fx["acts"])
    card = json.loads(Path(out["card"]).read_text())
    assert card["next_step"] == "Sam verifies it: python3 -m mimh research verify inbox/pl-001.json --as Sam"
    long_name = "S" * 60
    S.save_config({"people": {long_name: {"roles": ["research"]}, "Dana": {"roles": ["manager"]}}}, fx["acts"])
    out = R.pack(fx["brain"], "p" * 64, ["open.md"], to=long_name, by="Dana", relay=fx["relay"], acts=fx["acts"])
    card = json.loads(Path(out["card"]).read_text())
    assert S.validate_card(card) == [] and card["next_step"].startswith("Verify it: python3 -m mimh research verify")
    with pytest.raises(ValueError, match="python3 -m mimh relay init"):
        R.pack(fx["brain"], "pl-002", ["open.md"], to="Sam", by="Dana", relay=fx["tmp"] / "no-relay", acts=fx["acts"])


def test_the_offline_evals_still_pass():
    checks = R.eval_checks()
    assert checks and all(c["ok"] for c in checks), checks


def test_a_damaged_audit_trail_stops_a_pack_before_anything_is_written(tmp_path):
    fx = R.eval_fixture(tmp_path)
    trail = fx["acts"] / "_suite" / "audit.jsonl"
    trail.parent.mkdir(parents=True, exist_ok=True)
    trail.write_text('{"broken": ')
    with pytest.raises(ValueError):
        R.pack(fx["brain"], "p-after-crash", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], acts=fx["acts"])
    assert not (fx["relay"] / "inbox" / "p-after-crash.json").exists()
    assert not (fx["relay"] / "packs" / "p-after-crash").exists()
