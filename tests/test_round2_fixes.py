"""Second review round: each test is one finding, on made-up data in a temporary folder."""
import json
import os
import sys
from pathlib import Path

import pytest

import mimh.relay  # noqa: F401
import mimh.research  # noqa: F401
from mimh import approvals, control, relay as RL, research as R, setup as O, suite as S
from mimh.store import LocalStore


def _ask(cid, title, created):
    return {"v": 1, "id": cid, "kind": "approval_request", "status": "queued", "title": title, "owner": "Sam",
            "from": "Sam", "to": "Dana", "created": created}


def _relay(acts, tmp_path):
    relay = tmp_path / "relay"
    RL.init(relay)
    S.save_config({"components": {"agent_relay": {"path": str(relay), "status": "in progress"}},
                   "people": {"Dana": {"roles": ["manager"]}, "Sam": {"roles": ["research"]}}}, acts)
    return relay


def test_the_control_room_builds_past_a_deeply_nested_card_and_a_dangling_outbox_link(act, acts, tmp_path):
    relay = _relay(acts, tmp_path)
    (relay / "inbox" / "deep.json").write_text("[" * 60000)
    (relay / "outbox" / "gone.json").symlink_to(tmp_path / "nowhere.json")
    view = control.build_view(acts)
    assert any("deep.json" in json.dumps(b) for b in view["blockers"]) or view["handoffs"]["invalid_inbox"]
    assert "gone.json" not in json.dumps(view["handoffs"]["outbox"])
    control.render_html(view)


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS file names must be valid UTF-8")
def test_a_file_name_that_isnt_utf8_does_not_stop_the_scan(act, acts, tmp_path):
    relay = _relay(acts, tmp_path)
    try:
        with open(os.path.join(os.fsencode(relay / "inbox"), b"bad-\xff.json"), "w") as fh:
            fh.write("{}")
    except OSError:
        pytest.skip("this file system refuses such names")
    (relay / "inbox" / "t-1.json").write_text(json.dumps(
        {"v": 1, "id": "t-1", "kind": "task", "status": "queued", "title": "Get quotes", "owner": "Dana",
         "to": "Dana"}))
    rep = RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_000.0)
    assert [c for c, _ in rep["done"]] == ["t-1"]


def test_an_older_version_that_arrives_later_never_becomes_the_question(act, acts, tmp_path):
    relay = _relay(acts, tmp_path)
    (relay / "inbox" / "ask-1-v2.json").write_text(json.dumps(_ask("ask-1", "Pay $5,000?", "2026-12-17T10:00")))
    (relay / "inbox" / "ask-1.json").write_text(json.dumps(_ask("ask-1", "Pay $500?", "2026-12-17T09:00")))
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_000.0)
    pending = LocalStore(act.home, act).approvals("pending")
    assert [r["call"]["question"] for r in pending] == ["Pay $5,000?"]


def test_a_withdrawn_question_does_not_come_back_when_relay_progress_is_lost(act, acts, tmp_path):
    relay = _relay(acts, tmp_path)
    (relay / "inbox" / "a.json").write_text(json.dumps(_ask("ask-1", "Pay $500?", "2026-12-17T09:00")))
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_000.0)
    (relay / "inbox" / "b.json").write_text(json.dumps(_ask("ask-1", "Pay $5,000?", "2026-12-17T10:00")))
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_100.0)
    st = LocalStore(act.home, act)
    code = st.approvals("pending")[0]["id"]
    st.record_answer(code, "a", by="Dana")                # yes to the $5,000 version
    (S.suite_dir(acts) / S.RELAY_STATE).unlink()          # what the "damaged, move it aside" message asks for
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_200.0)
    questions = [r["call"]["question"] for r in LocalStore(act.home, act).approvals("pending")]
    assert "Pay $500?" not in questions


def test_brain_notes_in_odd_but_legal_places_still_load(tmp_path):
    fx = R.eval_fixture(tmp_path)
    (fx["brain"] / "~drafts").mkdir()
    (fx["brain"] / "~drafts" / "tilde.md").write_text((fx["brain"] / "open.md").read_text())
    names = [n.path for n in R.load_brain(fx["brain"])]
    assert "~drafts/tilde.md" in names
    if sys.platform != "win32":
        (fx["brain"] / "back\\slash.md").write_text((fx["brain"] / "open.md").read_text())
        assert "back\\slash.md" in [n.path for n in R.load_brain(fx["brain"])]


@pytest.mark.parametrize("value", ["~/Dropbox/xoxo-tour/Relay", "~/Music/Sk-Live Sessions/Brain",
                                   "~/Relay/token-store", "dana+tokens@example.com", "XOXO-Club"])
def test_ordinary_values_are_not_mistaken_for_keys(value):
    O.check_answers({"profile": {"slug": "riv", "name": value if "/" not in value else "Riv", "decider": "Dana",
                                 **({} if "/" not in value else {})},
                     **({"components": {"agent_relay": {"path": value}}} if "/" in value else {})})


# Made-up token shapes, assembled at run time so no token-shaped string sits in the source.
FAKE_TOKENS = ["shpat" + "_" + "0" * 32, "sk" + "-" + "x1" * 24, "AI" + "za" + "SyA-" + "x" * 32,
               "dana@example.com," + "sk-" + "ant-api03-" + "FAKE" * 3, "xo" + "xb-" + "1" * 12 + "-abcdef",
               "gh" + "p_" + "x" * 30]


@pytest.mark.parametrize("token", FAKE_TOKENS)
def test_common_token_shapes_are_refused(token):
    with pytest.raises(ValueError):
        O.check_answers({"profile": {"slug": "riv", "name": "Riv", "decider": "Dana", "email": token}})


def test_control_text_drops_text_direction_characters():
    assert "\u202e" not in control._line("evil\u202egnp.json")


def test_a_card_write_error_leaves_no_temp_file(tmp_path, monkeypatch):
    fx = R.eval_fixture(tmp_path)
    real = R._create_at

    def boom(dir_fd, name, data):
        if name.endswith(".tmp"):
            real(dir_fd, name, data[:3])
            raise OSError(28, "No space left on device")
        return real(dir_fd, name, data)

    monkeypatch.setattr(R, "_create_at", boom)
    with pytest.raises(OSError):
        R.pack(fx["brain"], "p-full", ["open.md"], to="Sam", by="Dana", relay=fx["relay"], acts=fx["acts"])
    assert [p.name for p in (fx["relay"] / "inbox").iterdir()] == []


def test_without_hard_links_an_existing_card_is_never_overwritten(tmp_path, monkeypatch):
    fx = R.eval_fixture(tmp_path)
    (fx["relay"] / "inbox" / "p-1.json").write_text("someone else's card")
    real_link = os.link

    def no_links(*a, **kw):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(os, "link", no_links)
    inbox_fd = os.open(fx["relay"] / "inbox", os.O_RDONLY)
    try:
        with pytest.raises(ValueError):
            R._publish_card(inbox_fd, "p-1", b"{}")
    finally:
        os.close(inbox_fd)
        monkeypatch.setattr(os, "link", real_link)
    assert (fx["relay"] / "inbox" / "p-1.json").read_text() == "someone else's card"
    assert sorted(p.name for p in (fx["relay"] / "inbox").iterdir()) == ["p-1.json"]
