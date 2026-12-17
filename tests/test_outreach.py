"""UGC creator outreach in the manager's format, Bounty Sounds listings, and sending after a yes.
Fakes only: no mail server and no network beyond a loopback test server. All names are fictional."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from mimh import Agent, EventLog
from mimh import send as sending
from mimh.act import Act
from mimh.bounty import FIELDS, draft_bounty, post_listing
from mimh.cli import main
from mimh.imessage import OutcomeUnknown
from mimh.outreach import add_creator, compose, creator_board, draft_ugc, log_rate, set_campaign
from mimh.store import LocalStore

from test_core import brain, tool

SOUND = "https://www.tiktok.com/music/Night-Swim-7700000000000000001"
SPOTIFY = "https://open.spotify.com/track/NIGHTSWIM1"


def _campaign(act, **extra):
    fields = dict(window="Jun 6-10", sound_url=SOUND, spotify_url=SPOTIFY, out="Friday",
                  hook="Summer at 2am. The song was made for it.")
    return set_campaign(act, "Night Swim", **{**fields, **extra})


def _creators(act):
    add_creator(act, "@poolparty.edits", lane="pool-party edits", median_views="88K", email="pool@example.com",
                source="TikTok bio")
    add_creator(act, "@reef.ruth", lane="beach vlogs", median_views="156K", email="talent@reefmgmt.example",
                source="agent email on her media kit")


def _settings(act, **sources):
    data = json.loads((act.root / "act.json").read_text())
    data["sources"].update(sources)
    (act.root / "act.json").write_text(json.dumps(data))
    return Act.load(act.slug, act.root.parent)


class FakeMailer:
    def __init__(self):
        self.sent, self.fail = [], None

    def __call__(self, cfg, password, msg):
        if self.fail:
            exc, self.fail = self.fail, None
            raise exc
        self.sent.append({"to": msg["To"], "from": msg["From"], "subject": msg["Subject"], "id": msg["Message-ID"],
                          "body": msg.get_content(), "password": password, "host": cfg["host"]})


@pytest.fixture
def mailer(monkeypatch):
    fake = FakeMailer()
    monkeypatch.setattr(sending, "MAILER", fake)
    monkeypatch.setenv("MIMH_SMTP_PASSWORD", "fixture-not-a-secret")
    return fake


EMAIL_ON = {"email": {"send": True, "from": "dana@harbormgmt.example", "host": "smtp.harbormgmt.example",
                      "user": "dana@harbormgmt.example"}}


# ---------------- the email ----------------
def test_ugc_email_is_the_managers_format(act):
    c = _campaign(act)
    subject, body, budget = compose(act, c, {"handle": "@poolparty.edits", "lane": "pool-party edits"})
    assert subject == "Paid edits: Night Swim by Harbor Lights" and budget == ""
    assert body == (
        "Hey,\n\n"
        "I'm Dana, Harbor Lights' manager. Your pool-party edits are exactly what we want for Harbor Lights' new single "
        "\"Night Swim\", out Friday. Summer at 2am. The song was made for it.\n\n"
        "Paid edits with the sound, posted Jun 6-10. Post from your own account, no paid boosting. Tag each one #ad.\n\n"
        "What's your rate for 1 edit, 3, and 5? Please also confirm you're 18+. We need that for paid posts.\n\n"
        f"Sound: {SOUND}\nSpotify: {SPOTIFY}\n\nDana")
    assert not [p for p in act.lint(f"{subject}\n{body}", kind="email") if p.startswith("BLOCK")]   # no fee named
    for word in ("Claude", " AI ", "agent", "Spark"):
        assert word not in body
    with pytest.raises(ValueError):
        set_campaign(act, "Night Swim", sound_url="tiktok.com/x")                                   # links are https


def test_ugc_draft_targets_dm_and_under18(act):
    _campaign(act)
    _creators(act)
    add_creator(act, "@latenight.cuts", lane="night-drive edits", median_views="41K")          # no email: DM list
    add_creator(act, "@swim.kid", lane="swim reels", median_views="300K", email="kid@example.com",
                source="bio", under18=True)
    with pytest.raises(ValueError):
        add_creator(act, "@guess", lane="edits", email="guess@example.com")                    # no source, no email
    res = draft_ugc(act, "Night Swim")
    assert [q["handle"] for q in res["queued"]] == ["@reef.ruth", "@poolparty.edits"]          # by median views
    assert res["dm"] == ["@latenight.cuts"]
    drafts = [r for r in LocalStore(act.home, act).approvals() if r["kind"] == "email_draft"]
    assert {d["to"] for d in drafts} == {"pool@example.com", "talent@reefmgmt.example"}       # never the under-18
    assert all(d["campaign"] == "Night Swim" and d["source"] and d["channel"] == "ugc" for d in drafts)
    assert draft_ugc(act, "Night Swim")["queued"] == []                                        # never twice
    add_creator(act, "@swim.kid", lane="swim reels", under18=False)                            # the flag sticks
    board = {c["handle"]: c["board"] for c in creator_board(act)}
    assert board["@swim.kid"] == "UNDER-18 FLAG" and board["@reef.ruth"] == "draft ready"
    assert board["@latenight.cuts"] == "DM queue"
    row = log_rate(act, "poolparty.edits", {"1": "120", "3": "300", "5": "$450"}, age_ok=True, source="reply 1/12")
    assert row["rates"] == {"1": 120.0, "3": 300.0, "5": 450.0} and row["age_ok"]
    with pytest.raises(ValueError):
        log_rate(act, "poolparty.edits", {"1": "120"})                                       # rates need their reply


def test_money_only_as_the_manager_set_it(act):
    st = LocalStore(act.home, act)
    out = st.draft_email(run_id="r1", persona="marketing", to="pool@example.com", subject="Paid edits",
                         body="We can pay $150 per edit.", source="TikTok bio")
    assert out.startswith("refused") and "deal terms" in out                                 # an agent never names money
    _campaign(act, budget="$150 per edit")
    _creators(act)
    res = draft_ugc(act, "Night Swim")
    code = res["queued"][0]["item"]
    row = next(r for r in st.approvals() if r["id"] == code)
    assert "For reference, our budget is $150 per edit." in row["body"] and row["manager_terms"] == "$150 per edit"
    assert "What's your rate for 1 edit, 3, and 5?" in row["body"]                             # they still name theirs
    st.record_answer(code, "yes", by="Dana")
    assert st.handoff(code).exists()
    # Money the manager didn't set is still blocked, even beside their budget line.
    with pytest.raises(ValueError, match="deal terms"):
        from mimh.approvals import _problems
        _problems(act, {**row, "body": row["body"] + "\nPlus a 20% bonus."})
    # An edit to the approved copy, budget included, needs a fresh review.
    path = st.dir / "approvals.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    for r in rows:
        if r["id"] == code:
            r["body"] = r["body"].replace("$150", "$1500")
            r["manager_terms"] = "$1500 per edit"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    (act.root / "handoffs" / f"{code}.json").unlink()
    with pytest.raises(ValueError):
        st.handoff(code)


@pytest.mark.parametrize("body", [
    "We can pay €150 per edit.", "We can pay £150 per edit.", "We can pay 150€ per edit.", "We can pay 150 USD.",
    "We can pay USD 150.", "Fee: 1,500 CAD flat.", "We can pay 150 dollars per edit.", "Rate is fifty bucks.",
    "We offer a 20 percent split.", "We offer twenty per cent.", "About 2k EUR for the set."])
def test_money_in_any_currency_is_refused_in_outreach(act, body):
    out = LocalStore(act.home, act).draft_email(run_id="r1", persona="marketing", to="pool@example.com",
                                                subject="Paid edits", body=body, source="TikTok bio")
    assert out.startswith("refused") and "deal terms" in out


def test_the_managers_own_budget_passes_in_any_currency(act):
    _campaign(act, budget="€150 per edit")
    _creators(act)
    st = LocalStore(act.home, act)
    code = draft_ugc(act, "Night Swim")["queued"][0]["item"]
    row = next(r for r in st.approvals() if r["id"] == code)
    assert "our budget is €150 per edit." in row["body"] and row["manager_terms"] == "€150 per edit"
    st.record_answer(code, "yes", by="Dana")
    assert st.handoff(code).exists()
    assert not [p for p in act.lint("20% off the tour tee, €25", kind="post") if p.startswith("BLOCK")]   # posts may
    assert not [p for p in act.lint("Paid edits: Million Dollar Baby. Euro dates soon.", kind="email")
                if p.startswith("BLOCK")]                                               # a title isn't money


@pytest.mark.parametrize("body", [
    "Hi! I'm Claude, writing for Harbor Lights.", "As an AI, I loved your edits.", "This note is AI-generated.",
    "Sent by our AI assistant.", "Love your edits.\n\nJuno, Harbor Lights' AI marketing agent",
    "A language model wrote this pitch."])
def test_no_ai_wording_in_what_a_creator_reads(act, body):
    st = LocalStore(act.home, act)
    out = st.draft_email(run_id="r1", persona="marketing", to="pool@example.com", subject="Night Swim edits",
                         body=body, source="TikTok bio")
    assert out.startswith("refused") and "AI wording" in out
    out = st.queue_content(run_id="r1", persona="marketing", title="Reply", channel="TikTok", body=body, kind="reply")
    assert out.startswith("refused") and "AI wording" in out


def test_ai_wording_rule_leaves_posts_and_the_ugc_email_alone(act):
    assert not [p for p in act.lint("Our AI art edits drop Friday", kind="post") if p.startswith("BLOCK")]
    subject, body, _ = compose(act, _campaign(act), {"handle": "@a.edits", "lane": "AI art edits"})
    assert not [p for p in act.lint(f"{subject}\n{body}", kind="email") if p.startswith("BLOCK")]
    assert "no AI wording" in act.persona("marketing")                                    # agents are told


def test_an_under18_flag_follows_the_address_and_holds_against_any_import(act, mailer):
    _campaign(act)
    add_creator(act, "@kid.creator", lane="dance edits", email="kid@family.example", source="TikTok bio",
                under18=True)
    csv = "handle,platform,email,lane,median views\nkid.creator.ig,Instagram,KID@family.example,dance edits,90K\n"
    from mimh.outreach import import_creators, targets
    assert import_creators(act, csv, "modash-export.csv") == 1
    assert import_creators(act, csv.replace("kid.creator.ig", "kid.creator"), "modash-again.csv") == 1
    board = {c["handle"]: c["board"] for c in creator_board(act)}
    assert board == {"@kid.creator": "UNDER-18 FLAG", "@kid.creator.ig": "UNDER-18 FLAG"}   # no import lifts it
    assert targets(act) == [] and draft_ugc(act, "Night Swim")["queued"] == []
    st = LocalStore(act.home, act)
    out = st.draft_email(run_id="r2", persona="marketing", to="Kid@Family.example", subject="Night Swim edits",
                         body="Love your edits. Want to do one?", source="https://linktr.ee/kid")
    assert out.startswith("refused") and "under 18" in out
    # An agent's draft to an address flagged after the yes is held at send time, before any handoff copy.
    out = st.draft_email(run_id="r3", persona="marketing", to="sam@edits.example", subject="Night Swim edits",
                         body="Love your edits. Want to do one?", source="https://linktr.ee/sam")
    code = out.split(" as ")[1].split()[0]
    st.record_answer(code, "yes", by="Dana")
    pending = st.draft_email(run_id="r4", persona="marketing", to="lee@edits.example", subject="Night Swim edits",
                             body="Love your edits. Want to do one?", source="https://linktr.ee/lee")
    pending = pending.split(" as ")[1].split()[0]
    add_creator(act, "@sam.edits", lane="dance edits", email="sam@edits.example", source="bio", under18=True)
    add_creator(act, "@lee.edits", lane="dance edits", email="lee@edits.example", source="bio", under18=True)
    with pytest.raises(ValueError, match="under 18"):
        st.record_answer(pending, "yes", by="Dana")                                         # no yes once flagged
    act = _settings(act, **EMAIL_ON)
    req = sending.deliver(act, code)
    assert req["status"] == "held" and "under 18" in req["why"] and mailer.sent == []
    assert not (act.root / "handoffs" / f"{code}.json").exists()


def test_a_fan_page_under18_flag_reaches_creator_outreach(act, mailer):
    from mimh.sources import fan_pages
    from mimh.outreach import targets
    _campaign(act)
    fan_pages.flag_under18(act, "@nightswim.edits")                                         # flagged first
    add_creator(act, "@nightswim.edits", lane="night-drive edits", email="edits@fans.example", source="bio link")
    add_creator(act, "@reef.ruth", lane="beach vlogs", email="talent@reefmgmt.example", source="media kit")
    d = act.root / "fan-pages"
    (d / "export.csv").write_text("Account,Platform,Median Views,Email\n@late.cuts,TikTok,9K,cuts@fans.example\n")
    fan_pages.flag_under18(act, "@late.cuts")                                               # its address, by hash
    add_creator(act, "@late.cuts.two", lane="night-drive edits", email="cuts@fans.example", source="bio")
    assert [c["handle"] for c in targets(act)] == ["@reef.ruth"]
    res = draft_ugc(act, "Night Swim")
    assert [q["handle"] for q in res["queued"]] == ["@reef.ruth"]
    code = res["queued"][0]["item"]
    LocalStore(act.home, act).record_answer(code, "yes", by="Dana")
    fan_pages.flag_under18(act, "@reef.ruth")                                               # flagged after the yes
    act = _settings(act, **EMAIL_ON)
    assert sending.deliver(act, code)["status"] == "held" and mailer.sent == []
    assert {c["handle"]: c["board"] for c in creator_board(act)}["@reef.ruth"] == "UNDER-18 FLAG"


def test_agents_read_that_a_draft_exists_not_who_it_goes_to(act):
    from mimh.outreach import import_creators
    import_creators(act, "handle,email,lane,median views\npat.edits,pat.private@mail.example,dance edits,90K\n",
                    "modash-export-dec.csv")
    _campaign(act, budget="$150 per edit")
    code = draft_ugc(act, "Night Swim")["queued"][0]["item"]
    bounty, _ = draft_bounty(act, "Night Swim", per_1k=1, purse=500, sound_url=SOUND)
    st = LocalStore(act.home, act)
    queue = st.read_view("queue")
    for secret in ("pat.private@mail.example", "modash-export-dec.csv", "@pat.edits", "$150 per edit",
                   "dana@harbormgmt.example"):
        assert secret not in queue
    assert code in queue and bounty in queue and "pending" in queue and "Paid edits: Night Swim" in queue
    st.record_answer(code, "yes", by="Dana")
    approved = st.read_view("approved")
    assert code in approved and "pat.private@mail.example" not in approved and "$150 per edit" not in approved
    assert next(r for r in st.approvals(None) if r["id"] == code)["to"] == "pat.private@mail.example"   # kept


def test_spark_ads_codes_never_go_in_outreach(act):
    st = LocalStore(act.home, act)
    out = st.draft_email(run_id="r1", persona="marketing", to="pool@example.com", subject="Night Swim",
                         body="Love your edits. Could you send your Spark Ads code after posting?", source="bio")
    assert out.startswith("refused") and "Spark Ads" in out
    _campaign(act, hook="We'll want a spark code for each post.")
    _creators(act)
    res = draft_ugc(act, "Night Swim")
    assert res["queued"] == [] and all("Spark Ads" in s["why"] for s in res["skipped"])
    assert not [p for p in act.lint("Spark Ads code", kind="post") if p.startswith("BLOCK")]   # outreach only


# ---------------- sending email ----------------
def test_email_sends_only_after_yes_and_only_when_on(act, mailer):
    _campaign(act)
    _creators(act)
    res = draft_ugc(act, "Night Swim")
    codes = {q["handle"]: q["item"] for q in res["queued"]}
    pool, reef = codes["@poolparty.edits"], codes["@reef.ruth"]
    st = LocalStore(act.home, act)
    with pytest.raises(ValueError, match="explicit human approval"):
        sending.deliver(act, pool)                                                            # no yes, nothing
    st.record_answer(pool, "yes", by="Dana")
    req = sending.deliver(act, pool)                                                          # off: a person sends it
    assert req["status"] == "handoff" and mailer.sent == []
    assert json.loads((act.root / "handoffs" / f"{pool}.json").read_text())["to"] == "pool@example.com"
    act = _settings(act, **EMAIL_ON)
    assert sending.deliver(act, pool)["status"] == "handoff" and mailer.sent == []           # handed off stays off
    sending.settle(act, pool, "not-sent")                                                     # no person sent it
    req = sending.deliver(act, pool)
    assert req["status"] == "sent" and len(mailer.sent) == 1
    m = mailer.sent[0]
    handoff = json.loads((act.root / "handoffs" / f"{pool}.json").read_text())
    assert (m["to"], m["subject"], m["body"].rstrip("\n")) == (handoff["to"], handoff["subject"], handoff["body"])
    assert m["from"] == "dana@harbormgmt.example" and m["id"] == f"<mimh.harbor-lights.{pool}@harbormgmt.example>"
    assert sending.deliver(act, pool)["status"] == "sent" and len(mailer.sent) == 1          # never twice
    st.record_answer(reef, "yes", by="Dana")
    add_creator(act, "@reef.ruth", lane="beach vlogs", under18=True)                           # flagged after the yes
    req = sending.deliver(act, reef)
    assert req["status"] == "held" and "under 18" in req["why"] and len(mailer.sent) == 1
    assert {c["handle"]: c["board"] for c in creator_board(act)}["@poolparty.edits"] == "sent"
    text = (act.home / "outbound" / "state.json").read_text()
    assert "fixture-not-a-secret" not in text                                                 # no secret on disk


def test_do_not_contact_and_daily_cap_hold_at_send_time(act, mailer):
    _campaign(act)
    _creators(act)
    codes = [q["item"] for q in draft_ugc(act, "Night Swim")["queued"]]
    st = LocalStore(act.home, act)
    for c in codes:
        st.record_answer(c, "yes", by="Dana")
    act = _settings(act, email={**EMAIL_ON["email"], "max_per_day": 1})
    data = json.loads((act.root / "act.json").read_text())
    data["rules"]["no_contact"].append("reefmgmt.example")
    (act.root / "act.json").write_text(json.dumps(data))
    act = Act.load(act.slug, act.root.parent)
    reef = next(r["id"] for r in st.approvals(None) if r["id"] in codes and r["to"].endswith("reefmgmt.example"))
    pool = next(c for c in codes if c != reef)
    with pytest.raises(ValueError, match="do-not-contact"):
        sending.deliver(act, reef)
    assert sending.deliver(act, pool)["status"] == "sent"
    data["rules"]["no_contact"] = []
    (act.root / "act.json").write_text(json.dumps(data))
    act = Act.load(act.slug, act.root.parent)
    req = sending.deliver(act, reef)
    assert req["status"] == "approved" and "max_per_day" in req["note"] and len(mailer.sent) == 1


def test_an_unclear_send_is_never_retried_blindly(act, mailer):
    _campaign(act)
    _creators(act)
    code = draft_ugc(act, "Night Swim")["queued"][0]["item"]
    LocalStore(act.home, act).record_answer(code, "yes", by="Dana")
    act = _settings(act, **EMAIL_ON)
    mailer.fail = sending.SendFailed("couldn't sign in")
    assert sending.deliver(act, code)["status"] == "send_failed" and mailer.sent == []      # never left: retry is safe
    mailer.fail = OutcomeUnknown("the mail server stopped answering mid-send")
    req = sending.deliver(act, code)
    assert req["status"] == "sending" and "stopped answering" in req["error"]
    with pytest.raises(ValueError, match="may already have gone out"):
        sending.deliver(act, code)
    assert "Sent folder" in sending.describe(act, req)
    sending.settle(act, code, "not-sent")
    assert sending.deliver(act, code)["status"] == "sent" and len(mailer.sent) == 1
    with pytest.raises(ValueError):
        sending.settle(act, code, "sent")                                                    # only an unclear one


def test_secrets_never_live_in_act_json(act, mailer):
    act = _settings(act, email={**EMAIL_ON["email"], "password": "hunter2"})
    with pytest.raises(ValueError, match="Keychain"):
        sending.config(act, "email")
    act = _settings(act, email=EMAIL_ON["email"], bounty_sounds={"send": True, "token": "eyJ.x.y"})
    with pytest.raises(ValueError, match="never in a settings file"):
        sending.config(act, "bounty")


# ---------------- Bounty Sounds ----------------
def test_bounty_listing_matches_the_real_api(act):
    code, added = draft_bounty(act, "Night Swim", per_1k=1, purse=500, sound_url=SOUND, spotify_url=SPOTIFY)
    row = next(r for r in LocalStore(act.home, act).approvals() if r["id"] == code)
    body = row["listing"]
    # the fields listingInput in src/lib/sound-listings.functions.ts takes, and nothing that spends more
    assert added and code.startswith("b") and set(body) <= FIELDS
    assert body["listing_type"] == "sound" and body["featured_tier"] == "none" and body["campaign_access"] == "public"
    assert body["artist_name"] == "Harbor Lights" and body["song_title"] == "Night Swim"
    assert body["tiktok_sound_url"] == SOUND and body["contact_email"] == "dana@harbormgmt.example"
    assert "$1 per 1K verified views" in body["notes"] and "#ad" in body["rules"]
    for word in ("Claude", " AI "):
        assert word not in json.dumps(body)
    with pytest.raises(ValueError, match="already waiting"):
        draft_bounty(act, "Night Swim", per_1k=2, purse=500, sound_url=SOUND)
    for bad in (dict(sound_url="https://example.com/not-tiktok"), dict(per_1k=0), dict(purse=-5),
                dict(deadline="next week"), dict(sound_url="http://www.tiktok.com/music/x")):
        with pytest.raises(ValueError):
            draft_bounty(act, "Other Song", **{"per_1k": 1, "purse": 500, "sound_url": SOUND, **bad})
    assert "bounty" not in json.dumps([t["name"] for t in Agent(act.work, act=act, persona="marketing",
                                                                 brain=brain([]), web=False).tools])


def test_bounty_lists_after_yes_and_the_checkout_goes_to_a_person(act, monkeypatch):
    calls = []

    def lister(url, token, listing):
        calls.append((url, token, listing))
        return {"listing_id": "L-0001", "checkout_url": "https://checkout.stripe.com/c/pay/cs_fiction"}
    monkeypatch.setattr(sending, "LISTER", lister)
    monkeypatch.setenv("BOUNTY_SOUNDS_TOKEN", "eyJfixture.not.secret")
    code, _ = draft_bounty(act, "Night Swim", per_1k=1, purse=500, sound_url=SOUND)
    st = LocalStore(act.home, act)
    assert "Bounty Sounds listing: Night Swim" in st.batch() and "never here" in st.batch()
    with pytest.raises(ValueError):
        sending.deliver(act, code)                                                             # no yes, no listing
    st.record_answer(code, "yes", by="Dana")
    assert sending.deliver(act, code)["status"] == "handoff" and calls == []                 # off: a person lists it
    act = _settings(act, bounty_sounds={"send": True})
    sending.settle(act, code, "not-sent")
    req = sending.deliver(act, code)
    handoff = json.loads((act.root / "handoffs" / f"{code}.json").read_text())
    assert req["status"] == "sent" and calls == [("https://bountysounds.com", "eyJfixture.not.secret",
                                                  handoff["listing"])]                        # exactly what was approved
    assert req["checkout_url"].startswith("https://checkout.stripe.com") and req["listing_id"] == "L-0001"
    line = sending.describe(act, req)
    assert "A person pays the listing fee" in line and "never opens it" in line
    assert sending.deliver(act, code)["status"] == "sent" and len(calls) == 1                # listed once


def test_a_changed_listing_after_the_yes_never_goes_out(act, monkeypatch):
    monkeypatch.setattr(sending, "LISTER", lambda *a: pytest.fail("a changed listing must not be sent"))
    monkeypatch.setenv("BOUNTY_SOUNDS_TOKEN", "eyJfixture.not.secret")
    act = _settings(act, bounty_sounds={"send": True})
    code, _ = draft_bounty(act, "Night Swim", per_1k=1, purse=500, sound_url=SOUND)
    st = LocalStore(act.home, act)
    st.record_answer(code, "yes", by="Dana")
    path = st.dir / "approvals.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    from mimh.bounty import check_listing
    for change in ({"featured_tier": "featured_plus"}, {"campaign_access": "private_invite"},
                   {"notes": rows[-1]["listing"]["notes"] + " Guaranteed to go viral."}):
        with pytest.raises(ValueError):
            check_listing(act, {**rows[-1], "listing": {**rows[-1]["listing"], **change}})
    rows[-1]["listing"]["featured_tier"] = "featured_plus"                                    # buys placement
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(ValueError, match="Draft changed"):
        sending.deliver(act, code)
    rows[-1]["listing"]["featured_tier"] = "none"
    rows[-1]["listing"]["notes"] += " Purse $5,000."                                         # changed money
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(ValueError, match="Draft changed"):
        sending.deliver(act, code)
    assert sending.state(act) == {}                                                           # nothing recorded as sent


class _BountySounds(BaseHTTPRequestHandler):
    replies = []
    seen = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        type(self).seen.append({"path": self.path, "auth": self.headers.get("Authorization"),
                                "type": self.headers.get("Content-Type"), "body": json.loads(self.rfile.read(n))})
        code, body = type(self).replies.pop(0)
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


def test_the_listings_call_over_a_loopback_server():
    server = HTTPServer(("127.0.0.1", 0), _BountySounds)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    listing = {"listing_type": "sound", "artist_name": "Harbor Lights", "song_title": "Night Swim"}
    _BountySounds.replies[:] = [
        (201, {"ok": True, "listing_id": "9b2c", "checkout_url": "https://checkout.stripe.com/c/pay/cs_x"}),
        (422, {"error": "validation failed"}), (401, {"error": "unauthorized"}), (500, {"error": "try again"}),
        (201, {"ok": True})]
    try:
        assert post_listing(base, "eyJa.b.c", listing) == {"listing_id": "9b2c",
                                                            "checkout_url": "https://checkout.stripe.com/c/pay/cs_x"}
        seen = _BountySounds.seen[-1]
        assert seen == {"path": "/api/public/occ/listings", "auth": "Bearer eyJa.b.c", "type": "application/json",
                        "body": listing}
        with pytest.raises(sending.SendFailed, match="422: validation failed"):
            post_listing(base, "eyJa.b.c", listing)
        with pytest.raises(sending.SendFailed, match="fresh BOUNTY_SOUNDS_TOKEN"):
            post_listing(base, "eyJa.b.c", listing)
        with pytest.raises(OutcomeUnknown):
            post_listing(base, "eyJa.b.c", listing)                                          # may have been created
        with pytest.raises(OutcomeUnknown):
            post_listing(base, "eyJa.b.c", listing)                                          # accepted, no checkout
    finally:
        server.shutdown()
        server.server_close()


# ---------------- Nova and the command line ----------------
def test_nova_adds_creator_targets_and_only_nova(act):
    a = Agent(act.work, act=act, persona="marketing", web=False, brain=brain([
        [tool("t1", "add_creator_target", handle="@guess.edits", lane="pool-party edits", email="g@example.com")],
        [tool("t2", "add_creator_target", handle="@poolparty.edits", lane="pool-party edits", median_views="88K",
              email="pool@example.com", source="https://www.tiktok.com/@poolparty.edits (bio)")],
        [tool("t3", "add_creator_target", handle="@swim.kid", lane="swim reels", under18=True)],
        [tool("t4", "add_creator_target", handle="@x", lane="edits", rate="$500")],
        [tool("d", "done", summary="added two creator targets from their public profiles, flagged one",
              not_checked="nothing")]]))
    a.run("find creators for Night Swim")
    results = {e["input"]["handle"]: e["result"] for e in EventLog(act.work / ".mimh/runs", a.log.run_id).events()
               if e["kind"] == "tool_result" and e["name"] == "add_creator_target"}
    assert results["@guess.edits"]["is_error"] and "source" in results["@guess.edits"]["content"]
    assert "Nobody was contacted" in results["@poolparty.edits"]["content"]
    assert "UNDER-18 FLAG" in results["@swim.kid"]["content"] and results["@x"]["is_error"]
    rows = {c["handle"]: c for c in creator_board(act)}
    assert set(rows) == {"@poolparty.edits", "@swim.kid"} and rows["@poolparty.edits"]["added_by"] == "Juno"
    chief = Agent(act.work, act=act, persona="chief", brain=brain([]), web=False)
    assert "add_creator_target" not in {t["name"] for t in chief.tools}


def test_the_command_line(act, capsys, mailer):
    s = "harbor-lights"
    assert main(["-a", s, "ugc", "campaign", "Night Swim", "--window", "Jun 6-10", "--sound", SOUND,
                 "--spotify", SPOTIFY, "--budget", "$150 per edit"]) == 0
    assert main(["-a", s, "ugc", "add", "@poolparty.edits", "--lane", "pool-party edits", "--median-views", "88K",
                 "--email", "pool@example.com", "--source", "TikTok bio"]) == 0
    assert main(["-a", s, "ugc", "add", "@guess", "--lane", "edits", "--email", "g@example.com"]) == 2
    assert main(["-a", s, "ugc", "draft", "Night Swim"]) == 0
    assert main(["-a", s, "bounty", "draft", "Night Swim", "--per-1k", "1", "--purse", "500"]) == 0   # campaign sound
    out = capsys.readouterr().out
    assert "1 emails queued. Nothing sent." in out and "Nothing listed or paid" in out
    st = LocalStore(act.home, act)
    email = next(r["id"] for r in st.approvals() if r["kind"] == "email_draft")
    bounty = next(r["id"] for r in st.approvals() if r["kind"] == "bounty")
    assert main(["-a", s, "answer", email, "yes", "--by", "Dana"]) == 0
    assert main(["-a", s, "answer", bounty, "yes", "--by", "Dana"]) == 0
    assert main(["-a", s, "send", email]) == 0 and main(["-a", s, "send", bounty]) == 0
    assert main(["-a", s, "send", "status"]) == 0 and main(["-a", s, "bounty", "list"]) == 0
    assert main(["-a", s, "ugc", "list"]) == 0
    assert main(["-a", s, "ugc", "rate", "@poolparty.edits", "1=120", "3=300", "5=450", "--age-ok",
                 "--source", "reply 1/12"]) == 0
    out = capsys.readouterr().out
    assert f"send {email}` sends it when that channel is on" in out
    assert "a person sends it" in out and "a person lists it at bountysounds.com/list-sound" in out
    assert "handoff, to list" in out and "18+ confirmed" in out and mailer.sent == []


def test_the_mail_server_path_signs_in_with_tls_and_sorts_failures(monkeypatch):
    import smtplib
    from email.message import EmailMessage
    log = []

    class Server:
        mode = "ok"

        def __init__(self, host, port, timeout=None, context=None):
            if Server.mode == "refused":
                raise ConnectionRefusedError("no server")
            log.append(("connect", host, port, "tls" if context else "plain"))

        def starttls(self, context=None):
            log.append(("starttls", bool(context)))

        def login(self, user, password):
            log.append(("login", user))

        def send_message(self, msg):
            if Server.mode == "rcpt":
                raise smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"no such user")})
            if Server.mode == "dropped":
                raise smtplib.SMTPServerDisconnected("connection closed")
            log.append(("send", msg["To"]))

        def quit(self):
            log.append(("quit",))

        def close(self):
            pass
    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)
    cfg = {"host": "smtp.harbormgmt.example", "port": 587, "user": "dana@harbormgmt.example"}
    msg = EmailMessage()
    msg["To"] = "pool@example.com"
    msg.set_content("hi")
    sending.smtp_mailer(cfg, "pw", msg)
    assert log == [("connect", "smtp.harbormgmt.example", 587, "plain"), ("starttls", True),
                   ("login", "dana@harbormgmt.example"), ("send", "pool@example.com"), ("quit",)]
    sending.smtp_mailer({**cfg, "port": 465}, "pw", msg)
    assert ("connect", "smtp.harbormgmt.example", 465, "tls") in log
    for mode, err in (("refused", sending.SendFailed), ("rcpt", sending.SendFailed), ("dropped", OutcomeUnknown)):
        Server.mode = mode
        with pytest.raises(err):
            sending.smtp_mailer(cfg, "pw", msg)
