"""The florra group chat against a fixture Messages database. Every number and address is fictional."""
import json
import sqlite3

import pytest

from mimh import imessage
from mimh.act import Act
from mimh.cli import main
from mimh.store import LocalStore

GROUP = "iMessage;+;chat100200300400500600"
OTHER_GROUP = "iMessage;+;chat900800700600500400"
SELF_CHAT = "iMessage;-;+15550000001"
DANA = "+15550000001"      # the manager
ARTIST = "+15550000002"    # the artist, allowed to ask
COUSIN = "+15550000003"    # in the group, not allowed to ask


class Messages:
    """A small chat.db with the tables and columns the harness reads."""

    def __init__(self, path):
        self.path = path
        con = sqlite3.connect(path)
        con.executescript("""
            CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
            CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, guid TEXT, style INTEGER, display_name TEXT);
            CREATE TABLE message (ROWID INTEGER PRIMARY KEY, guid TEXT, text TEXT, attributedBody BLOB,
                                  handle_id INTEGER, is_from_me INTEGER, date INTEGER, service TEXT);
            CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
            CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);""")
        for i, h in enumerate((DANA, ARTIST, COUSIN), 1):
            con.execute("INSERT INTO handle VALUES (?, ?)", (i, h))
        con.execute("INSERT INTO chat VALUES (1, ?, 43, 'Harbor Lights x florra')", (GROUP,))
        con.execute("INSERT INTO chat VALUES (2, ?, 45, NULL)", (SELF_CHAT,))
        con.execute("INSERT INTO chat VALUES (3, ?, 43, 'Family')", (OTHER_GROUP,))
        con.execute("INSERT INTO chat VALUES (4, 'iMessage;-;+15550000002', 45, NULL)")
        con.executemany("INSERT INTO chat_handle_join VALUES (?, ?)", [(1, 2), (1, 3), (2, 1), (3, 2), (4, 2)])
        con.commit()
        con.close()
        self.n = 0

    def add(self, chat, sender, text, *, mine=False, attributed=False):
        chats = {GROUP: 1, SELF_CHAT: 2, OTHER_GROUP: 3, "dm": 4}
        handles = {DANA: 1, ARTIST: 2, COUSIN: 3}
        con = sqlite3.connect(self.path)
        rowid = con.execute("SELECT COALESCE(MAX(ROWID), 0) + 1 FROM message").fetchone()[0]
        body = None
        if attributed:
            raw = text.encode()
            body = b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84" \
                   b"\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + \
                   (bytes([len(raw)]) if len(raw) < 0x80 else b"\x81" + bytes([len(raw)])) + raw + b"\x86\x84"
        con.execute("INSERT INTO message VALUES (?, ?, ?, ?, ?, ?, ?, 'iMessage')",
                    (rowid, f"g{rowid}", None if attributed else text, body, handles[sender],
                     1 if mine else 0, 790000000000000000 + rowid))
        con.execute("INSERT INTO chat_message_join VALUES (?, ?)", (chats[chat], rowid))
        con.commit()
        con.close()
        return rowid


@pytest.fixture
def chat(tmp_path):
    return Messages(tmp_path / "chat.db")


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(imessage, "SENDER", lambda chat_id, text: out.append((chat_id, text)))
    return out


def _setup(act, chat, **kw):
    chat.add(GROUP, ARTIST, "florra this old message came before setup")
    opts = dict(group=GROUP, allow=[ARTIST], approve_from=[DANA], send=True, db=str(chat.path))
    opts.update(kw)
    imessage.setup(act, **opts)
    return Act.load(act.slug, base=act.root.parent)


def _code(sent):
    note = sent[-1][1]
    return note.split(" · ")[1].split("\n")[0]


def test_setup_saves_settings_and_ignores_history(act, chat, sent):
    a = _setup(act, chat)
    cfg = a.sources["imessage"]
    assert cfg["groups"] == [GROUP] and cfg["allow"] == [ARTIST] and cfg["approve_chat"] == SELF_CHAT
    assert cfg["send"] is True and "iMessage group" in a.channels
    raw = json.loads((a.root / "act.json").read_text())
    assert raw["rules"]["personal_notes"] == ["congrats on the new apartment"]   # other keys kept
    res = imessage.scan(a)
    assert res["requests"] == [] and sent == []


def test_setup_refuses_unsafe_settings(act, chat):
    with pytest.raises(ValueError, match="at least one person"):
        imessage.setup(act, group=GROUP, allow=[], db=str(chat.path))
    with pytest.raises(ValueError, match="isn't on this Mac"):
        imessage.setup(act, group="iMessage;+;chat000", allow=[ARTIST], db=str(chat.path))
    with pytest.raises(ValueError, match="approve-from"):
        imessage.setup(act, group=GROUP, allow=[ARTIST], send=True, db=str(chat.path))


def test_link_request_waits_for_yes_then_updates_and_replies(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "Florra, update my spotify link to https://open.spotify.com/artist/FICTION1")
    res = imessage.scan(a)
    assert [r["status"] for r in res["requests"]] == ["waiting"]
    code = _code(sent)
    assert sent[-1][0] == SELF_CHAT and "Spotify link → https://open.spotify.com/artist/FICTION1 (new)" in sent[-1][1]
    assert Act.load(a.slug, base=a.root.parent).links == []          # nothing changes before the yes
    assert [r["id"] for r in LocalStore(a.home, a).approvals()] == [code]
    assert not any(c == GROUP for c, _ in sent)

    chat.add(SELF_CHAT, DANA, f"yes {code}")
    res = imessage.scan(a)
    assert [r["status"] for r in res["answers"]] == ["sent"]
    links = Act.load(a.slug, base=a.root.parent).links
    assert links == [{"label": "Spotify", "url": "https://open.spotify.com/artist/FICTION1"}]
    to_group = [t for c, t in sent if c == GROUP]
    assert to_group == ["Saved your new Spotify link: https://open.spotify.com/artist/FICTION1 — Florra"]
    row = next(r for r in LocalStore(a.home, a).approvals(None) if r["id"] == code)
    assert row["status"] == "approved" and row["decided_by"] == "Dana Reyes"

    # Replay and repeated answers never send twice.
    chat.add(SELF_CHAT, DANA, f"yes {code}")
    imessage.scan(a)
    imessage.scan(a)
    assert [t for c, t in sent if c == GROUP] == to_group


def test_no_drops_the_request(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra change my merch link to https://shop.harbor.example/new")
    imessage.scan(a)
    code = _code(sent)
    chat.add(SELF_CHAT, DANA, f"NO {code}")
    res = imessage.scan(a)
    assert res["answers"][0]["status"] == "declined"
    assert Act.load(a.slug, base=a.root.parent).links == []
    assert not any(c == GROUP for c, _ in sent)


def test_only_listed_members_with_the_trigger_count(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, COUSIN, "florra update my spotify link to https://open.spotify.com/artist/X")
    chat.add(GROUP, ARTIST, "update my spotify link to https://open.spotify.com/artist/X")
    chat.add(GROUP, ARTIST, "the florra site looks great")
    chat.add(GROUP, DANA, "florra update spotify to https://open.spotify.com/artist/X", mine=True)
    chat.add(OTHER_GROUP, ARTIST, "florra update my spotify link to https://open.spotify.com/artist/X")
    chat.add("dm", ARTIST, "florra update my spotify link to https://open.spotify.com/artist/X")
    res = imessage.scan(a)
    # Chats that aren't configured are never even read; the rest are counted and skipped.
    assert res["requests"] == [] and res["ignored"] == 4 and sent == []


def test_only_the_manager_can_say_yes(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra update my instagram link to https://instagram.com/harbor.fiction")
    imessage.scan(a)
    code = _code(sent)
    chat.add(GROUP, ARTIST, f"yes {code}")
    chat.add("dm", ARTIST, f"yes {code}")
    chat.add(SELF_CHAT, DANA, f"Text back “yes {code}” to do it")     # an echo of our own note
    res = imessage.scan(a)
    assert res["answers"] == []
    assert imessage.status(a)[0]["status"] == "waiting"
    assert not any(c == GROUP for c, _ in sent)


def test_unsafe_links_become_notes(act, chat, sent):
    a = _setup(act, chat)
    for url in ("http://open.spotify.com/artist/X", "https://user:pw@shop.example/x", "https://localhost/x"):
        chat.add(GROUP, ARTIST, f"florra update my website link to {url}")
    res = imessage.scan(a)
    assert [r["kind"] for r in res["requests"]] == ["note", "note", "note"]
    assert all(r["link"] is None for r in res["requests"])
    assert "only https links" in res["requests"][0]["reply"]


def test_plain_requests_are_passed_to_the_manager(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra can we move friday's call?", attributed=True)
    res = imessage.scan(a)
    req = res["requests"][0]
    assert req["kind"] == "note" and req["request"] == "can we move friday's call?"
    assert req["reply"] == "Got it. I passed this to Dana. — Florra"


def test_every_plain_request_gets_its_own_code_even_with_the_same_reply(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra can you call me")
    chat.add(GROUP, ARTIST, "florra and also book the van for friday")
    res = imessage.scan(a)                                   # two waiting at once: two codes, two notes
    first, second = [r["code"] for r in res["requests"]]
    assert first != second and [r["status"] for r in res["requests"]] == ["waiting", "waiting"]
    assert "book the van" in [t for c, t in sent if c == SELF_CHAT][-1]
    chat.add(SELF_CHAT, DANA, f"yes {first}")
    chat.add(SELF_CHAT, DANA, f"no {second}")
    imessage.scan(a)
    chat.add(GROUP, ARTIST, "florra URGENT the venue cancelled tonight, call me")
    res = imessage.scan(a)                                   # after both were answered: still a new one
    req = res["requests"][0]
    assert req["status"] == "waiting" and req["code"] not in (first, second)
    assert req["request"] == "URGENT the venue cancelled tonight, call me" and _code(sent) == req["code"]
    with imessage._locked(a) as box:                         # the same message read again stays one request
        box.state["watermark"] -= 1
    again = imessage.scan(a)
    assert [r["code"] for r in again["requests"]] == [req["code"]] and _code(sent) == req["code"]
    assert len(LocalStore(a.home, a).approvals()) == 1


def test_a_messages_timeout_is_unknown_never_failed(act, chat, monkeypatch):
    import subprocess
    import sys
    notes, tries = [], []

    def run(cmd, **kw):
        if cmd[3] == GROUP:
            tries.append(cmd[2])
            raise subprocess.TimeoutExpired(cmd, 30)   # Messages got it, osascript gave up waiting
        notes.append(cmd[2])
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(imessage.subprocess, "run", run)
    monkeypatch.setattr(imessage, "SENDER", imessage.osascript_send)
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra can we move friday's call?")
    imessage.scan(a)
    code = notes[-1].split(" · ")[1].split("\n")[0]
    chat.add(SELF_CHAT, DANA, f"yes {code}")
    r = imessage.scan(a)["answers"][0]
    assert r["status"] == "sending" and "within 30 seconds" in r["error"]
    assert "can't tell" in notes[-1] and "imessage send" not in notes[-1]   # never told to send it again
    with pytest.raises(ValueError, match="may already be in the chat.*paste the reply in yourself"):
        imessage.send(a, code)
    assert len(tries) == 1


def test_stale_link_is_refused_and_nothing_sends(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra update my spotify link to https://open.spotify.com/artist/NEW")
    imessage.scan(a)
    code = _code(sent)
    raw = json.loads((a.root / "act.json").read_text())
    raw["links"] = [{"label": "Spotify", "url": "https://open.spotify.com/artist/EDITED"}]
    (a.root / "act.json").write_text(json.dumps(raw))
    chat.add(SELF_CHAT, DANA, f"yes {code}")
    res = imessage.scan(a)
    assert res["answers"] == [] and "changed since this request" in res["problems"][0]
    assert Act.load(a.slug, base=a.root.parent).links[0]["url"].endswith("EDITED")
    assert not any(c == GROUP for c, _ in sent)
    assert next(r for r in LocalStore(a.home, a).approvals(None) if r["id"] == code)["status"] == "pending"


def test_house_rules_block_a_reply(act, chat, sent):
    a = _setup(act, chat)
    raw = json.loads((a.root / "act.json").read_text())
    raw["rules"]["no_tour_copy"] = "tour is on hold"
    (a.root / "act.json").write_text(json.dumps(raw))
    chat.add(GROUP, ARTIST, "florra add my tickets link https://www.bandsintown.com/a/0000")
    res = imessage.scan(a)
    assert res["requests"][0]["status"] == "refused" and "house rules" in res["requests"][0]["reason"]
    assert "No reply was drafted" in sent[-1][1]


def test_sending_off_writes_a_handoff(act, chat, sent):
    a = _setup(act, chat, send=False, approve_from=[])
    chat.add(GROUP, ARTIST, "florra update my youtube link to https://www.youtube.com/@harborfiction")
    res = imessage.scan(a)
    code = res["requests"][0]["code"]
    assert sent == []
    assert main(["-a", a.slug, "imessage", "answer", code, "yes"]) == 0
    req = imessage.status(a)[0]
    assert req["status"] == "handoff" and sent == []
    payload = json.loads(open(req["handoff"]).read())
    assert payload["mode"] == "manual-only" and payload["body"].endswith("— Florra")


def test_failed_send_can_be_retried_once(act, chat, monkeypatch):
    a = _setup(act, chat)
    calls = []

    def flaky(chat_id, text):
        calls.append(chat_id)
        if chat_id == GROUP and calls.count(GROUP) == 1:
            raise OSError("Messages is not running")
    monkeypatch.setattr(imessage, "SENDER", flaky)
    chat.add(GROUP, ARTIST, "florra update my tiktok link to https://www.tiktok.com/@harborfiction")
    code = imessage.scan(a)["requests"][0]["code"]
    chat.add(SELF_CHAT, DANA, f"y {code}")
    assert imessage.scan(a)["answers"][0]["status"] == "send_failed"
    assert imessage.send(a, code)["status"] == "sent"
    with pytest.raises(ValueError, match="sent, not waiting"):
        imessage.send(a, code)
    assert calls.count(GROUP) == 2


def test_interrupted_send_is_never_repeated_blindly(act, chat, sent):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra set my laylo link to https://laylo.com/harborfiction")
    code = imessage.scan(a)["requests"][0]["code"]
    with imessage._locked(a) as box:
        box.requests[code]["status"] = "sending"
    with pytest.raises(ValueError, match="may already be in the chat"):
        imessage.send(a, code)


def test_reads_text_from_attributed_body():
    blob = (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x08NSString\x01\x94\x84\x01+\x05hello\x86")
    assert imessage.attributed_text(blob) == "hello"
    assert imessage.attributed_text(None) is None
    assert imessage.attributed_text(b"no string here") is None


def test_handles_match_across_spellings():
    assert imessage.norm_handle("(555) 000-0002") == "+15550000002"
    assert imessage.norm_handle("p:+1 555 000 0002") == "+15550000002"
    assert imessage.norm_handle("E:Dana@Harbor.Example") == "dana@harbor.example"


def test_cli_status_and_groups(act, chat, sent, capsys):
    a = _setup(act, chat)
    assert main(["-a", a.slug, "imessage", "groups", "--db", str(chat.path)]) == 0
    out = capsys.readouterr().out
    assert GROUP in out and "Harbor Lights x florra" in out and "florra this old message" not in out
    assert main(["-a", a.slug, "imessage", "status"]) == 0
    assert "No group chat requests yet." in capsys.readouterr().out


def test_replacing_a_link_names_the_old_one_and_repeats_queue_once(act, chat, sent):
    raw = json.loads((act.root / "act.json").read_text())
    raw["links"] = [{"label": "Merch", "url": "https://shop.harbor.example/old"}]
    (act.root / "act.json").write_text(json.dumps(raw))
    a = _setup(act, chat)
    ask = "florra swap the merch link to https://shop.harbor.example/winter"
    chat.add(GROUP, ARTIST, ask)
    chat.add(GROUP, ARTIST, ask)
    res = imessage.scan(a)
    assert len({r["code"] for r in res["requests"]}) == 1
    assert len([t for c, t in sent if c == SELF_CHAT]) == 1
    assert res["requests"][0]["reply"] == ("Saved your new Merch link: https://shop.harbor.example/winter "
                                           "(was https://shop.harbor.example/old) — Florra")
    code = res["requests"][0]["code"]
    chat.add(SELF_CHAT, DANA, f"yes {code}")
    imessage.scan(a)
    assert Act.load(a.slug, base=a.root.parent).links == [{"label": "Merch", "url": "https://shop.harbor.example/winter"}]


def test_cli_scan_prints_the_request(act, chat, sent, capsys):
    a = _setup(act, chat)
    chat.add(GROUP, ARTIST, "florra update my soundcloud link to https://soundcloud.com/harborfiction")
    assert main(["-a", a.slug, "imessage", "scan"]) == 0
    out = capsys.readouterr().out
    assert "waiting" in out and "link" in out


def test_one_to_one_thread_with_the_artist(act, chat, sent):
    chat.add("dm", ARTIST, "florra old message before setup")
    imessage.setup(act, dm=ARTIST, approve_from=[DANA], send=True, db=str(chat.path))
    a = Act.load(act.slug, base=act.root.parent)
    dm = "iMessage;-;+15550000002"
    assert a.sources["imessage"]["groups"] == [dm] and a.sources["imessage"]["allow"] == [ARTIST]
    chat.add("dm", ARTIST, "florra update my apple music link to https://music.apple.com/us/artist/fiction/1")
    chat.add(GROUP, ARTIST, "florra this group is not the configured chat now")
    res = imessage.scan(a)
    assert len(res["requests"]) == 1 and sent[-1][1].startswith("Harbor Lights · ")
    code = _code(sent)
    chat.add(SELF_CHAT, DANA, f"yes {code}")
    imessage.scan(a)
    assert [c for c, t in sent if c == dm] == [dm]


def test_threads_that_cannot_be_the_artist_chat(act, chat):
    with pytest.raises(ValueError, match="No single text thread"):
        imessage.setup(act, dm=COUSIN, db=str(chat.path))
    with pytest.raises(ValueError, match="someone you allowed"):
        imessage.setup(act, group=SELF_CHAT, allow=[ARTIST], db=str(chat.path))


def test_setup_by_command_texts_you_once(act, chat, sent):
    chat.add(GROUP, ARTIST, "florra hello")
    assert main(["-a", act.slug, "imessage", "setup", "--dm", ARTIST, "--approve-from", DANA, "--send",
                 "--db", str(chat.path)]) == 0
    assert len(sent) == 1 and sent[0][0] == SELF_CHAT and "florra chat is on for Harbor Lights" in sent[0][1]


DM = "iMessage;-;+15550000002"


def _chat_setup(act, chat):
    chat.add("dm", ARTIST, "florra before setup")
    imessage.setup(act, dm=ARTIST, approve_in_chat=True, send=True, db=str(chat.path))
    return Act.load(act.slug, base=act.root.parent)


def test_approve_right_in_the_chat(act, chat, sent):
    a = _chat_setup(act, chat)
    assert a.sources["imessage"]["approve_in_chat"] is True and a.sources["imessage"]["approve_chat"] == ""
    chat.add("dm", ARTIST, "florra update my spotify link to https://open.spotify.com/artist/FICTION2")
    res = imessage.scan(a)
    code = res["requests"][0]["code"]
    assert sent == [(DM, f"Got it · {code}\nChange: Spotify link → https://open.spotify.com/artist/FICTION2 (new)\n"
                         f"Reply once approved: “Saved your new Spotify link: "
                         f"https://open.spotify.com/artist/FICTION2 — Florra”\n"
                         f"Dana: text “yes {code}” to do it, or “no {code}”.")]
    chat.add("dm", DANA, sent[0][1], mine=True)                 # the card's own echo approves nothing
    chat.add("dm", ARTIST, f"yes {code}")                       # the artist can't approve
    assert imessage.scan(a)["answers"] == [] and len(sent) == 1
    chat.add("dm", DANA, f"yes {code}", mine=True)              # you, from any of your devices
    res = imessage.scan(a)
    assert res["answers"][0]["status"] == "sent" and res["answers"][0]["via"] == "chat"
    assert sent[-1] == (DM, "Saved your new Spotify link: https://open.spotify.com/artist/FICTION2 — Florra")
    assert Act.load(a.slug, base=a.root.parent).links[0]["url"].endswith("FICTION2")


def test_in_chat_answers_count_only_in_their_own_chat(act, chat, sent):
    a = _chat_setup(act, chat)
    chat.add("dm", ARTIST, "florra add my website link https://harbor.example")
    code = imessage.scan(a)["requests"][0]["code"]
    chat.add(GROUP, DANA, f"yes {code}", mine=True)
    chat.add(OTHER_GROUP, DANA, f"yes {code}", mine=True)
    chat.add("dm", DANA, f"sure, yes {code}", mine=True)
    imessage.scan(a)
    assert imessage.status(a)[0]["status"] == "waiting"
    chat.add("dm", DANA, f"no {code}", mine=True)
    assert imessage.scan(a)["answers"][0]["status"] == "declined"
    assert len(sent) == 1 and Act.load(a.slug, base=a.root.parent).links == []


def test_in_chat_blocked_reply_gets_a_holding_line(act, chat, sent):
    a = _chat_setup(act, chat)
    raw = json.loads((a.root / "act.json").read_text())
    raw["rules"]["no_tour_copy"] = "tour is on hold"
    (a.root / "act.json").write_text(json.dumps(raw))
    chat.add("dm", ARTIST, "florra add my tickets link https://www.bandsintown.com/a/0000")
    res = imessage.scan(a)
    assert res["requests"][0]["status"] == "refused"
    assert sent == [(DM, "Got it. Dana will handle this one.")]
