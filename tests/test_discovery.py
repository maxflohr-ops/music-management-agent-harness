"""Only local, fictional listings with a specific match can become new leads."""
import json
from datetime import date

import pytest

from mimh.cli import main
from mimh.discovery import suggest
from mimh.records import read, record

HEADER = "profile,headliner,venue,market,show_date,support,tags,evidence,contact,observed\n"
LINE = "harbor-lights,Nine Islands,Music Hall,Lakeside,2027-01-10,open,piano|Amber Trail,poster 21,book@example.org,2026-12-14\n"
TODAY = date(2026, 12, 14)


@pytest.fixture
def profile(act, monkeypatch):
    monkeypatch.setattr("mimh.records.local_day", lambda a: TODAY)
    record(act, [{"kind": "insight", "id": "voice", "set": {
        "area": "creative", "name": "Piano ballads", "detail": "Amber Trail is a reference artist.",
        "stage": "confirmed", "date": "2026-12-11", "evidence": "Artist check 8"}}], today=TODAY)
    return act


def test_match_only_new_scoped_leads_and_replay(profile):
    book = read(profile)
    change, = suggest(book, HEADER + LINE * 2)
    assert change["kind"] == "opportunity"
    lead = change["set"]
    assert all(term in lead["fit"] for term in ("amber trail", "piano", "insight voice"))
    assert lead["stage"] == "lead" and lead["rating"] == "unassessed"
    assert lead["availability"] == "unknown" and lead["due"] == TODAY.isoformat()
    assert read(profile).revision == 1
    assert change["id"] == suggest(book, HEADER + LINE.replace("Nine Islands", "NINE  ISLANDS"))[0]["id"]
    record(profile, [change], expected=1, today=TODAY)
    assert suggest(read(profile), HEADER + LINE) == []
    assert not (profile.home / "outbox").exists()


@pytest.mark.parametrize(("start", "replacement"), [
    ("open", "filled"), ("open", "Announced Opener"), ("2027-01-10", "2026-12-11"),
    ("2026-12-14", "2026-12-06"), ("piano|Amber Trail", "pianola|Amber Trails|live|new"),
    ("piano|Amber Trail", "unknown"), ("piano|Amber Trail", ""),
    ("book@example.org", "agent@blocked.example"),
    ("Nine Islands", "Harbor Lights"),
])
def test_holds_without_verified_basis(profile, start, replacement):
    profile.rules["no_contact"] = ["blocked.example"]
    assert suggest(read(profile), HEADER + LINE.replace(start, replacement)) == []


@pytest.mark.parametrize("other", ["", "harbor-lights / other", "other"])
def test_wrong_or_ambiguous_profile_fails_whole_batch(profile, other):
    with pytest.raises(ValueError, match="profile"):
        suggest(read(profile), HEADER + LINE + LINE.replace("harbor-lights", other))
    assert read(profile).revision == 1


def test_hypotheses_and_conflicting_preferences_are_held(profile):
    change = {"kind": "insight", "id": "second", "set": {
        "area": "creative", "name": "Piano ballads", "detail": "Prefer synth arrangements.",
        "stage": "confirmed", "date": "2026-12-12", "evidence": "Artist check 12"}}
    record(profile, [change], today=TODAY)
    assert suggest(read(profile), HEADER + LINE) == []
    change["id"] = "potential"
    change["set"].update(stage="hypothesis", name="Audience", detail="Piano covers may fit.")
    record(profile, [change], today=TODAY)
    assert suggest(read(profile), HEADER + LINE) == []


def test_conflicting_or_stale_information_and_focus(profile):
    assert not suggest(read(profile), HEADER + LINE + LINE.replace("open", "filled"))
    record(profile, [{"kind": "insight", "id": "voice", "edit": True, "set": {
        "due": TODAY.isoformat(), "evidence": "Observation needs a fresh review"}}], today=TODAY)
    assert not suggest(read(profile), HEADER + LINE)
    profile.focus = ["Avoid piano ballads"]
    assert not suggest(read(profile), HEADER + LINE)
    profile.focus = ["Book piano showcases"]
    change, = suggest(read(profile), HEADER + LINE.replace("open", "unknown").replace("2026-12-14", ""))
    assert "artist focus" in change["set"]["fit"]
    assert "Support unconfirmed" in change["set"]["notes"] and "import date" in change["set"]["notes"]


def test_cli_requires_current_preview(profile, tmp_path, capsys):
    path = tmp_path / "dates.csv"
    path.write_text(HEADER + LINE)
    cmd = ["-a", profile.slug, "discover", str(path)]
    assert main(cmd) == 0
    preview = json.loads(capsys.readouterr().out)
    assert not preview["saved"] and read(profile).revision == 1
    path.write_text(HEADER + LINE.replace("poster 21", "poster 25"))
    assert main(cmd + ["--commit", preview["digest"]]) == 2
    assert read(profile).revision == 1
    path.write_text(HEADER + LINE)
    assert main(cmd + ["--commit", preview["digest"]]) == 0
    assert read(profile).revision == 2
    assert main(cmd + ["--commit", preview["digest"]]) == 2
    assert read(profile).revision == 2


def test_fresh_support_change_flags_existing_show_once(profile):
    original = LINE.replace("piano|Amber Trail", "piano ballad")
    change, = suggest(read(profile), HEADER + original)
    record(profile,[change],today=TODAY)
    later = original.replace("open","New opener").replace("poster 21","listing 22")
    assert suggest(read(profile),HEADER+later.replace("2026-12-14",""))==[]
    assert suggest(read(profile),HEADER+later.replace("Nine Islands","Different Band"))==[]
    check, = suggest(read(profile),HEADER+later)
    assert check["id"]==change["id"] and check["edit"]
    record(profile,[check],today=TODAY)
    row, = read(profile).all("opportunity")
    assert row["disputed"]=="yes" and "New opener" in row["notes"]
    assert not suggest(read(profile),HEADER+later)
