"""Florra's own line: the florra chat in a Mac account signed in to Florra's Apple ID.

The fixture Messages database is Florra's. Its "self" thread is Florra's one-to-one thread with
the manager. Florra's own posts are is_from_me; the manager's texts arrive from their number.
Every number and address is fictional."""
import json

import pytest

from mimh import imessage
from mimh.act import Act
from mimh.cli import main
from mimh.store import LocalStore
from test_imessage import ARTIST, COUSIN, DANA, GROUP, OTHER_GROUP, SELF_CHAT, Messages

MAX_THREAD = SELF_CHAT          # in Florra's account: the one-to-one thread with the manager
DM = "iMessage;-;+15550000002"  # Florra's one-to-one thread with the artist
SPOTIFY = "https://open.spotify.com/artist/FICTION1"


@pytest.fixture
def chat(tmp_path):
    return Messages(tmp_path / "chat.db")


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(imessage, "SENDER", lambda chat_id, text: out.append((chat_id, text)))
    return out


def _line(act, chat, **kw):
    chat.add(GROUP, ARTIST, "florra this came before setup")
    opts = dict(group=GROUP, allow=[ARTIST], approve_from=[DANA], send=True, db=str(chat.path), mode="line")
    opts.update(kw)
    imessage.setup(act, **opts)
    return Act.load(act.slug, base=act.root.parent)


def _code(sent):
    return sent[-1][1].split(" · ")[1].split("\n")[0]


def test_setup_keeps_its_own_settings_and_ignores_history(act, chat, sent):
    a = _line(act, chat)
    cfg = a.sources["florra_line"]
    assert cfg["groups"] == [GROUP] and cfg["approve_chat"] == MAX_THREAD and cfg["approve_from"] == [DANA]
    assert "imessage" not in a.sources and "Florra line" in a.channels
    assert imessage.scan(a, "line")["requests"] == [] and sent == []


def test_setup_refuses_what_the_own_line_cant_do(act, chat):
    with pytest.raises(ValueError, match="approve-from"):
        imessage.setup(act, group=GROUP, allow=[ARTIST], db=str(chat.path), mode="line")
    with pytest.raises(ValueError, match="can't also be"):
        imessage.setup(act, group=GROUP, allow=[ARTIST, DANA], approve_from=[DANA], db=str(chat.path), mode="line")
    with pytest.raises(ValueError, match="only the artist"):
        imessage.setup(act, dm=ARTIST, approve_from=[DANA], approve_in_chat=True, db=str(chat.path), mode="line")
    with pytest.raises(ValueError, match="Text Florra once"):
        imessage.setup(act, group=GROUP, allow=[ARTIST], approve_from=["+15550000099"], db=str(chat.path),
                       mode="line")
    assert "florra_line" not in (Act.load(act.slug, base=act.root.parent).sources or {})


def test_your_text_to_florra_approves_and_florra_replies(act, chat, sent):
    a = _line(act, chat)
    chat.add(GROUP, ARTIST, f"florra update my spotify link to {SPOTIFY}")
    assert [r["status"] for r in imessage.scan(a, "line")["requests"]] == ["waiting"]
    code = _code(sent)
    assert sent[-1][0] == MAX_THREAD and f"Spotify link → {SPOTIFY} (new)" in sent[-1][1]
    assert not any(c == GROUP for c, _ in sent)
    chat.add(MAX_THREAD, DANA, sent[-1][1], mine=True)    # Florra's own note, read back: nothing
    chat.add(MAX_THREAD, DANA, f"yes {code}", mine=True)  # Florra itself never approves
    assert imessage.scan(a, "line")["answers"] == []
    chat.add(MAX_THREAD, DANA, f"yes {code}")              # you, texting Florra
    res = imessage.scan(a, "line")
    assert [(r["status"], r["via"]) for r in res["answers"]] == [("sent", "text")]
    reply = f"Saved your new Spotify link: {SPOTIFY} — Florra"
    assert [t for c, t in sent if c == GROUP] == [reply]
    assert Act.load(a.slug, base=a.root.parent).links == [{"label": "Spotify", "url": SPOTIFY}]
    row = next(r for r in LocalStore(a.home, a).approvals(None) if r["id"] == code)
    assert row["status"] == "approved" and row["decided_by"] == "Dana Reyes"
    chat.add(GROUP, ARTIST, reply)                         # replays never send twice
    chat.add(MAX_THREAD, DANA, f"yes {code}")
    imessage.scan(a, "line")
    assert [t for c, t in sent if c == GROUP] == [reply]


def test_approve_in_the_group_from_your_number_only(act, chat, sent):
    a = _line(act, chat, approve_in_chat=True)
    chat.add(GROUP, ARTIST, "florra add my website link https://harbor.example")
    code = imessage.scan(a, "line")["requests"][0]["code"]
    assert sent[-1][0] == GROUP and sent[-1][1].startswith(f"Got it · {code}")
    chat.add(GROUP, DANA, sent[-1][1], mine=True)          # the card's echo
    chat.add(GROUP, ARTIST, f"yes {code}")                 # the artist can't approve
    chat.add(GROUP, COUSIN, f"yes {code}")
    chat.add(OTHER_GROUP, DANA, f"yes {code}")             # wrong chat
    chat.add(GROUP, DANA, f"sure, yes {code}")             # not exactly yes CODE
    assert imessage.scan(a, "line")["answers"] == []
    chat.add(GROUP, DANA, f"yes {code}")
    res = imessage.scan(a, "line")
    assert res["answers"][0]["status"] == "sent" and res["answers"][0]["via"] == "chat"
    assert [t for c, t in sent if c == GROUP][-1] == "Saved your new Website link: https://harbor.example — Florra"
    assert sent[-1] == (MAX_THREAD, f"Done: {code} sent and the link is updated.")


def test_in_group_answers_need_approve_in_chat(act, chat, sent):
    a = _line(act, chat)
    chat.add(GROUP, ARTIST, "florra add my website link https://harbor.example")
    code = imessage.scan(a, "line")["requests"][0]["code"]
    chat.add(GROUP, DANA, f"yes {code}")
    assert imessage.scan(a, "line")["answers"] == [] and imessage.status(a, "line")[0]["status"] == "waiting"


def test_one_to_one_thread_with_florra(act, chat, sent):
    chat.add("dm", ARTIST, "florra before setup")
    imessage.setup(act, dm=ARTIST, approve_from=[DANA], send=True, db=str(chat.path), mode="line")
    a = Act.load(act.slug, base=act.root.parent)
    assert a.sources["florra_line"]["groups"] == [DM]
    chat.add("dm", ARTIST, "florra new merch link https://shop.harbor.example/drop")
    imessage.scan(a, "line")
    code = _code(sent)
    chat.add(MAX_THREAD, DANA, f"no {code}")
    assert imessage.scan(a, "line")["answers"][0]["status"] == "declined"
    assert not any(c == DM for c, _ in sent)


def test_florras_line_and_your_mac_chat_keep_separate_codes(act, chat, sent, tmp_path):
    a = _line(act, chat)
    mine = Messages(tmp_path / "max-chat.db")
    mine.add(GROUP, ARTIST, "florra before setup")
    imessage.setup(a, group=GROUP, allow=[ARTIST], approve_from=[DANA], send=True, db=str(mine.path))
    a = Act.load(act.slug, base=act.root.parent)
    chat.add(GROUP, ARTIST, f"florra update my spotify link to {SPOTIFY}")
    code = imessage.scan(a, "line")["requests"][0]["code"]
    assert imessage.status(a) == [] and [r["code"] for r in imessage.status(a, "line")] == [code]
    with pytest.raises(KeyError):
        imessage.answer(a, code, "yes")                    # not a code from your own Mac chat
    assert imessage.answer(a, code, "yes", "line")["status"] == "sent"


def test_cli_line_setup_scan_status(act, chat, sent, capsys):
    chat.add(GROUP, ARTIST, "florra before setup")
    assert main(["-a", act.slug, "line", "setup", "--group", GROUP, "--allow", ARTIST, "--approve-from", DANA,
                 "--send", "--db", str(chat.path)]) == 0
    assert sent[0][0] == MAX_THREAD and sent[0][1].startswith("Florra here, on for Harbor Lights")
    chat.add(GROUP, ARTIST, f"florra update my spotify link to {SPOTIFY}")
    assert main(["-a", act.slug, "line", "scan"]) == 0
    assert main(["-a", act.slug, "line", "status"]) == 0
    out = capsys.readouterr().out
    assert "waiting" in out and "Spotify →" in out
    assert json.loads((act.root / "act.json").read_text())["sources"]["florra_line"]["send"] is True


def _signed_in_as(chat, handle):
    import sqlite3
    con = sqlite3.connect(chat.path)
    con.execute("ALTER TABLE chat ADD COLUMN account_login TEXT")
    con.execute("UPDATE chat SET account_login = ?", (handle,))
    con.commit()
    con.close()


def test_refuses_to_run_in_your_own_account(act, chat, sent):
    _signed_in_as(chat, "P:" + DANA)                       # this Messages is yours, not Florra's
    with pytest.raises(PermissionError, match="signed in as you"):
        imessage.setup(act, group=GROUP, allow=[ARTIST], approve_from=[DANA], send=True, db=str(chat.path),
                       mode="line")
    imessage.setup(act, group=GROUP, allow=[ARTIST], approve_from=[DANA], send=True, db=str(chat.path))
    assert imessage.scan(Act.load(act.slug, base=act.root.parent))["started"] is False   # your own chat still works


def test_runs_when_signed_in_as_florra(act, chat, sent):
    _signed_in_as(chat, "E:florra@florra.example")
    a = _line(act, chat)
    chat.add(GROUP, ARTIST, f"florra update my spotify link to {SPOTIFY}")
    assert [r["status"] for r in imessage.scan(a, "line")["requests"]] == ["waiting"]


def test_a_started_line_stops_if_moved_to_your_account(act, chat, sent):
    a = _line(act, chat)
    _signed_in_as(chat, "e:dana@harbormgmt.example")
    raw = json.loads((a.root / "act.json").read_text())
    raw["sources"]["florra_line"]["approve_from"] = [DANA, "dana@harbormgmt.example"]
    (a.root / "act.json").write_text(json.dumps(raw))
    with pytest.raises(PermissionError, match="signed in as you"):
        imessage.scan(Act.load(a.slug, base=a.root.parent), "line")


def test_group_auto_finds_the_one_group_with_the_artist(act, chat, sent):
    a = _line(act, chat, group="auto", allow=[ARTIST, COUSIN])      # only GROUP has both of them
    assert a.sources["florra_line"]["groups"] == [GROUP]


def test_group_auto_refuses_none_or_several(act, chat):
    with pytest.raises(ValueError, match="More than one group"):    # the artist is in two groups
        imessage.setup(act, group="auto", allow=[ARTIST], approve_from=[DANA], db=str(chat.path), mode="line")
    with pytest.raises(ValueError, match="No group chat with"):
        imessage.setup(act, group="auto", allow=["+15550000077"], approve_from=[DANA], db=str(chat.path),
                       mode="line")
    assert "florra_line" not in (Act.load(act.slug, base=act.root.parent).sources or {})
