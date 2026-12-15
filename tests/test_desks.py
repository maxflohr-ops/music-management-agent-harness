"""The exact parts: release war room, metadata check, tour close-out, call threads, the check-in text, the dashboard."""
import json
from datetime import date

import pytest

from mimh import Agent
from mimh.checkin import compose, questions
from mimh.cli import main
from mimh.dashboard import build
from mimh.desks import iswc_ok, metacheck, release_board, release_tick, show_add, show_board, show_tick
from mimh.sources import pull
from mimh.threads import add_item, ingest, items, normalize, render
from test_core import brain, tool
from test_sources import fake_chartex, fake_shopify, write_csvs

VTT = """WEBVTT

1
00:00:01.000 --> 00:00:05.000
<v Dana>Okay, we're locking January 23 for Night Swim.

2
00:00:06.000 --> 00:00:11.000
<v Sam>I'll send the stems to the mix engineer by Friday the 9th.

3
00:00:12.000 --> 00:00:16.000
<v Dana>Still not sure about the video budget, let's come back to it.
"""


def test_release_war_room(act):
    board = release_board(act, today=date(2027, 1, 7))[0]
    st = {s["key"]: s["status"] for s in board["steps"]}
    assert board["days_to_go"] == 16
    assert st["delivered"] == "overdue" and st["spotify_pitch"] == "due soon" and st["week_one"] == "open"
    with pytest.raises(ValueError):
        release_tick(act, "Night Swim", "delivered", "yes")                # no evidence, no done
    release_tick(act, "Night Swim", "delivered", "distributor confirmation DK-88213")
    st = {s["key"]: s for s in release_board(act, today=date(2027, 1, 7))[0]["steps"]}
    assert st["delivered"]["status"] == "done" and "DK-88213" in st["delivered"]["evidence"]
    with pytest.raises(KeyError):
        release_tick(act, "Not A Release", "delivered", "some evidence here")


def test_metadata_check():
    assert iswc_ok("T-034.524.680-1") and not iswc_ok("T-034.524.680-2")
    csv = ("title,isrc,iswc,writers,splits\n"
           "Night Swim,USRC12600001,T-034.524.680-1,Ana Ruiz; Sam Cole,50;50\n"
           "Low Tide,USRC12600001,,Ana Ruiz,100\n"
           "Glass,BADISRC,T-034.524.680-2,Ana Ruiz; Sam Cole,60;30\n"
           "Drift,USRC12600004,,,\n")
    r = metacheck(csv)
    issues = [(p["title"], p["level"], p["issue"]) for p in r["problems"]]
    assert not [i for i in issues if i[0] == "Night Swim"]
    assert ("Low Tide", "BLOCK", "ISRC USRC12600001 also on row 2") in issues
    assert any(t == "Glass" and "check digit" in i for t, _, i in issues)
    assert any(t == "Glass" and "add to 90%" in i for t, _, i in issues)
    assert any(t == "Drift" and i == "no writers listed" for t, _, i in issues)
    assert r["verdict"].startswith("not ready")


def test_tour_close_out(act):
    s = show_add(act, "Portland", "2026-11-20", "Doug Fir")
    with pytest.raises(ValueError):
        show_tick(act, s["id"], "settlement", "ok")
    show_tick(act, s["id"], "settlement", "settlement-portland.pdf in Drive")
    row = show_board(act, today=date(2026, 12, 13))[0]
    assert row["flag"] == "overdue" and "Settlement sheet received and checked" not in row["open"]
    for step in ("invoice", "merch_count", "merch_ship", "paid"):
        show_tick(act, s["id"], step, f"{step} reference 12345")
    assert show_board(act)[0]["closed"]


def test_transcript_becomes_a_quote_checked_thread(act, tmp_path):
    src = tmp_path / "Dana call 12-13.vtt"
    src.write_text(VTT)
    assert "[00:00:01] Dana: Okay, we're locking January 23" in normalize(VTT)
    name = ingest(act, src)
    a = Agent(act.work, brain=brain([
        [tool("r", "read_file", path=f"transcripts/{name}")],
        [tool("d1", "add_thread_item", transcript=name, kind="decision", what="Night Swim release date is Jan 23",
              quote="we're locking January 23 for Night Swim")],
        [tool("a1", "add_thread_item", transcript=name, kind="action", what="Send stems to the mix engineer",
              owner="Sam", due="2027-01-09", quote="send the stems to the mix engineer by Friday")],
        [tool("a2", "add_thread_item", transcript=name, kind="action", what="Book the video director",
              owner="Dana", quote="Dana will book the video director")],               # never said: refused
        [tool("o1", "add_thread_item", transcript=name, kind="open_question", what="Video budget",
              quote="not sure about the video budget")],
        [tool("d", "done", summary="One decision, one action with owner and date, one open question, all quoted.")],
    ]), act=act, persona="chief")
    assert a.run("thread the call")
    res = [e["result"]["content"] for e in a.log.events() if e["kind"] == "tool_result"]
    assert "quote is not in the transcript" in res[3]
    got = items(act, name)
    assert [r["kind"] for r in got] == ["decision", "action", "open_question"]
    md = render(act, name).read_text()
    assert "**Sam** by 2027-01-09" in md and "> send the stems" in md and "Book the video director" not in md
    assert "refused: an action needs an owner" in add_item(act, run_id="x", transcript=name, kind="action",
                                                         what="x", quote="send the stems to the mix engineer")


def test_checkin_text_from_multiple_choice(act):
    write_csvs(act)
    pull(act, chartex={"get": fake_chartex}, shopify={"post": fake_shopify})
    qs = questions(act)
    assert [q["key"] for q in qs] == ["win", "ask", "tone", "touch"]
    assert "Night Swim" in qs[0]["options"][0] and "TikTok" in qs[0]["options"][0]   # the spike leads
    assert qs[3]["options"][0] == "congrats on the new apartment"
    res = compose(act, "a,c,b,a", add="Proud of Tuesday")
    t = res["text"]
    assert t.startswith("Hey Harbor, ") and "Proud of you." in t and "congrats on the new apartment." in t
    assert t.endswith("Proud of Tuesday.") and res["chars"] < 400
    saved = json.loads(open(res["file"]).read())
    assert saved["kind"] == "text_draft" and "never send" in saved["note"]
    with pytest.raises(ValueError):
        compose(act, "a,b")
    with pytest.raises(ValueError, match="house rule"):
        compose(act, "a,c,b,c", add="buy streams for it")


def test_dashboard_and_cli(act, acts, capsys):
    write_csvs(act)
    pull(act, chartex={"get": fake_chartex}, shopify={"post": fake_shopify})
    show_add(act, "Portland", "2026-11-20")
    page = build(act)
    for want in ("Harbor Lights", "Spotify monthly listeners", "44.5K", "Night Swim is spiking", "Merch by city",
                 "Release war room", "Waiting on Dana Reyes", "Tour close-out", "AI spend this month",
                 "Table view", "prefers-color-scheme:dark"):
        assert want in page, want
    assert "<script>" in page and "http" not in page.split("<script>")[1]           # self-contained: no remote code
    assert main(["-a", act.slug, "dashboard"]) == 0
    assert (act.work / "dashboard.html").exists()
    assert main(["dashboard"]) == 0 and (acts / "roster.html").exists()
    assert main(["-a", act.slug, "checkin"]) == 0 and "1. What should this text celebrate" in capsys.readouterr().out
    assert main(["-a", act.slug, "release"]) == 0 and "spotify_pitch" in capsys.readouterr().out
