"""Soundcharts against a fake API, and the fan page tracker against fictional Chartex exports. No network."""
import json
import os
import time
from datetime import date, timedelta

import pytest

from mimh.cli import main
from mimh.dashboard import build
from mimh.loop import act_tools
from mimh.sources import load, pull, read_view, signal_board, source_state
from mimh.sources.fan_pages import add_page, handle_key, parse_rows, read
from mimh.sources.soundcharts import pull as sc_pull

UUID = "11e81bcc-9c1c-ce38-b96b-a0369fe50396"
TODAY = date(2027, 1, 10)


def _d(days_ago, today=None):
    return ((today or date.today()) - timedelta(days=days_ago)).isoformat()


def write_fan_pages(act, today=None, name="chartex-fan-pages.csv"):
    d = act.root / "fan-pages"
    d.mkdir(exist_ok=True)
    (d / name).write_text(
        "Account,Platform,Country,Followers,Followers 7d,Median Views,Engagement Rate,Last Post,Email\n"
        f"@harborlights.daily,TikTok,US,112K,+2.4K,171K,9.8%,{_d(0, today)},daily@fans.example\n"
        f"@harborlights.br,TikTok,BR,41K,+2.4K,58K,11.4%,{_d(1, today)},\n"
        f"@hl.archive,Instagram,US,1.2M,-800,22K,0.6%,{_d(150, today)},\n"
        f"@nightswim.edits,TikTok,UK,108K,+310,4.1K,1.2%,,\n"
        "Harbor Lights Fan Club!,TikTok,US,5K,,1K,,,\n")
    (d / "creates-by-fan-pages.csv").write_text(
        "Date,Creates By Fan Pages\n" + "".join(f"{_d(13 - i, today)},{v}\n" for i, v in
                                               enumerate([1, 0, 2, 1, 2, 1, 2, 3, 5, 5, 8, 11, 13, 16])))
    return d


def configure(act, **sources):
    raw = json.loads((act.root / "act.json").read_text())
    raw["sources"].update(sources)
    (act.root / "act.json").write_text(json.dumps(raw))
    act.sources.update(sources)


# ---------------- Soundcharts ----------------
def fake_soundcharts(calls):
    def get(path, **q):
        calls.append((path, q))
        if path.endswith("/streaming/spotify/listening"):
            return {"items": [{"date": f"2027-01-{d:02d}T00:00:00+00:00", "value": 50000 + d * 100} for d in range(1, 11)]}
        if path.endswith("/audience/instagram"):
            raise RuntimeError("Provider request returned HTTP 403. Check credentials and permissions.")
        if path.endswith("/audience/youtube"):   # likes only: followers stay unknown, never substituted
            return {"items": [{"date": "2027-01-09T00:00:00+00:00", "likeCount": 900}]}
        if path.endswith("/audience/tiktok"):     # a gap on the 3rd: no reading seven days before the 10th
            return {"items": [{"date": f"2027-01-{d:02d}T12:00:00+00:00", "followerCount": 2000 + d}
                              for d in range(1, 11) if d != 3]}
        return {"items": [{"date": f"2027-01-{d:02d}T00:00:00+00:00", "followerCount": 1000 + d} for d in range(1, 11)]}
    return get


def test_soundcharts_reads_followers_and_listeners_without_guessing(act):
    calls = []
    cfg = {"artist_uuid": UUID, "platforms": ["spotify", "TikTok", "instagram", "youtube", "spotify", "bad code!"]}
    snap = sc_pull(act, cfg, get=fake_soundcharts(calls), today=TODAY)
    assert snap["ok"], snap
    assert calls[0] == (f"/api/v2/artist/{UUID}/audience/spotify",
                        {"startDate": "2026-12-13", "endDate": "2027-01-10", "limit": 100})
    assert [c[0].rsplit("/", 1)[1] for c in calls] == ["spotify", "tiktok", "instagram", "youtube", "listening"]
    k = snap["kpis"]
    assert k["audience_spotify"]["value"] == 1010 and k["audience_spotify"]["as_of"] == "2027-01-10"
    assert k["audience_tiktok"]["value"] == 2010 and k["spotify_listeners"]["value"] == 51000
    assert "audience_youtube" not in k and "audience_instagram" not in k
    rows = {r[0]: r for r in snap["tables"]["audience"]["rows"]}
    assert rows["Spotify followers"][2] == "+0.7%"        # 1010 against 1003 on 2027-01-03
    assert rows["TikTok followers"][2] == "–"            # no reading on the 3rd: change unknown
    assert rows["Spotify monthly listeners"][1:] == [51000, "+1.4%", "2027-01-10"]
    notes = " ".join(snap["notes"])
    assert "HTTP 403" in notes and "No YouTube follower counts" in notes and "bad code" in notes


def test_soundcharts_config_and_credentials_fail_soft(act, monkeypatch):
    assert "artist_uuid" in sc_pull(act, {})["error"]
    assert "UUID" in sc_pull(act, {"artist_uuid": "harbor-lights"})["error"]
    monkeypatch.delenv("SOUNDCHARTS_APP_ID", raising=False)
    monkeypatch.delenv("SOUNDCHARTS_API_KEY", raising=False)
    assert "SOUNDCHARTS_APP_ID" in sc_pull(act, {"artist_uuid": UUID})["error"]
    act.sources["soundcharts"] = {"artist_uuid": UUID, "days": 400}
    snap = pull(act, only=["soundcharts"], soundcharts={"get": fake_soundcharts([])})["soundcharts"]
    assert not snap["ok"] and "between 1 and 90" in snap["error"]
    failing = lambda path, **q: (_ for _ in ()).throw(RuntimeError("Provider response unavailable (URLError)"))  # noqa: E731
    snap = sc_pull(act, {"artist_uuid": UUID, "platforms": ["tiktok"]}, get=failing, today=TODAY)
    assert not snap["ok"] and "No Soundcharts audience" in snap["error"] and len(snap["notes"]) == 2


def test_soundcharts_old_readings_are_stale(act):
    act.sources["soundcharts"] = {"artist_uuid": UUID, "platforms": ["spotify"]}
    pull(act, only=["soundcharts"], soundcharts={"get": fake_soundcharts([]), "today": TODAY})
    snap = load(act.home)["soundcharts"]
    assert source_state("soundcharts", snap, date(2027, 1, 12), time.time()) == "current"
    assert source_state("soundcharts", snap, date(2027, 1, 30), time.time()) == "stale"


# ---------------- fan page tracker ----------------
def test_fan_pages_rank_by_median_views_and_keep_unknowns(act):
    write_fan_pages(act)
    configure(act, fan_pages={"active_days": 30})
    snap = pull(act, only=["fan_pages"])["fan_pages"]
    assert snap["ok"], snap
    rows = snap["tables"]["pages"]["rows"]
    assert [r[0] for r in rows] == ["@harborlights.daily", "@harborlights.br", "@nightswim.edits", "@hl.archive"]
    assert rows[2][7:9] == ["–", "unknown"] and rows[3][8] == "inactive"   # no last post is not inactive
    assert rows[3][3] == 1_200_000                                         # 1.2M followers, still last
    assert rows[0][9] == "email" and rows[1][9] == "–"
    assert snap["kpis"]["fan_pages"]["value"] == 4 and snap["kpis"]["active"]["value"] == 2
    assert "1 with no readable last post" in snap["kpis"]["active"]["note"]
    assert snap["kpis"]["fanpage_videos_7d"]["value"] == 61
    assert "1 rows without a usable handle" in " ".join(snap["notes"])
    rising = [a for a in snap["alerts"] if a["kind"] == "fanpage_rising"]
    assert [a["title"] for a in rising] == ["@harborlights.br gained 2,400 followers in 7 days"]
    assert "cannot show why" in rising[0]["detail"] and "viral" not in rising[0]["detail"].lower()
    view = read_view(act.home, "fan_pages")
    assert "daily@fans.example" not in view and "@harborlights.daily" in view    # agents never see addresses


def test_median_and_views_columns_win_over_the_7_day_change(act):
    from mimh.sources.fan_pages import _columns
    assert _columns(["Handle", "Followers", "Median Views (7d)"]) == {"handle": "Handle", "followers": "Followers",
                                                                       "median_views": "Median Views (7d)"}
    assert "change_7d" not in _columns(["Name", "Followers", "Median views", "Avg views last week"])
    assert _columns(["Account", "Followers 7d", "Median Views"])["change_7d"] == "Followers 7d"
    d = act.root / "fan-pages"
    d.mkdir()
    (d / "export.csv").write_text("Handle,Platform,Followers,Median Views (7d),Avg views last week,Last Post\n"
                                  f"@reef.edits,TikTok,40K,12K,90K,{_d(1)}\n")
    configure(act, fan_pages={})
    snap = pull(act, only=["fan_pages"])["fan_pages"]
    assert snap["tables"]["pages"]["rows"][0][4:6] == [None, 12_000]                       # no change, median read
    assert not snap["alerts"]                                                              # no false growth alert


def test_under18_deletes_the_address_from_the_exports_too(act, capsys):
    d = write_fan_pages(act)
    (d / "ig.csv").write_bytes(b"\xef\xbb\xbfAccount;Platform;Contact Email;Median Views\r\n"
                               b"@harborlights.daily;Instagram;\"daily@fans.example\";3K\r\n@reef.edits;TikTok;reef@fans.example;2K\r\n")
    os.chmod(d / "ig.csv", 0o640)
    assert main(["-a", act.slug, "fanpages", "under18", "@HarborLights.Daily"]) == 0
    assert "contact details were deleted" in capsys.readouterr().out
    main_csv = (d / "chartex-fan-pages.csv").read_text()
    assert "daily@fans.example" not in main_csv and "@harborlights.daily,TikTok,US,112K" in main_csv
    ig = (d / "ig.csv").read_bytes()
    assert ig.startswith(b"\xef\xbb\xbf") and b"\r\n" in ig and b"daily@fans.example" not in ig
    assert b"reef@fans.example" in ig and oct((d / "ig.csv").stat().st_mode & 0o777) == "0o640"
    flag = next(r for r in json.loads((d / "pages.json").read_text()) if r.get("under18"))
    assert "daily@fans.example" not in json.dumps(flag) and len(flag["email_sha256"]) == 1   # a hash, never the address
    assert not list(d.glob("*.tmp"))
    from mimh.outreach import add_creator, targets
    add_creator(act, "@daily.again", lane="edits", email="Daily@Fans.example", source="bio")   # another handle
    assert targets(act) == []


def test_relative_dates_read_against_the_export_date():
    rows, skipped = parse_rows(["Username", "Followers", "Median views", "Activity"],
                               [{"Username": "foo", "Followers": "1.5M", "Median views": "12K", "Activity": "3 days ago"},
                                {"Username": "bar", "Followers": "-5", "Median views": "", "Activity": "04/05/2026"},
                                {"Username": "baz", "Followers": "1K", "Median views": "1K", "Activity": "13/05/2026"}],
                               date(2027, 1, 10), "export")
    assert skipped == 0
    assert rows[0]["followers"] == 1_500_000 and rows[0]["median_views"] == 12_000
    assert rows[0]["last_post"] == "2027-01-07" and rows[0]["handle"] == "@foo"
    assert rows[1]["followers"] is None and rows[1]["last_post"] is None     # ambiguous day and month stay unknown
    assert rows[2]["last_post"] == "2026-05-13"
    assert handle_key("https://www.tiktok.com/@HarborLights.Daily") == "@harborlights.daily"
    with pytest.raises(ValueError):
        handle_key("Harbor Lights Fan Club!")


def test_old_exports_go_stale_and_never_lend_numbers(act):
    d = write_fan_pages(act, today=date.today() - timedelta(days=20), name="fans-old.csv")
    old = d / "fans-old.csv"
    stamp = time.time() - 20 * 86400
    os.utime(old, (stamp, stamp))
    (d / "creates-by-fan-pages.csv").unlink()
    configure(act, fan_pages={})
    snap = pull(act, only=["fan_pages"])["fan_pages"]
    assert snap["kpis"]["fan_pages"]["as_of"] == _d(20)                       # the file's date, not today
    assert source_state("fan_pages", snap, date.today(), time.time()) == "stale"
    assert signal_board({"fan_pages": snap}, date.today(), time.time())[0] == []
    # A newer export without the 7-day change leaves it unknown instead of reusing the old figure.
    (d / f"fans-{_d(0)}.csv").write_text("Account,Platform,Followers,Followers 7d,Median Views,Last Post\n"
                                         f"@harborlights.br,TikTok,43K,,60K,{_d(0)}\n")
    br = next(p for p in read(act)["pages"] if p["handle"] == "@harborlights.br")
    assert br["followers"] == 43_000 and br["change_7d"] is None and br["as_of"] == _d(0)


def test_fan_page_videos_with_gaps_or_conflicts_stay_unknown(act):
    d = act.root / "fan-pages"
    d.mkdir()
    (d / "a.csv").write_text("Date,Creates By Fan Pages\n" + "".join(f"{_d(9 - i)},{i}\n" for i in range(10) if i != 6))
    configure(act, fan_pages={})
    snap = pull(act, only=["fan_pages"])["fan_pages"]
    assert not snap["ok"] and "fanpage_videos_7d" not in snap["kpis"]
    assert "complete week" in " ".join(snap["notes"])
    (d / "a.csv").write_text("Date,Creates By Fan Pages\n" + "".join(f"{_d(9 - i)},{i}\n" for i in range(10)))
    (d / "b.csv").write_text(f"Date,Creates By Fan Pages\n{_d(0)},99\n")
    data = read(act)
    assert dict(map(tuple, data["series"]))[_d(0)] is None and "differ" in " ".join(data["notes"])


def test_contacts_need_a_source_and_under18_pages_leave_every_list(act, capsys):
    write_fan_pages(act)
    configure(act, fan_pages={})
    with pytest.raises(ValueError, match="source"):
        add_page(act, "@reef.edits", "TikTok", email="reef@fans.example")          # a guess never goes in
    with pytest.raises(ValueError, match="platform"):
        add_page(act, "@reef.edits", email="reef@fans.example", source="bio")
    row = add_page(act, "Reef.Edits", "tiktok", email="reef@fans.example", source="TikTok bio link", median_views="9K")
    assert row["handle"] == "@reef.edits" and row["platform"] == "TikTok" and row["median_views"] == 9000
    later = add_page(act, "@reef.edits", "TikTok", country="AU", today=date.today() + timedelta(days=3))
    assert later["as_of"] == row["as_of"] and later["median_views"] == 9000   # a contact edit never re-dates numbers
    pull(act, only=["fan_pages"])
    assert "@harborlights.br" in read_view(act.home, "fan_pages")
    assert main(["-a", act.slug, "fanpages", "under18", "@HarborLights.BR"]) == 0
    # The saved snapshot is rebuilt at once, before any new pull.
    snap = load(act.home)["fan_pages"]
    text = json.dumps(snap)
    assert "harborlights.br" not in text and snap["kpis"]["fan_pages"]["value"] == 4 and not snap["alerts"]
    assert "1 flagged under 18" in " ".join(snap["notes"])
    with pytest.raises(ValueError, match="under 18"):
        add_page(act, "@harborlights.br", "TikTok", email="br@fans.example", source="bio")
    # The flag covers every platform and survives a re-import and a hand edit in another case.
    write_fan_pages(act, name="again.csv")
    (act.root / "fan-pages" / "ig.csv").write_text("Account,Platform,Median Views\n@HarborLights.BR,Instagram,1K\n")
    path = act.root / "fan-pages" / "pages.json"
    saved = json.loads(path.read_text())
    flagged = next(r for r in saved if r.get("under18"))
    assert set(flagged) == {"handle", "under18", "as_of"}                        # no contact kept
    flagged["handle"] = "@HarborLights.BR"
    path.write_text(json.dumps(saved))
    assert all(p["handle"] != "@harborlights.br" for p in read(act)["pages"])
    capsys.readouterr()
    assert main(["-a", act.slug, "fanpages"]) == 0
    out = capsys.readouterr().out
    assert "harborlights.br" not in out and "1 flagged under 18" in out and "@reef.edits" in out
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    # A damaged file stops the tracker instead of letting a flagged page back in.
    path.write_text("{not json")
    snap = pull(act, only=["fan_pages"])["fan_pages"]
    assert not snap["ok"] and "pages.json" in snap["error"] and not snap["tables"]


def test_cli_dashboard_and_agent_tool(act, capsys):
    write_fan_pages(act)
    configure(act, fan_pages={}, soundcharts={"artist_uuid": UUID, "platforms": ["spotify"]})
    snaps = pull(act, only=["fan_pages", "soundcharts"], soundcharts={"get": fake_soundcharts([]), "today": date.today()})
    assert snaps["soundcharts"]["ok"]
    assert main(["-a", act.slug, "pull", "--only", "fan_pages", "--no-calls"]) == 0
    out = capsys.readouterr().out
    assert "Fan pages" in out and "SPIKE: @harborlights.br gained 2,400 followers" in out
    assert main(["-a", act.slug, "fanpages", "add", "@x.y"]) == 2                 # platform required
    page = build(act)
    for want in ("Fan pages by median views", "Fan pages tracked", "↑ fan page growing",
                 "Audience by platform (Soundcharts)", "Spotify monthly listeners · Soundcharts",
                 "Fan-page videos per day · Chartex fan pages"):
        assert want in page, want
    assert "daily@fans.example" not in page
    tool = next(t for t in act_tools(act, "marketing") if t["name"] == "read_metrics")
    assert {"soundcharts", "fan_pages"} <= set(tool["input_schema"]["properties"]["source"]["enum"])


def test_linked_fan_pages_folder_is_refused(act, tmp_path):
    elsewhere = tmp_path / "shared"
    elsewhere.mkdir()
    (act.root / "fan-pages").symlink_to(elsewhere)
    configure(act, fan_pages={})
    assert not pull(act, only=["fan_pages"])["fan_pages"]["ok"]
    from mimh.act import Act
    with pytest.raises(ValueError, match="linked"):
        Act.load(act.slug, act.root.parent)
