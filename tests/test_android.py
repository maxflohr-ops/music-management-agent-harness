"""The Android line against a fake phone running SMS Gateway for Android. No network. Every number is fictional."""
import errno
import io
import json
import socket
from datetime import datetime, timedelta, timezone
from urllib import error as urlerror

import pytest

from mimh import android, imessage
from mimh.act import Act
from mimh.cli import main
from mimh.store import LocalStore

LINE = "+15550009999"      # Florra's SIM in the Android phone
DANA = "+15550000001"      # the manager
ARTIST = "+15550000002"    # the artist, allowed to ask
STRANGER = "+15550000004"
SPOTIFY = "https://open.spotify.com/artist/FICTION1"


class FakePhone:
    """The few calls the line makes: an inbox, sent messages with states, a clock and switchable failures."""

    def __init__(self):
        self.clock = datetime(2026, 12, 16, 20, 0, tzinfo=timezone.utc)
        self.inbox_rows, self.sent, self.calls = [], [], []
        self.messages = {}        # the phone's own record of what it was asked to send, by ID
        self.state = "Sent"       # what a new send becomes
        self.fail = None          # an exception the next send raises
        self.fail_after = False   # raise only after the phone took the send (an answer lost on the way back)
        self.hidden = set()       # IDs the phone answers 404 for, as if the request were still on its way
        self.later = {}           # ID -> state the next lookup reports (a queued text that goes out)

    def tick(self, seconds=5):
        self.clock += timedelta(seconds=seconds)
        return self.clock

    def add(self, sender, text, kind="SMS", sim=1, when=None):
        n = len(self.inbox_rows) + 1
        when = when or self.tick()
        self.inbox_rows.append({"id": f"text:{1000 + n}", "type": kind, "sender": sender, "recipient": LINE,
                                "simNumber": sim, "contentPreview": text,
                                "createdAt": when.astimezone(timezone(timedelta(hours=-8))).strftime(
                                    "%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}-08:00"})
        return self.inbox_rows[-1]

    def inbox(self, **q):
        self.calls.append(("inbox", q))
        rows = self.inbox_rows
        if q.get("type"):
            rows = [m for m in rows if m["type"] == q["type"]]
        if q.get("from"):
            since = android._parse(q["from"])
            rows = [m for m in rows if android._parse(m["createdAt"]) >= since]
        rows = sorted(rows, key=lambda m: (android._parse(m["createdAt"]), m["id"]), reverse=True)
        off, lim = int(q.get("offset", 0)), int(q.get("limit", 50))
        return [dict(m) for m in rows[off:off + lim]]

    def send(self, number, text, msg_id="", sim=None):
        if self.fail and not self.fail_after:
            exc, self.fail = self.fail, None
            raise exc
        if msg_id and msg_id in self.messages:
            raise android.GatewayError("The phone refused it (409: Message with the same ID already exists)", 409)
        msg_id = msg_id or f"auto{len(self.sent) + 1}"
        self.sent.append((number, text, msg_id))
        rec = {"id": msg_id, "state": self.state, "deviceId": "PHONE00000000000000001",
               "recipients": [{"phoneNumber": number, "state": self.state,
                               **({"error": "RESULT_ERROR_NO_SERVICE"} if self.state == "Failed" else {})}]}
        self.messages[msg_id] = rec
        if self.fail:
            exc, self.fail, self.fail_after = self.fail, None, False
            raise exc
        return dict(rec)

    def get_message(self, msg_id):
        self.calls.append(("get", msg_id))
        if msg_id not in self.messages or msg_id in self.hidden:
            raise android.GatewayError("The phone refused it (404)", 404)
        if msg_id in self.later:
            self.messages[msg_id]["state"] = self.later.pop(msg_id)
        return dict(self.messages[msg_id])

    def health(self):
        return {"status": "pass", "version": "1.80.1"}


@pytest.fixture
def phone(monkeypatch):
    fake = FakePhone()
    monkeypatch.setattr(android, "CLIENT", lambda: fake)
    monkeypatch.setattr(android, "_now_utc", lambda: fake.clock)
    monkeypatch.setattr(android, "WAIT", 0)
    monkeypatch.setattr(imessage, "_now", lambda: fake.clock.astimezone().strftime("%Y-%m-%d %H:%M"))
    return fake


def _setup(act, phone, **kw):
    phone.add(ARTIST, "florra this old text came before setup")
    opts = dict(line=LINE, dm=[ARTIST], approve_from=[DANA], send=True)
    opts.update(kw)
    android.setup(act, **opts)
    return Act.load(act.slug, base=act.root.parent)


def _to(phone, number):
    return [t for n, t, _ in phone.sent if n == number]


def _code(phone):
    return _to(phone, DANA)[-1].split(" · ")[1].split("\n")[0]


def _ask(act, phone, text=f"florra update my spotify link to {SPOTIFY}"):
    phone.add(ARTIST, text)
    android.scan(act)
    return _code(phone)


def test_setup_saves_settings_and_ignores_history(act, phone):
    a = _setup(act, phone)
    cfg = a.sources["android"]
    assert cfg["line"] == LINE and cfg["dms"] == [ARTIST] and cfg["allow"] == [ARTIST]
    assert cfg["approve_from"] == [DANA] and cfg["send"] is True and "Florra text line" in a.channels
    raw = json.loads((a.root / "act.json").read_text())
    assert raw["rules"]["personal_notes"] == ["congrats on the new apartment"]   # other keys kept
    assert not [k for k in raw["sources"]["android"] if k in ("url", "username", "password")]   # login never in the file
    res = android.scan(a)
    assert res["requests"] == [] and phone.sent == []


def test_setup_refuses_groups_and_unsafe_settings(act, phone):
    with pytest.raises(ValueError, match="one-to-one texts only"):
        android.setup(act, line=LINE, dm=[ARTIST], approve_from=[DANA], group="anything")
    with pytest.raises(ValueError, match="Leave out --approve-in-chat"):
        android.setup(act, line=LINE, dm=[ARTIST], approve_from=[DANA], approve_in_chat=True)
    with pytest.raises(ValueError, match="approve-from"):
        android.setup(act, line=LINE, dm=[ARTIST])
    with pytest.raises(ValueError, match="can't also be"):
        android.setup(act, line=LINE, dm=[ARTIST], approve_from=[ARTIST])
    with pytest.raises(ValueError, match="Florra's own number"):
        android.setup(act, line=ARTIST, dm=[ARTIST], approve_from=[DANA])
    with pytest.raises(ValueError, match="--line"):
        android.setup(act, line="", dm=[ARTIST], approve_from=[DANA])
    with pytest.raises(ValueError, match="--dm"):
        android.setup(act, line=LINE, approve_from=[DANA])
    phone.fail = None
    unreachable = android.GatewayError("Can't reach the phone at http://192.168.1.50:8080 (refused)")
    phone.inbox = lambda **q: (_ for _ in ()).throw(unreachable)
    with pytest.raises(android.GatewayError, match="Can't reach the phone"):
        android.setup(act, line=LINE, dm=[ARTIST], approve_from=[DANA])
    assert "android" not in (Act.load(act.slug, base=act.root.parent).sources or {})   # nothing saved


def test_a_group_written_into_act_json_by_hand_is_refused(act, phone):
    a = _setup(act, phone)
    raw = json.loads((a.root / "act.json").read_text())
    raw["sources"]["android"]["groups"] = ["anything"]
    (a.root / "act.json").write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="separate texts, not a group"):
        android.scan(a)
    assert main(["-a", a.slug, "android", "scan"]) == 2


def test_link_request_waits_for_your_yes_then_updates_and_replies(act, phone):
    a = _setup(act, phone)
    phone.add(ARTIST, f"Florra, update my spotify link to {SPOTIFY}")
    res = android.scan(a)
    assert [r["status"] for r in res["requests"]] == ["waiting"]
    code = _code(phone)
    assert f"Spotify link → {SPOTIFY} (new)" in _to(phone, DANA)[-1]
    assert _to(phone, ARTIST) == []                                       # the artist sees nothing yet
    assert Act.load(a.slug, base=a.root.parent).links == []              # nothing changes before the yes
    assert [r["id"] for r in LocalStore(a.home, a).approvals()] == [code]

    phone.add(DANA, f"Yes {code}")                                        # you, texting Florra
    res = android.scan(a)
    assert [(r["status"], r["via"]) for r in res["answers"]] == [("sent", "text")]
    assert Act.load(a.slug, base=a.root.parent).links == [{"label": "Spotify", "url": SPOTIFY}]
    reply = f"Saved your new Spotify link: {SPOTIFY} — Florra"
    assert _to(phone, ARTIST) == [reply]
    assert [i for n, t, i in phone.sent if t == reply] == [android.gateway_id(a.slug, f"{code}-reply")]
    row = next(r for r in LocalStore(a.home, a).approvals(None) if r["id"] == code)
    assert row["status"] == "approved" and row["decided_by"] == "Dana Reyes"
    assert _to(phone, DANA)[-1].startswith(f"Done: {code} sent")

    # Replays, repeated answers and later passes never send twice.
    phone.add(DANA, f"yes {code}")
    android.scan(a)
    android.scan(a)
    assert _to(phone, ARTIST) == [reply]
    for text in _to(phone, ARTIST) + _to(phone, DANA):
        assert "Claude" not in text and " AI " not in f" {text} "


def test_no_drops_the_request(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone, "florra change my merch link to https://shop.harbor.example/new")
    phone.add(DANA, f"no {code}")
    assert android.scan(a)["answers"][0]["status"] == "declined"
    assert _to(phone, ARTIST) == [] and Act.load(a.slug, base=a.root.parent).links == []


def test_only_the_listed_artist_with_the_trigger_counts(act, phone):
    a = _setup(act, phone)
    phone.add(STRANGER, "florra update my spotify link to https://open.spotify.com/artist/X")
    phone.add(ARTIST, "update my spotify link to https://open.spotify.com/artist/Y")   # no trigger
    phone.add(ARTIST, "florraflorra update https://open.spotify.com/artist/Z")
    phone.add(ARTIST, "florra")                                                         # nothing asked
    phone.add(DANA, "florra update my spotify link to https://open.spotify.com/artist/W")   # you don't make requests
    phone.add(LINE, "florra add https://open.spotify.com/artist/V")                     # Florra's own number
    phone.add("T-Mobile", "florra add https://open.spotify.com/artist/U")               # not a phone number
    res = android.scan(a)
    assert res["requests"] == [] and res["ignored"] == 7 and phone.sent == []


def test_picture_and_group_messages_are_skipped(act, phone):
    a = _setup(act, phone)
    phone.add(ARTIST, "florra add https://open.spotify.com/artist/MMS1", kind="MMS_DOWNLOADED")
    phone.add(ARTIST, "florra add https://open.spotify.com/artist/MMS2", kind="MMS")
    res = android.scan(a)
    assert res["requests"] == [] and phone.sent == []
    assert all(q.get("type") == "SMS" for k, q in phone.calls if k == "inbox")   # the phone is only asked for SMS


def test_only_you_can_say_yes(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone, "florra add my website link https://harbor.example")
    phone.add(ARTIST, f"yes {code}")                 # the artist can't approve
    phone.add(STRANGER, f"yes {code}")
    phone.add(DANA, f"sure, yes {code}")             # not exactly yes CODE
    phone.add(DANA, "yes c00000")                    # no such request
    assert android.scan(a)["answers"] == []
    assert android.status(a)[0]["status"] == "waiting" and _to(phone, ARTIST) == []


def test_another_sim_is_ignored_when_you_pick_one(act, phone):
    a = _setup(act, phone, sim=2)
    phone.add(ARTIST, f"florra update my spotify link to {SPOTIFY}", sim=1)
    assert android.scan(a)["requests"] == []
    phone.add(ARTIST, f"florra update my spotify link to {SPOTIFY}", sim=2)
    assert len(android.scan(a)["requests"]) == 1


def test_plain_requests_are_passed_to_you(act, phone):
    a = _setup(act, phone)
    phone.add(ARTIST, "florra can we move the release to friday?")
    res = android.scan(a)
    assert res["requests"][0]["kind"] == "note"
    assert "Got it. I passed this to Dana. — Florra" in _to(phone, DANA)[-1]


def test_two_plain_requests_are_two_requests(act, phone):
    a = _setup(act, phone)
    phone.add(ARTIST, "florra can you call me")
    phone.add(ARTIST, "florra and also book the van for friday")
    res = android.scan(a)
    assert len({r["code"] for r in res["requests"]}) == 2 and len(_to(phone, DANA)) == 2


def test_stale_link_is_refused_and_nothing_sends(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone)
    raw = json.loads((a.root / "act.json").read_text())
    raw["links"] = [{"label": "Spotify", "url": "https://open.spotify.com/artist/CHANGED"}]
    (a.root / "act.json").write_text(json.dumps(raw))
    phone.add(DANA, f"yes {code}")
    res = android.scan(a)
    assert res["answers"] == [] and "changed since this request" in res["problems"][0]
    assert _to(phone, ARTIST) == []
    assert Act.load(a.slug, base=a.root.parent).links[0]["url"].endswith("CHANGED")


def test_sending_off_writes_a_handoff_and_texts_nobody(act, phone):
    a = _setup(act, phone, send=False)
    phone.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    code = android.scan(a)["requests"][0]["code"]
    assert phone.sent == []                          # no notes either while sending is off
    r = android.answer(a, code, "yes")
    assert r["status"] == "handoff" and phone.sent == []
    assert json.loads(open(r["handoff"]).read())["channel"] == "Florra text line"


def test_a_failed_text_gets_a_new_id_and_goes_out_once(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone)
    phone.state = "Failed"                           # no signal: the phone reports the text failed
    r = android.answer(a, code, "yes")
    phone.state = "Sent"
    assert r["status"] == "send_failed" and "RESULT_ERROR_NO_SERVICE" in r["error"]
    assert f"android send {code}" in _to(phone, DANA)[-1]
    first = android.gateway_id(a.slug, f"{code}-reply")
    assert android.send(a, code)["status"] == "sent"
    ids = [i for n, t, i in phone.sent if n == ARTIST]
    assert ids == [first, android.gateway_id(a.slug, f"{code}-reply", 2)]
    assert [phone.messages[i]["state"] for i in ids] == ["Failed", "Sent"]   # one text actually went out
    with pytest.raises(ValueError, match="not waiting to send"):
        android.send(a, code)


def test_a_refused_send_never_left_and_can_be_retried(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone)
    phone.fail = android.GatewayError("Can't reach the phone at http://192.168.1.50:8080 (refused)")
    assert android.answer(a, code, "yes")["status"] == "send_failed"
    assert _to(phone, ARTIST) == []
    assert android.send(a, code)["status"] == "sent" and len(_to(phone, ARTIST)) == 1


def test_an_unclear_send_waits_then_settles_from_the_phone(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone)
    phone.fail, phone.fail_after = imessage.OutcomeUnknown("no answer from the phone (timed out)"), True
    r = android.answer(a, code, "yes")
    assert r["status"] == "sending" and "can't tell" in _to(phone, DANA)[-1]
    with pytest.raises(ValueError, match="may already be in the chat"):
        android.send(a, code)
    res = android.scan(a)                                    # the phone's record shows it went out
    assert [x["code"] for x in res["confirmed"]] == [code]
    assert android.status(a)[0]["status"] == "sent" and len(_to(phone, ARTIST)) == 1


def test_a_queued_text_stays_open_until_the_phone_reports_it(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone)
    phone.state = "Pending"                                  # queued on the phone, not sent yet
    assert android.answer(a, code, "yes")["status"] == "sending"
    phone.state = "Sent"
    r = android.check(a, code)
    assert r["status"] == "sending" and "queued" in r["note"]
    phone.later[android.gateway_id(a.slug, f"{code}-reply")] = "Delivered"
    assert android.check(a, code)["status"] == "sent"
    assert len(_to(phone, ARTIST)) == 1 and _to(phone, DANA)[-1].startswith(f"Done: {code} sent")


def test_a_queued_text_that_then_fails_is_reported(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone)
    phone.state = "Pending"
    assert android.answer(a, code, "yes")["status"] == "sending"
    phone.later[android.gateway_id(a.slug, f"{code}-reply")] = "Failed"
    res = android.scan(a)
    assert [x["code"] for x in res["failed"]] == [code]
    assert android.status(a)[0]["status"] == "send_failed" and f"android send {code}" in _to(phone, DANA)[-1]


def test_a_lost_send_fails_only_after_it_settles_and_a_late_arrival_never_doubles(act, phone):
    a = _setup(act, phone)
    code = _ask(a, phone)
    first = android.gateway_id(a.slug, f"{code}-reply")
    phone.fail, phone.fail_after = imessage.OutcomeUnknown("no answer from the phone (connection reset)"), True
    phone.hidden.add(first)                                  # the phone took it, but its record isn't showing yet
    assert android.answer(a, code, "yes")["status"] == "sending"
    r = android.check(a, code)
    assert r["status"] == "sending" and "Too soon" in r["note"]
    phone.tick(600)
    assert android.check(a, code)["status"] == "send_failed"
    phone.hidden.clear()                                     # the first try turns up after all
    assert android.send(a, code)["status"] == "sent"         # the phone refuses the repeat ID: no second text
    assert [i for n, t, i in phone.sent if n == ARTIST] == [first]


def test_many_texts_page_through_and_the_overlap_never_repeats(act, phone):
    a = _setup(act, phone)
    for i in range(130):
        phone.add(STRANGER, f"chatter {i}")
    phone.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    res = android.scan(a)
    assert len(res["requests"]) == 1 and res["ignored"] == 130
    again = android.scan(a)                                  # the overlap window re-reads; nothing repeats
    assert again["requests"] == [] and again["ignored"] == 0
    assert len(LocalStore(a.home, a).approvals()) == 1


def test_a_text_the_network_held_back_is_still_read_once(act, phone):
    a = _setup(act, phone)
    phone.add(STRANGER, "hello")
    android.scan(a)
    late = phone.clock - timedelta(minutes=40)               # stamped before a text already read
    phone.add(ARTIST, f"florra update my spotify link to {SPOTIFY}", when=late)
    assert len(android.scan(a)["requests"]) == 1
    assert android.scan(a)["requests"] == []


def test_first_scan_without_setup_starts_from_now(act, phone):
    phone.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")   # history
    raw = json.loads((act.root / "act.json").read_text())
    raw.setdefault("sources", {})["android"] = {"line": LINE, "dms": [ARTIST], "allow": [ARTIST],
                                                "approve_from": [DANA], "send": True}
    (act.root / "act.json").write_text(json.dumps(raw))
    a = Act.load(act.slug, base=act.root.parent)
    assert android.scan(a)["started"] is True
    assert android.scan(a)["requests"] == [] and phone.sent == []


def test_gateway_ids_are_stable_short_and_per_act():
    one = android.gateway_id("harbor-lights", "c1a2b3c4d5-reply")
    assert one == android.gateway_id("harbor-lights", "c1a2b3c4d5-reply")
    assert one != android.gateway_id("other-act", "c1a2b3c4d5-reply")
    assert len(android.gateway_id("x" * 80, "c1a2b3c4d5e6f7a8-reply", 5)) <= 36   # the app's limit


def test_cli_setup_scan_status_and_check(act, phone, capsys):
    assert main(["-a", act.slug, "android", "setup", "--line", LINE, "--dm", ARTIST,
                 "--approve-from", DANA, "--send"]) == 0
    assert "Florra's text line is on for Harbor Lights" in _to(phone, DANA)[0]
    phone.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
    assert main(["-a", act.slug, "android", "scan"]) == 0
    assert main(["-a", act.slug, "android", "status"]) == 0
    assert main(["android", "check"]) == 0                  # the phone itself needs no act
    out = capsys.readouterr().out
    assert "waiting" in out and "Spotify →" in out and "version 1.80.1" in out
    assert main(["android", "scan"]) == 1                    # needs an act
    assert main(["-a", act.slug, "android", "setup", "--line", LINE, "--group", "g1",
                 "--approve-from", DANA]) == 2
    assert "one-to-one texts only" in capsys.readouterr().err


def test_missing_login_says_how_to_add_it(monkeypatch):
    for k in ("SMSGATE_URL", "SMSGATE_USERNAME", "SMSGATE_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(android.sys, "platform", "linux")
    with pytest.raises(PermissionError, match="android login"):
        android.connect()
    monkeypatch.setenv("SMSGATE_URL", "http://192.168.1.50:8080/")
    monkeypatch.setenv("SMSGATE_USERNAME", "sms")
    monkeypatch.setenv("SMSGATE_PASSWORD", "FICTION1")
    assert android.connect().base == "http://192.168.1.50:8080"


def test_plain_http_only_to_a_private_address():
    for ok in ("http://192.168.1.50:8080", "http://10.0.0.7:8080", "http://127.0.0.1:8080",
               "https://phone.example.net", "https://api.sms-gate.app/3rdparty/v1"):
        assert android.check_url(ok) == ok
    for bad in ("http://8.8.8.8:8080", "http://phone.local:8080", "ftp://192.168.1.50",
                "http://sms:pw@192.168.1.50:8080", "192.168.1.50:8080"):
        with pytest.raises(ValueError):
            android.check_url(bad)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_the_http_layer_sends_basic_auth_and_ids_and_sorts_failures(monkeypatch):
    seen = []

    def ok(req, timeout):
        seen.append(req)
        if req.full_url.split("?")[0].endswith("/inbox"):
            return _Resp(b'[{"id": "text:1", "type": "SMS", "sender": "+15550000002", '
                         b'"contentPreview": "hi", "createdAt": "2026-12-16T12:00:05.123-08:00"}]')
        return _Resp(b'{"id": "mimh-x", "state": "Pending", "recipients": [{"phoneNumber": "+15550000002", '
                     b'"state": "Pending"}]}')

    monkeypatch.setattr(android, "urlopen", ok)
    c = android.Client("http://192.168.1.50:8080", "sms", "FICTION1")
    assert c.send(ARTIST, "hi", msg_id="mimh-x", sim=2)["state"] == "Pending"
    r = seen[-1]
    assert r.full_url == "http://192.168.1.50:8080/messages" and r.get_method() == "POST"
    assert r.get_header("Authorization") == "Basic c21zOkZJQ1RJT04x"   # sms:FICTION1
    assert json.loads(r.data) == {"textMessage": {"text": "hi"}, "phoneNumbers": [ARTIST],
                                  "withDeliveryReport": True, "id": "mimh-x", "simNumber": 2}
    rows = c.inbox(type="SMS", limit=5, **{"from": "2026-12-16T20:00:00.000Z"})
    assert rows[0]["contentPreview"] == "hi"
    assert seen[-1].full_url == ("http://192.168.1.50:8080/inbox?type=SMS&limit=5"
                                 "&from=2026-12-16T20%3A00%3A00.000Z")
    c.get_message("mimh-x")
    assert seen[-1].full_url == "http://192.168.1.50:8080/messages/mimh-x"

    def http(code, body=b'{"message": "nope"}'):
        def fail(req, timeout):
            raise urlerror.HTTPError(req.full_url, code, "x", {}, io.BytesIO(body))
        return fail

    monkeypatch.setattr(android, "urlopen", http(500))
    with pytest.raises(imessage.OutcomeUnknown):
        c.send(ARTIST, "hi", msg_id="mimh-x")
    monkeypatch.setattr(android, "urlopen", http(409))
    with pytest.raises(android.GatewayError) as e:
        c.send(ARTIST, "hi", msg_id="mimh-x")
    assert e.value.status == 409
    monkeypatch.setattr(android, "urlopen", http(401))
    with pytest.raises(android.GatewayError, match="android login"):
        c.inbox()
    monkeypatch.setattr(android, "urlopen", http(501))
    with pytest.raises(android.GatewayError, match="Local Server"):
        c.inbox()
    monkeypatch.setattr(android, "urlopen", http(404))
    with pytest.raises(android.GatewayError, match="newest one"):   # an app too old to list texts
        c.inbox()

    def refused(req, timeout):
        raise urlerror.URLError(ConnectionRefusedError(61, "Connection refused"))

    def no_route(req, timeout):
        raise urlerror.URLError(OSError(errno.EHOSTUNREACH, "No route to host"))

    def reset(req, timeout):
        raise urlerror.URLError(ConnectionResetError(54, "Connection reset by peer"))

    def slow(req, timeout):
        raise urlerror.URLError(socket.timeout("timed out"))

    for never in (refused, no_route):                        # never left: safe to call it failed
        monkeypatch.setattr(android, "urlopen", never)
        with pytest.raises(android.GatewayError) as e:
            c.send(ARTIST, "hi")
        assert not isinstance(e.value, imessage.OutcomeUnknown) and "Local Server" in str(e.value)
    for unclear in (reset, slow):
        monkeypatch.setattr(android, "urlopen", unclear)
        with pytest.raises(imessage.OutcomeUnknown):
            c.send(ARTIST, "hi")


def test_the_whole_flow_over_a_real_socket(act, monkeypatch):
    """The real client against a stand-in phone on 127.0.0.1: Basic auth, the inbox, IDs and a 409 on repeats."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlsplit

    store = FakePhone()
    monkeypatch.setattr(android, "_now_utc", lambda: store.clock)
    monkeypatch.setattr(android, "WAIT", 0)
    good = "Basic c21zOkZJQ1RJT04x"   # sms:FICTION1

    class Phone(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _out(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.headers.get("Authorization") != good:
                return self._out(401, {"message": "Unauthorized"})
            parts = urlsplit(self.path)
            if parts.path == "/inbox":
                q = {k: v[0] for k, v in parse_qs(parts.query).items()}
                return self._out(200, store.inbox(**q))
            if parts.path.startswith("/messages/"):
                try:
                    return self._out(200, store.get_message(parts.path.rsplit("/", 1)[1]))
                except android.GatewayError:
                    return self._out(404, {"message": "Not found"})
            return self._out(404, {"message": "Not found"})

        def do_POST(self):
            if self.headers.get("Authorization") != good:
                return self._out(401, {"message": "Unauthorized"})
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                rec = store.send(body["phoneNumbers"][0], body["textMessage"]["text"], msg_id=body.get("id", ""))
            except android.GatewayError:
                return self._out(409, {"message": "Message with the same ID already exists"})
            return self._out(202, rec)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Phone)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        client = android.Client(url, "sms", "FICTION1", timeout=5)
        with pytest.raises(android.GatewayError, match="android login"):
            android.Client(url, "sms", "wrong", timeout=5).inbox(limit=1)
        store.add(ARTIST, "florra this old text came before setup")
        android.setup(act, line=LINE, dm=[ARTIST], approve_from=[DANA], send=True, client=client)
        a = Act.load(act.slug, base=act.root.parent)
        store.add(ARTIST, f"florra update my spotify link to {SPOTIFY}")
        code = android.scan(a, client)["requests"][0]["code"]
        store.add(DANA, f"yes {code}")
        assert android.scan(a, client)["answers"][0]["status"] == "sent"
        assert [t for n, t, _ in store.sent if n == ARTIST] == [f"Saved your new Spotify link: {SPOTIFY} — Florra"]
        reply_id = android.gateway_id(a.slug, f"{code}-reply")
        with pytest.raises(android.GatewayError) as e:      # the same ID twice: the phone refuses it
            client.send(ARTIST, "again", msg_id=reply_id)
        assert e.value.status == 409 and len(store.sent) == 3   # the card, the reply and the done note
    finally:
        server.shutdown()
        server.server_close()
