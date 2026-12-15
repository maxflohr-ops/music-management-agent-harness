"""Meeting transcripts as memory and context, and the YouTube views-per-hour watcher."""
import json

from mimh import Agent
from mimh.calls import context_block, index, scan, search
from mimh.dream import dream
from mimh.sources import pull
from mimh.sources.youtube import status_for, video_id
from mimh.threads import add_item
from test_core import FakeClient, brain, tool
from mimh.brain import Brain

T0 = 1_797_000_000.0


def test_youtube_views_per_hour(act):
    act.sources["youtube"] = {"videos": [{"title": "Night Swim", "id": "https://youtu.be/AAAAAAAAAAA"},
                                         {"title": "Low Tide", "id": "BBBBBBBBBBB"}, {"title": "bad", "id": "nope"}],
                              "green_per_hour": 100}
    views = {"AAAAAAAAAAA": 10_000, "BBBBBBBBBBB": 5_000}

    def get(ids):
        assert sorted(ids) == ["AAAAAAAAAAA", "BBBBBBBBBBB"]
        return {"items": [{"id": i, "statistics": {"viewCount": str(views[i])}} for i in ids]}
    first = pull(act, only=["youtube"], youtube={"get": get, "now": T0})["youtube"]
    assert first["tables"]["watch"]["rows"][0][3] == "… measuring" and any("bad" in n for n in first["notes"])
    views.update(AAAAAAAAAAA=10_150, BBBBBBBBBBB=5_030)
    second = pull(act, only=["youtube"], youtube={"get": get, "now": T0 + 3600})["youtube"]
    rows = {r[0]: r for r in second["tables"]["watch"]["rows"]}
    assert rows["Night Swim"][2] == 150 and rows["Night Swim"][3] == "● green"
    assert rows["Low Tide"][2] == 30 and rows["Low Tide"][3] == "◐ warming"
    assert [a["kind"] for a in second["alerts"]] == ["youtube_green"]
    views.update(AAAAAAAAAAA=10_300)
    third = pull(act, only=["youtube"], youtube={"get": get, "now": T0 + 7200})["youtube"]
    assert third["alerts"] == []                                    # still green: no second alert
    assert third["kpis"]["yt_per_hour"]["value"] == 150
    assert video_id("https://www.youtube.com/watch?v=AAAAAAAAAAA&t=3") == "AAAAAAAAAAA"
    assert status_for(None, 100) == "measuring" and status_for(10, 100) == "quiet"


MEETING = {"title": "Harbor Lights mgmt", "start": "2026-12-01T23:00:00Z", "attendees": [{"name": "Dana Reyes"}],
           "summary": "Vinyl goes on pre-order first to size the pressing; Chicago announces next week.",
           "transcript": "Dana: We'll put the vinyl on pre-order first so we know how many to press.\n"
                         "Sam: And Chicago announces next Tuesday at noon."}


def test_calls_folder_routing_index_search_and_context(act, acts, tmp_path):
    from mimh.act import new_act
    other = new_act("north-star", "North Star", "Lee Park", base=acts)
    act.sources["calls"] = {"match": ["harbor lights"]}
    (act.root / "act.json").write_text(act.to_json())
    shared = tmp_path / "Meetings"
    shared.mkdir()
    (shared / "harbor.json").write_text(json.dumps(MEETING))
    (shared / "2026-12-03 random sync.txt").write_text("Someone: nothing about any act here at all, just a long chat.")
    (shared / "2026-10-01 harbor lights old call.txt").write_text("Dana: Harbor Lights old plans we talked about.")
    res = scan([act, other], shared, since="2026-11-01")
    assert res["imported"]["harbor-lights"] == ["2026-12-01-Harbor-Lights-mgmt.txt"]
    assert res["imported"]["north-star"] == [] and res["unrouted"] == ["2026-12-03 random sync.txt"]
    assert scan([act, other], shared, since="2026-11-01")["imported"]["harbor-lights"] == []     # once only
    row = index(act)[0]
    assert row["gist"].startswith("Vinyl goes on pre-order") and row["attendees"] == ["Dana Reyes"]
    hits = search(act, "vinyl pre-order")
    assert hits and hits[0]["line"] == 1 and "how many to press" in hits[0]["text"]
    add_item(act, run_id="r", transcript=row["name"], kind="decision", what="Vinyl on pre-order first",
             quote="put the vinyl on pre-order first")
    add_item(act, run_id="r", transcript=row["name"], kind="action", what="Announce Chicago", owner="Sam",
             quote="Chicago announces next Tuesday at noon")
    block = context_block(act)
    assert "Recent calls:" in block and "Decided on calls:" in block and "(Sam) Announce Chicago" in block
    a = Agent(act.work, brain=brain([[tool("s", "search_calls", query="chicago announces")],
                                     [tool("d", "done", summary="Found the Chicago announce line on the Dec 1 call and quoted it.")]]),
              act=act, persona="marketing")
    assert a.run("when does Chicago announce?")
    sys0 = json.dumps(a.brain.client.calls[0]["system"])
    assert "From your calls" in sys0 and "Vinyl on pre-order first" in sys0
    res_txt = [e["result"]["content"] for e in a.log.events() if e["kind"] == "tool_result"][0]
    assert "next Tuesday at noon" in res_txt and ":2" in res_txt


def test_dreaming_learns_from_call_decisions(act):
    (act.work / "transcripts").mkdir(parents=True)
    (act.work / "transcripts" / "c.txt").write_text("Dana: We'll put the vinyl on pre-order first, that's the plan.\n")
    add_item(act, run_id="r", transcript="c.txt", kind="decision", what="Vinyl on pre-order first",
             quote="put the vinyl on pre-order first")
    out = '{"memory": ["- Said on a call: vinyl goes on pre-order first [c.txt]"], "skills": [], "gotchas": []}'
    fc = FakeClient([[{"type": "text", "text": out}]])
    res = dream(act.home, Brain(client=fc, model="fake"), act=act)
    payload = json.loads(fc.calls[0]["messages"][0]["content"][0]["text"])
    assert payload["call_decisions"][0]["call"] == "c.txt"
    assert "[c.txt]" in (act.home / "MEMORY.md").read_text() and res["memory_lines"] == 1
    assert dream(act.home, Brain(client=FakeClient([]), model="fake"), act=act)["runs"] == 0   # seen: no second pass
