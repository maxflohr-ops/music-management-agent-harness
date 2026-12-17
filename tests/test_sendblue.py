"""The Florra line against a fake Sendblue. No network. Every number and ID is fictional."""
import io
import json
import socket
from datetime import datetime, timedelta, timezone
from urllib import error as urlerror

import pytest

from mimh import imessage, sendblue
from mimh.act import Act
from mimh.cli import main
from mimh.store import LocalStore

LINE = "+15550009999"      # the Florra line at Sendblue
DANA = "+15550000001"      # the manager
ARTIST = "+15550000002"    # the artist, allowed to ask
COUSIN = "+15550000003"    # in the group, not allowed to ask
STRANGER = "+15550000004"
GROUP = "grp_7f3a9c21-harbor"
OTHER_GROUP = "grp_0000-family"
SPOTIFY = "https://open.spotify.com/artist/FICTION1"


class FakeSendblue:
    """The few calls the line makes, with a clock, outbound echoes and switchable failures."""

    def __init__(self):
        self.clock = datetime(2026, 12, 16, 20, 0, tzinfo=timezone.utc)
        self.messages, self.sent, self.calls = [], [], []
        self.groups = {GROUP: [ARTIST, COUSIN, DANA, LINE], OTHER_GROUP: [ARTIST, STRANGER, LINE]}
        self.fail = None          # an exception the next send raises
        self.fail_after = False   # raise only after recording the send (an answer lost on the way back)
        self.replies = {}         # Idempotency-Key -> the answer it got. A repeat key replays it, sends nothing

    def tick(self, seconds=5):
        self.clock += timedelta(seconds=seconds)
        return self.clock

    def _record(self, sender, text, group="", outbound=False, to=""):
        n = len(self.messages) + 1
        self.messages.append({"message_handle": f"h{n:04d}", "content": text, "is_outbound": outbound,
                              "from_number": LINE if outbound else sender, "number": to or sender,
                              "group_id": group, "sendblue_number": LINE, "status": "SENT" if outbound else "RECEIVED",
                              "date_created": self.tick().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                              "group_display_name": "Harbor Lights x florra" if group == GROUP else None,
                              "participants": self.groups.get(group, []) if group else [sender]})
        return self.messages[-1]

    def add(self, sender, text, group=GROUP):
        return self._record(sender, text, group or "")

    def list_messages(self, **q):
        self.calls.append(("list", q))
        rows = self.messages
        if q.get("is_outbound") in ("true", "false"):
            rows = [m for m in rows if m["is_outbound"] == (q["is_outbound"] == "true")]
        if q.get("created_at_gte"):
            since = sendblue._parse(q["created_at_gte"])
            rows = [m for m in rows if sendblue._parse(m["date_created"]) >= since]
        if q.get("group_id"):
            rows = [m for m in rows if m["group_id"] == q["group_id"]]
        if q.get("number"):
            rows = [m for m in rows if q["number"] in (m["number"], m["from_number"]) and not m["group_id"]]
        rows = sorted(rows, key=lambda m: m["date_created"], reverse=q.get("order_direction") == "desc")
        off, lim = int(q.get("offset", 0)), int(q.get("limit", 100))
        page = rows[off:off + lim]
        return {"data": [dict(m) for m in page], "status": "OK",
                "pagination": {"hasMore": off + lim < len(rows), "limit": lim, "offset": off, "total": len(rows)}}

    def _send(self, kind, target, from_number, content, idem):
        assert from_number == LINE
        if idem and idem in self.replies:
            return dict(self.replies[idem])
        if self.fail and not self.fail_after:
            exc, self.fail = self.fail, None
            raise exc
        self.sent.append((kind, target, content, idem))
        self._record(LINE, content, target if kind == "group" else "", outbound=True,
                     to=target if kind == "dm" else "")
        res = {"status": "QUEUED", "message_handle": f"out{len(self.sent)}"}
        if idem:
            self.replies[idem] = res   # Sendblue took it, even if the answer below never arrives
        if self.fail:
            exc, self.fail, self.fail_after = self.fail, None, False
            raise exc
        return dict(res)

    def send_group_message(self, group_id, from_number, content, idem=""):
        return self._send("group", group_id, from_number, content, idem)

    def send_message(self, number, from_number, content, idem=""):
        return self._send("dm", number, from_number, content, idem)

    def get_group(self, group_id):
        if group_id not in self.groups:
            raise sendblue.SendblueError("Sendblue refused it (404: group not found)", 404)
        return {"group_id": group_id, "participants": [{"number": n} for n in self.groups[group_id]]}


@pytest.fixture
def sb(monkeypatch):
    fake = FakeSendblue()
    monkeypatch.setattr(sendblue, "CLIENT", lambda: fake)
    monkeypatch.setattr(sendblue, "_now_utc", lambda: fake.clock)
    monkeypatch.setattr(imessage, "_now", lambda: fake.clock.astimezone().strftime("%Y-%m-%d %H:%M"))
    return fake


def _setup(act, sb, **kw):
    sb.add(ARTIST, "florra this old message came before setup")
    opts = dict(line=LINE, group=GROUP, allow=[ARTIST], approve_from=[DANA], send=True)
    opts.update(kw)
    sendblue.setup(act, **opts)
    return Act.load(act.slug, base=act.root.parent)


def _to(sb, kind, target):
    return [c for k, t, c, _ in sb.sent if k == kind and t == target]


def _code(sb):
    note = _to(sb, "dm", DANA)[-1]
    return note.split(" · ")[1].split("\n")[0]


def test_setup_saves_settings_and_ignores_history(act, sb):
    a = _setup(act, sb)
    cfg = a.sources["sendblue"]
    assert cfg["line"] == LINE and cfg["groups"] == [GROUP] and cfg["allow"] == [ARTIST]
    assert cfg["approve_from"] == [DANA] and cfg["send"] is True and "Florra line" in a.channels
    raw = json.loads((a.root / "act.json").read_text())
    assert raw["rules"]["personal_notes"] == ["congrats on the new apartment"]   # other keys kept
    assert not [k for k in raw["sources"]["sendblue"] if "key" in k or "secret" in k]   # keys never in the file
    res = sendblue.scan(a)
    assert res["requests"] == [] and sb.sent == []


def test_setup_skips_what_the_line_already_holds_even_if_sendblue_runs_ahead(act, sb):
    early = sb.add(ARTIST, "florra update my spotify link to https://open.spotify.com/artist/EARLY")
    early["date_created"] = (sb.clock + timedelta(seconds=40)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    sendblue.setup(act, line=LINE, group=GROUP, allow=[ARTIST], approve_from=[DANA], send=True)
    a = Act.load(act.slug, base=act.root.parent)
    sb.tick(60)
    assert sendblue.scan(a)["requests"] == [] and sb.sent == []


def test_setup_refuses_unsafe_settings(act, sb):
    with pytest.raises(ValueError, match="doesn't know that group"):
        sendblue.setup(act, line=LINE, group="grp_unknown", allow=[ARTIST], approve_from=[DANA])
    with pytest.raises(ValueError, match="isn't in that group"):
        sendblue.setup(act, line=LINE, group=GROUP, allow=[STRANGER], approve_from=[DANA])
    with pytest.raises(ValueError, match="approve-from"):
        sendblue.setup(act, line=LINE, group=GROUP, allow=[ARTIST])
    with pytest.raises(ValueError, match="can't also be"):
        sendblue.setup(act, line=LINE, group=GROUP, allow=[ARTIST, DANA], approve_from=[DANA])
    with pytest.raises(ValueError, match="only the artist"):
        sendblue.setup(act, line=LINE, dm=ARTIST, approve_from=[DANA], approve_in_chat=True)
    with pytest.raises(ValueError, match="line's number"):
        sendblue.setup(act, line="", group=GROUP, allow=[ARTIST], approve_from=[DANA])
    assert "sendblue" not in (Act.load(act.slug, base=act.root.parent).sources or {})   # nothing saved


def test_link_request_waits_for_your_yes_then_updates_and_replies(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, f"Florra, update my spotify link to {SPOTIFY}")
    res = sendblue.scan(a)
    assert [r["status"] for r in res["requests"]] == ["waiting"]
    code = _code(sb)
    assert f"Spotify link → {SPOTIFY} (new)" in _to(sb, "dm", DANA)[-1]
    assert _to(sb, "group", GROUP) == []                                  # the artist sees nothing yet
    assert Act.load(a.slug, base=a.root.parent).links == []              # nothing changes before the yes
    assert [r["id"] for r in LocalStore(a.home, a).approvals()] == [code]

    sb.add(DANA, f"yes {code}", group="")                                 # you, texting the line
    res = sendblue.scan(a)
    assert [(r["status"], r["via"]) for r in res["answers"]] == [("sent", "text")]
    assert Act.load(a.slug, base=a.root.parent).links == [{"label": "Spotify", "url": SPOTIFY}]
    reply = f"Saved your new Spotify link: {SPOTIFY} — Florra"
    assert _to(sb, "group", GROUP) == [reply]
    assert [i for k, t, c, i in sb.sent if c == reply] == [f"mimh-harbor-lights-{code}-reply"]
    row = next(r for r in LocalStore(a.home, a).approvals(None) if r["id"] == code)
    assert row["status"] == "approved" and row["decided_by"] == "Dana Reyes"

    # Replays, repeated answers and the line's own echoes never send twice.
    sb.add(DANA, f"yes {code}", group="")
    sendblue.scan(a)
    sendblue.scan(a)
    assert _to(sb, "group", GROUP) == [reply]


def test_no_drops_the_request(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, "florra change my merch link to https://shop.harbor.example/new")
    sendblue.scan(a)
    code = _code(sb)
    sb.add(DANA, f"no {code}", group="")
    assert sendblue.scan(a)["answers"][0]["status"] == "declined"
    assert _to(sb, "group", GROUP) == [] and Act.load(a.slug, base=a.root.parent).links == []


def test_only_listed_members_with_the_trigger_count(act, sb):
    a = _setup(act, sb)
    sb.add(COUSIN, "florra update my spotify link to https://open.spotify.com/artist/X")
    sb.add(ARTIST, "update my spotify link to https://open.spotify.com/artist/Y")   # no trigger
    sb.add(ARTIST, "florraflorra update https://open.spotify.com/artist/Z")
    sb.add(ARTIST, "florra")                                                         # nothing asked
    sb.add(ARTIST, "florra add https://open.spotify.com/artist/W", group=OTHER_GROUP)  # another group
    sb.add(STRANGER, "florra add https://open.spotify.com/artist/V", group="")        # a stranger texting the line
    sb.add(ARTIST, "florra add https://open.spotify.com/artist/U", group="")          # artist's DM isn't listed
    res = sendblue.scan(a)
    assert res["requests"] == [] and res["ignored"] == 7 and sb.sent == []


def test_only_you_can_say_yes_and_only_where_you_chose(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, "florra add my website link https://harbor.example")
    sendblue.scan(a)
    code = _code(sb)
    sb.add(ARTIST, f"yes {code}")                     # the artist can't approve
    sb.add(COUSIN, f"yes {code}", group="")
    sb.add(DANA, f"yes {code}")                       # in the group, without approve_in_chat
    sb.add(DANA, f"sure, yes {code}", group="")       # not exactly yes CODE
    assert sendblue.scan(a)["answers"] == []
    assert sendblue.status(a)[0]["status"] == "waiting" and _to(sb, "group", GROUP) == []


def test_approve_right_in_the_group(act, sb):
    a = _setup(act, sb, approve_in_chat=True)
    sb.add(ARTIST, "florra update my spotify link to https://open.spotify.com/artist/FICTION2")
    res = sendblue.scan(a)
    code = res["requests"][0]["code"]
    card = _to(sb, "group", GROUP)
    assert card == [f"Got it · {code}\nChange: Spotify link → https://open.spotify.com/artist/FICTION2 (new)\n"
                    f"Reply once approved: “Saved your new Spotify link: "
                    f"https://open.spotify.com/artist/FICTION2 — Florra”\n"
                    f"Dana: text “yes {code}” to do it, or “no {code}”."]
    assert sb.sent[0][3] == f"mimh-harbor-lights-{code}-card"
    sb.add(ARTIST, f"yes {code}")                    # the artist can't approve, even in the group
    assert sendblue.scan(a)["answers"] == []         # and the card's own outbound echo approves nothing
    sb.add(DANA, f"yes {code}")
    res = sendblue.scan(a)
    assert res["answers"][0]["status"] == "sent" and res["answers"][0]["via"] == "chat"
    assert _to(sb, "group", GROUP)[-1] == "Saved your new Spotify link: https://open.spotify.com/artist/FICTION2 — Florra"
    assert _to(sb, "dm", DANA)[-1].startswith(f"Done: {code} sent")


def test_in_chat_answers_count_only_in_their_own_group(act, sb):
    a = _setup(act, sb, approve_in_chat=True)
    sb.add(ARTIST, "florra add my website link https://harbor.example")
    code = sendblue.scan(a)["requests"][0]["code"]
    sb.add(DANA, f"yes {code}", group=OTHER_GROUP)
    sendblue.scan(a)
    assert sendblue.status(a)[0]["status"] == "waiting"
    sb.add(DANA, f"yes {code}", group="")            # your own thread with the line still works
    assert sendblue.scan(a)["answers"][0]["via"] == "text"


def test_one_to_one_thread_with_the_line(act, sb):
    sb.add(ARTIST, "florra before setup", group="")
    sendblue.setup(act, line=LINE, dm=ARTIST, approve_from=[DANA], send=True)
    a = Act.load(act.slug, base=act.root.parent)
    assert a.sources["sendblue"]["dms"] == [ARTIST] and a.sources["sendblue"]["allow"] == [ARTIST]
    sb.add(ARTIST, "florra new tickets link https://www.bandsintown.com/a/0000", group="")
    sendblue.scan(a)
    code = _code(sb)
    assert _to(sb, "dm", ARTIST) == []
    sb.add(DANA, f"yes {code}", group="")
    assert sendblue.scan(a)["answers"][0]["status"] == "sent"
    assert _to(sb, "dm", ARTIST) == ["Saved your new Tickets link: https://www.bandsintown.com/a/0000 — Florra"]


def test_plain_requests_are_passed_to_you(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, "florra can we move the release to friday?")
    res = sendblue.scan(a)
    assert res["requests"][0]["kind"] == "note"
    assert "Got it. I passed this to Dana. — Florra" in _to(sb, "dm", DANA)[-1]


def test_stale_link_is_refused_and_nothing_sends(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    sendblue.scan(a)
    code = _code(sb)
    raw = json.loads((a.root / "act.json").read_text())
    raw["links"] = [{"label": "Spotify", "url": "https://open.spotify.com/artist/CHANGED"}]
    (a.root / "act.json").write_text(json.dumps(raw))
    sb.add(DANA, f"yes {code}", group="")
    res = sendblue.scan(a)
    assert res["answers"] == [] and "changed since this request" in res["problems"][0]
    assert _to(sb, "group", GROUP) == []
    assert Act.load(a.slug, base=a.root.parent).links[0]["url"].endswith("CHANGED")


def test_sending_off_writes_a_handoff(act, sb):
    a = _setup(act, sb, send=False)
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    code = sendblue.scan(a)["requests"][0]["code"]
    assert sb.sent == []                               # no notes either while sending is off
    r = sendblue.answer(a, code, "yes")
    assert r["status"] == "handoff" and sb.sent == []
    assert json.loads(open(r["handoff"]).read())["channel"] == "Florra line"


def test_a_refused_send_can_be_retried_once(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    sendblue.scan(a)
    code = _code(sb)
    sb.fail = sendblue.SendblueError("Sendblue refused it (400: invalid number)", 400)
    r = sendblue.answer(a, code, "yes")
    assert r["status"] == "send_failed" and _to(sb, "group", GROUP) == []
    assert f"sendblue send {code}" in _to(sb, "dm", DANA)[-1]
    assert sendblue.send(a, code)["status"] == "sent"
    with pytest.raises(ValueError, match="not waiting to send"):
        sendblue.send(a, code)
    assert len(_to(sb, "group", GROUP)) == 1


def test_an_unknown_outcome_waits_then_settles_from_sendblue(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    sendblue.scan(a)
    code = _code(sb)
    sb.fail, sb.fail_after = imessage.OutcomeUnknown("no answer from Sendblue (timed out)"), True
    r = sendblue.answer(a, code, "yes")
    assert r["status"] == "sending" and "can't tell" in _to(sb, "dm", DANA)[-1]
    with pytest.raises(ValueError, match="may already be in the chat"):
        sendblue.send(a, code)
    res = sendblue.scan(a)                                   # Sendblue shows it went out
    assert [x["code"] for x in res["confirmed"]] == [code]
    assert sendblue.status(a)[0]["status"] == "sent" and len(_to(sb, "group", GROUP)) == 1


def test_check_marks_a_lost_send_failed_only_after_it_settles(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    sendblue.scan(a)
    code = _code(sb)
    sb.fail = imessage.OutcomeUnknown("no answer from Sendblue (connection reset)")   # never recorded
    assert sendblue.answer(a, code, "yes")["status"] == "sending"
    r = sendblue.check(a, code)
    assert r["status"] == "sending" and "Too soon" in r["note"]
    sb.tick(3600)
    assert sendblue.check(a, code)["status"] == "send_failed"
    assert sendblue.send(a, code)["status"] == "sent" and len(_to(sb, "group", GROUP)) == 1


def test_a_retry_after_a_failed_delivery_uses_a_new_key_and_really_sends(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    sendblue.scan(a)
    code = _code(sb)
    sb.fail, sb.fail_after = imessage.OutcomeUnknown("no answer from Sendblue (timed out)"), True
    sendblue.answer(a, code, "yes")                          # Sendblue took it and kept its answer for the key
    next(m for m in sb.messages if m["is_outbound"] and m["group_id"] == GROUP)["status"] = "ERROR"
    sb.tick(3600)
    assert sendblue.check(a, code)["status"] == "send_failed"
    assert sendblue.send(a, code)["status"] == "sent"
    keys = [k for kind, t, _, k in sb.sent if kind == "group"]
    assert len(keys) == 2 and keys[1] == keys[0] + "-2"      # a replayed key would have sent nothing
    delivered = [m for m in sb.messages if m["is_outbound"] and m["group_id"] == GROUP and m["status"] != "ERROR"]
    assert len(delivered) == 1


def test_two_plain_requests_on_the_line_are_two_requests(act, sb):
    a = _setup(act, sb)
    sb.add(ARTIST, "florra can you call me")
    sb.add(ARTIST, "florra and also book the van for friday")
    res = sendblue.scan(a)
    assert len({r["code"] for r in res["requests"]}) == 2 and len(_to(sb, "dm", DANA)) == 2


def test_many_messages_page_through_and_overlap_never_repeats(act, sb):
    a = _setup(act, sb)
    for i in range(130):
        sb.add(COUSIN, f"chatter {i}")
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    res = sendblue.scan(a)
    assert len(res["requests"]) == 1 and res["ignored"] == 130
    again = sendblue.scan(a)                                 # the overlap window re-reads; nothing repeats
    assert again["requests"] == [] and again["ignored"] == 0
    assert len(LocalStore(a.home, a).approvals()) == 1


def test_groups_shows_ids_names_and_members_never_text(act, sb, capsys):
    sb.add(ARTIST, "secret plans for friday")
    sb.add(STRANGER, "hello", group=OTHER_GROUP)
    rows = sendblue.group_threads(sb, LINE)
    assert [g["id"] for g in rows] == [OTHER_GROUP, GROUP]
    assert rows[1]["name"] == "Harbor Lights x florra" and LINE not in rows[1]["members"]
    assert main(["-a", act.slug, "sendblue", "groups", "--line", LINE]) == 0
    out = capsys.readouterr().out
    assert GROUP in out and "secret plans" not in out


def test_cli_setup_scan_and_status(act, sb, capsys):
    assert main(["-a", act.slug, "sendblue", "setup", "--line", LINE, "--group", GROUP, "--allow", ARTIST,
                 "--approve-from", DANA, "--approve-in-chat", "--send"]) == 0
    assert "Florra line is on for Harbor Lights" in _to(sb, "dm", DANA)[0]
    sb.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    assert main(["-a", act.slug, "sendblue", "scan"]) == 0
    assert main(["-a", act.slug, "sendblue", "status"]) == 0
    out = capsys.readouterr().out
    assert "waiting" in out and "Spotify →" in out
    assert main(["sendblue", "scan"]) == 1   # needs an act


def test_missing_keys_say_how_to_add_them(monkeypatch):
    monkeypatch.delenv("SENDBLUE_API_KEY_ID", raising=False)
    monkeypatch.delenv("SENDBLUE_API_SECRET_KEY", raising=False)
    monkeypatch.setattr(sendblue.sys, "platform", "linux")
    with pytest.raises(PermissionError, match="sendblue login"):
        sendblue.connect()
    monkeypatch.setenv("SENDBLUE_API_KEY_ID", "kid_FICTION")
    monkeypatch.setenv("SENDBLUE_API_SECRET_KEY", "sec_FICTION")
    monkeypatch.setenv("SENDBLUE_API_BASE", "http://api.sendblue.example")
    with pytest.raises(ValueError, match="https"):
        sendblue.connect()


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_the_http_layer_sends_keys_and_idempotency_and_sorts_failures(monkeypatch):
    seen = []

    def ok(req, timeout):
        seen.append(req)
        return _Resp(b'{"status": "QUEUED", "message_handle": "m1"}')

    monkeypatch.setattr(sendblue, "urlopen", ok)
    c = sendblue.Client("kid_FICTION", "sec_FICTION")
    assert c.send_group_message(GROUP, LINE, "hi", idem="mimh-x-c1-reply")["message_handle"] == "m1"
    r = seen[-1]
    assert r.full_url == "https://api.sendblue.co/api/send-group-message" and r.get_method() == "POST"
    assert r.get_header("Sb-api-key-id") == "kid_FICTION" and r.get_header("Sb-api-secret-key") == "sec_FICTION"
    assert r.get_header("Idempotency-key") == "mimh-x-c1-reply"
    assert json.loads(r.data) == {"group_id": GROUP, "from_number": LINE, "content": "hi"}
    c.list_messages(is_outbound="false", limit=5, group_id="")
    assert seen[-1].full_url == "https://api.sendblue.co/api/v2/messages?is_outbound=false&limit=5"

    def http(code):
        def fail(req, timeout):
            raise urlerror.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b'{"error_message": "nope"}'))
        return fail

    monkeypatch.setattr(sendblue, "urlopen", http(504))
    with pytest.raises(imessage.OutcomeUnknown):
        c.send_message(ARTIST, LINE, "hi")
    monkeypatch.setattr(sendblue, "urlopen", http(400))
    with pytest.raises(sendblue.SendblueError, match="400: nope"):
        c.send_message(ARTIST, LINE, "hi")
    monkeypatch.setattr(sendblue, "urlopen", http(401))
    with pytest.raises(sendblue.SendblueError, match="sendblue login"):
        c.list_messages()

    def no_dns(req, timeout):
        raise urlerror.URLError(socket.gaierror(8, "nodename nor servname provided"))

    def reset(req, timeout):
        raise urlerror.URLError(ConnectionResetError(54, "Connection reset by peer"))

    monkeypatch.setattr(sendblue, "urlopen", no_dns)
    with pytest.raises(sendblue.SendblueError) as e:     # never left: safe to call it failed
        c.send_message(ARTIST, LINE, "hi")
    assert not isinstance(e.value, imessage.OutcomeUnknown)
    monkeypatch.setattr(sendblue, "urlopen", reset)
    with pytest.raises(imessage.OutcomeUnknown):
        c.send_message(ARTIST, LINE, "hi")


def test_sendblue_times_parse():
    assert sendblue._parse("2026-12-16T20:00:05.123Z") == datetime(2026, 12, 16, 20, 0, 5, 123000, tzinfo=timezone.utc)
    assert sendblue._parse("2026-12-16T12:00:05-08:00") == datetime(2026, 12, 16, 20, 0, 5, tzinfo=timezone.utc)
    assert sendblue._parse("2026-12-16 20:00:05.123456789+0000").microsecond == 123456
    assert sendblue._parse("yesterday") is None
    assert sendblue._iso(datetime(2026, 12, 16, 20, 0, 5, 123000, tzinfo=timezone.utc)) == "2026-12-16T20:00:05.123Z"
