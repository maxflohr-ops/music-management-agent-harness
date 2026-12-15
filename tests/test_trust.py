"""Artist boundaries, real evidence and signal hygiene. All data stays in tmp_path."""
import json
import os
from datetime import date

import pytest

from mimh import Agent, EventLog
from mimh.act import Act, new_act
from mimh.calls import index, scan, search
from mimh.checkin import wins
from mimh.cli import main
from mimh.desks import metacheck
from mimh.sources import pull
from mimh.sources.base import save, snapshot
from mimh.store import LocalStore
from mimh.threads import add_item, ingest_meeting, items
from test_core import brain, tool


def configure(a, *words, folder=""):
    a.sources["calls"] = {"match": list(words), "folder": str(folder)}
    (a.root / "act.json").write_text(a.to_json())


def test_ambiguous_calls_are_held_even_on_single_artist_scans(acts, act, tmp_path, monkeypatch, capsys):
    other = new_act("north-star", "North Star", "Lee", base=acts)
    configure(act, "harbor lights")
    configure(other, "north star")
    d = tmp_path / "shared"
    d.mkdir()
    (d / "split.txt").write_text("Harbor Lights wants a change to the private North Star deal. Hold this for review.")
    (d / "missing.txt").write_text("Harbor Lightship is a word but shouldn't route this meeting.")
    monkeypatch.setenv("MIMH_CALLS_DIR", str(d))
    res = scan([act, other])
    assert res["ambiguous"] == [["split.txt", [act.slug, other.slug]]]
    assert res["unrouted"] == ["missing.txt"]
    assert main(["-a", act.slug, "calls", "scan"]) == 0
    assert "ambiguous" in capsys.readouterr().out
    assert main(["-a", act.slug, "pull", "--only", "spotify_for_artists"]) == 0
    assert not index(act) and not index(other)
    assert not search(act, "private")


def test_nested_folder_does_not_leak_and_duplicate_ownership_holds(acts, act, tmp_path):
    other = new_act("north-star", "North Star", "Lee", base=acts)
    folder = tmp_path / "shared"
    private = folder / "private"
    private.mkdir(parents=True)
    configure(act, "lights", folder=private)
    configure(other, "star")
    (private / "star.txt").write_text("This call mentions a star but belongs only to the owner of this folder.")
    (folder / "star-copy.txt").symlink_to(private / "star.txt")
    scan([act, other], folder)
    assert len(index(act)) == 1 and not index(other)
    configure(other, "star", folder=private)
    res = scan([other, act], folder)
    assert res["ambiguous"] and not index(other)


def test_transcript_edits_never_replace_the_evidence(act):
    d = act.work / "imports/calls"
    d.mkdir(parents=True)
    p = d / "call.json"
    m = {"title": "Status", "start": "2026-01-01", "transcript":
         "Renée: I will reserve the studio for take two on 2026-01-08."}
    p.write_text(json.dumps(m))
    old = scan([act])["imported"][act.slug][0]
    stamp = p.stat().st_mtime
    os.utime(p, (stamp + 5, stamp + 5))
    assert not scan([act])["imported"][act.slug]
    p.write_text(json.dumps({**m, "transcript": m["transcript"].replace("two", "six")}))
    os.utime(p, (stamp, stamp))
    new = scan([act])["imported"][act.slug][0]
    assert new != old and len(index(act)) == 2
    assert search(act, "Renée two")[0]["call"] == old
    assert search(act, "Renée six")[0]["call"] == new
    assert not scan([act])["imported"][act.slug]


def test_line_and_date_support_and_repeat_guard(act):
    t = ingest_meeting(act, {"title": "Call", "transcript":
        "Renée: I will reserve the studio for take two on 2026-01-08.\nJay: I will finish the mix."})
    args = dict(transcript=t, kind="action", what="Reserve studio", owner="Renée",
                quote="reserve the studio for take two", due="2026-01-08", run_id="a")
    for change in ({"owner": "Jay"}, {"due": "2026-02-30"}, {"due": "2026-01-09"},
                   {"quote": "08. Jay: I will finish"}, {"what": "  "}):
        assert add_item(act, **{**args, **change}).startswith("refused")
    assert "quote checked" in add_item(act, **args)
    add_item(act, **{**args, "run_id": "b"})
    assert len(items(act)) == 1 and items(act)[0]["line"] == 1
    assert items(act)[0]["due_basis"] == "explicit"
    assert "refused" in add_item(act, **{**args, "owner":"Jay", "quote":"I will finish the mix"})


def test_act_dispatch_checks_permissions_even_for_unadvertised_tools(act, tmp_path):
    a = Agent(act.work, act=act, persona="royalty", brain=brain([]), web=False)
    assert "bash" not in [x["name"] for x in a.tools]
    for request in [tool("x", "draft_email", to="a@example.org", subject="x", body="x", source="mail"),
                    tool("x", "browse", url="https://example.org"), tool("x", "bash", command="echo no"),
                    tool("x", "read_file", path=".mimh/store/approvals.jsonl"),
                    *[tool("x", "write_file", path=p, content="no") for p in
                      ("AGENTS.md", ".mimh/notes.jsonl", "transcripts/a.txt", "imports/calls/a.txt",
                       "dashboard.html", "reports/../.mimh/approvals.md", "x.sh")]]:
        assert a._call(request).get("is_error"), request
    assert not LocalStore(act.home, act).approvals()
    assert "wrote" in a._call(tool("x", "write_file", path="reports/check.md", content="yes"))["content"]
    with pytest.raises(ValueError):
        Act.load("../harbor-lights")
    with pytest.raises(ValueError):
        EventLog(tmp_path, "../foreign")


def test_only_real_inputs_can_be_decisions(act):
    st = LocalStore(act.home, act)
    st.log_run(run_id="test", task="pick", status="waiting_on_manager", summary="", evidence="", records=[],
               trigger="Manual", call={"question":"Which?", "options":["A", "B"]}, gotcha=False)
    item = st.approvals()[0]
    for ans in ("", "  ", "d"):
        with pytest.raises(ValueError):
            st.record_answer(item["id"], ans, by="Dana")
    assert st.approvals()[0]["status"] == "pending"
    assert st.record_answer(item["id"], "b", by="Dana")["answer"] == "b) B"


def test_checkin_keeps_sources_straight(act):
    s = snapshot("youtube", "YouTube")
    s["alerts"] = [{"kind":"youtube_green", "title":"Time is in the green on YouTube",
                    "detail":"120 views per hour", "as_of": date.today().isoformat()}]
    save(act.home, s)
    assert "YouTube" in wins(act)[0] and "TikTok" not in wins(act)[0]
    s["pulled_at"] = 1
    save(act.home, s)
    assert not wins(act)


def test_youtube_outages_corrections_and_real_windows(act):
    act.sources["youtube"] = {"videos":[{"title":"Song","id":"AAAAAAAAAAA"}]}
    start = 1_797_000_000
    def read(h, count):
        def get(ids):
            return {"items":[{"id":vid, "statistics":{"viewCount":str(count)}} for vid in ids]}
        return pull(act, only=["youtube"], youtube={"get":get, "now":start+h*3600})["youtube"]
    read(0, 100)
    snap = read(1, 200)
    assert snap["alerts"] and snap["tables"]["watch"]["rows"][0][4] is None
    assert read(2, 160)["tables"]["watch"]["rows"][0][2] is None
    assert not read(11, 4000)["alerts"]
    assert read(12, 4100)["alerts"]
    assert not read(12, 4100)["alerts"]
    assert read(24, 4500)["tables"]["watch"]["rows"][0][4] is not None


def test_all_target_ids_and_persistent_alert_key(act):
    vids = [{"id": f"{i:011d}", "title": "Same title"} for i in range(63)]
    act.sources["youtube"] = {"videos": vids + [vids[0]]}
    def read(h, winner):
        def get(ids):
            assert len(ids) <= 50
            return {"items":[{"id":vid, "statistics":{"viewCount":str(200 if vid in winner else 0)}} for vid in ids]}
        return pull(act, only=["youtube"], youtube={"get":get, "now":1797000000+h*3600})["youtube"]
    assert len(read(0, [])["tables"]["watch"]["rows"]) == 63
    alerts = read(1, [vids[1]["id"],vids[60]["id"]])["alerts"]
    assert len({a["target_id"] for a in alerts}) == 2
    assert not read(2, [vids[1]["id"],vids[60]["id"]])["alerts"]


@pytest.mark.parametrize("bad", ["", "title,isrc,writers,splits\n",
    *[f"title,isrc,writers,splits\nTrack,USRC12600001,A; B,{x}\n" for x in
      ("NaN;100", "-10;110", "99;1.001", "100;0", "50;;50")],
    "title,isrc,writers,splits\n,USRC12600001,A,100\n",
    "title,isrc,writers,splits\nTrack,USRC12600001,A; A,50;50\n"])
def test_catalog_rejects_empty_or_impossible_inputs(bad):
    assert metacheck(bad)["blocks"] >= 1


def test_new_local_cli_files_are_private_and_existing_folder_is_never_reused(acts,act):
    import stat
    assert stat.S_IMODE(act.root.stat().st_mode)&0o077==0
    assert stat.S_IMODE((act.root/"act.json").stat().st_mode)&0o077==0
    path=acts/"incoming"
    path.mkdir()
    (path/"INTAKE.md").write_text("Custom notes")
    with pytest.raises(FileExistsError):
        new_act("incoming","Other","Someone",base=acts)
    assert (path/"INTAKE.md").read_text()=="Custom notes"


def test_manager_snapshot_cannot_be_written_into_client_or_agent_files(acts,act):
    from mimh.desk import write
    other=new_act("other","Other","Someone",base=acts)
    for dest in (other.work/"dashboard.html",act.work/"reports"/"all.html",other.root/"artist-update.html"):
        with pytest.raises(ValueError,match="outside artist workspaces"):
            write([act,other],dest)
        assert not dest.exists()


def test_private_exports_cannot_overwrite_updates_or_another_profile(acts, act, tmp_path):
    other = new_act("other", "Other", "Someone", base=acts)
    profile = ["-a", act.slug]
    assert main([*profile, "artist-update", "--note", "Only this update"]) == 0
    update = act.root / "artist-update.html"
    before = update.read_bytes()
    assert main([*profile, "dashboard", "--out", str(update)]) == 2
    assert update.read_bytes() == before
    for command, path in [
        ([*profile, "artist-update"], other.root / "artist-update.html"),
        ([*profile, "dashboard"], other.work / "dashboard.html"),
        ([*profile, "dashboard"], act.work / "reports" / "backstage.html"),
        ([*profile, "desk"], other.root / "manager.html"),
        ([*profile, "ledger"], other.root / "ledger.csv"),
        ([*profile, "ledger"], act.work / "imports" / "spotify" / "money.csv"),
        (["calendar"], other.root / "all.ics"),
        (["vault"], other.root / "PrivateVault"),
        ([*profile, "vault"], other.root / "PrivateVault"),
        (["desk"], other.root / "Vault" / "Attachments" / "team.html"),
        (["desk"], acts / "Vault" / "Attachments" / "update.html"),
    ]:
        assert main([*command, "--out", str(path)]) == 2
        assert not path.exists()
    assert main([*profile, "dashboard"]) == 0
    assert (act.work / "dashboard.html").is_file()
    assert main([*profile, "ledger", "--out", str(tmp_path / "team.csv")]) == 0
    assert main([*profile, "desk", "--out", str(act.root / "local.html")]) == 0
    assert (act.root / "local.html").is_file()


def test_statement_export_stays_with_selected_profile(acts, act, tmp_path):
    other = new_act("other", "Other", "Someone", base=acts)
    statement = tmp_path / "test.csv"
    statement.write_text("title,isrc,period,store,earnings,currency\nNight,,2026-09,Store,2,USD\n")
    destination = other.root / "exceptions.csv"
    request = ["-a", act.slug, "royalties", str(statement), "--exceptions", str(destination), "--save"]
    assert main(request) == 2
    assert not destination.exists() and not (act.root / "royalty-reviews").exists()
