"""An artist gets a separate document, never a filtered manager desk."""
import json
import os
from datetime import timedelta

import pytest
from playwright.sync_api import sync_playwright

from mimh import portal
from mimh.act import new_act
from mimh.cli import main
from mimh.exports import check_export
from mimh.records import local_day, read, record


def _draft(act, key="mix", **overrides):
    fields = {"name": "New mix", "message": "The first master is ready.",
              "expires": str(local_day(act) + timedelta(days=14)),
              "evidence": "Private request 13579", **overrides}
    return {"kind": "bulletin", "id": key, "set": fields}


def _edit(key="mix", **overrides):
    return {"kind": "bulletin", "id": key, "edit": True,
            "set": {"stage": "visible", "evidence": "Private review 88393", **overrides}}


def _clear(act, key="mix", **overrides):
    record(act, [_draft(act, key, **overrides)])
    record(act, [_edit(key)])


def test_only_separately_reviewed_wording_can_be_included(act):
    due = str(local_day(act) + timedelta(days=2))
    with pytest.raises(ValueError, match="draft"):
        record(act, [_draft(act, stage="visible")])
    with pytest.raises(ValueError, match="separate change"):
        record(act, [_draft(act), _edit()])
    record(act, [_draft(act, due=due)])
    assert portal.board(read(act), local_day(act)) == []
    for delta in ({"name": "Replacement"}, {"due": ""}, {"message": "Wrong text"},
                  {"section": "decision"}, {"expires": due}, {"evidence": "private  request 13579"}):
        with pytest.raises(ValueError, match="draft|separate review"):
            record(act, [_edit(**delta)])
    record(act, [_edit()])
    assert "first master" in portal.build(act, expected=2)
    with pytest.raises(ValueError, match="journal has changed"):
        portal.write(act, expected=1)
    with pytest.raises(ValueError, match="draft"):
        record(act, [_edit(message="Wrong text")])
    record(act, [_edit(stage="draft", message="Revised master")])
    assert "first master" not in portal.build(act) and "Revised master" not in portal.build(act)
    record(act, [_edit(evidence="Revised copy reviewed 341")])
    assert "Revised master" in portal.build(act)


def test_expiry_uses_profile_day_and_omits_past_events(act):
    now = local_day(act)
    with pytest.raises(ValueError, match="upcoming event"):
        record(act, [_draft(act, section="upcoming")])
    with pytest.raises(ValueError, match="expiry"):
        _clear(act, "expired", expires=str(now - timedelta(days=1)))
    with pytest.raises(ValueError, match="event has passed"):
        _clear(act, "earlier", section="upcoming", due=str(now - timedelta(days=1)))
    with pytest.raises(ValueError, match="expiry"):
        _clear(act, "absent", expires="")
    _clear(act, "a", name="Last day", expires=str(now))
    _clear(act, "b", name="This evening", section="upcoming", due=str(now))
    _clear(act, "c", name="Next week", section="upcoming", due=str(now + timedelta(days=7)))
    book = read(act)
    assert [x["name"] for x in portal.board(book, now)] == ["This evening", "Next week", "Last day"]
    assert [x["name"] for x in portal.board(book, now + timedelta(days=1))] == ["Next week"]
    assert not portal.board(book, now + timedelta(days=15))


def test_cli_and_file_exclude_private_context_and_other_artists(act, capsys):
    other = new_act("orchid", "Orchid", "Pat", base=act.root.parent)
    _clear(other, name="Other artist 462")
    record(act, [_draft(act, "notes", name="Draft 333"), {
        "kind": "task", "set": {"owner": "Maya", "name": "Staff task 219", "evidence": "Task log 331"},
    }])
    path = act.root / "portal.html"
    assert main(["portal"]) != 0
    capsys.readouterr()
    call = ["-a", act.slug]
    assert not main([*call, "record", "bulletin", "--id", "private-id-95", "--name", "Artwork",
                     "--message", "Pick a color.", "--section", "decision",
                     "--expires", str(local_day(act)), "--evidence", "Private request 13579"])
    assert not main([*call, "record", "bulletin", "--update", "private-id-95",
                     "--stage", "visible", "--evidence", "Private review 88393"])
    capsys.readouterr()
    assert not main([*call, "portal", "--preview"])
    preview = json.loads(capsys.readouterr().out)
    assert preview == {"artist": act.act, "as_of": str(local_day(act)), "items": [
        {"section": "decision", "name": "Artwork", "message": "Pick a color.", "due": ""}]}
    assert not path.exists()
    assert not main([*call, "portal"])
    body = path.read_text()
    assert "Pick a color." in body and act.act in body
    for text in ("Private request 13579", "Private review 88393", "private-id-95", "Draft 333",
                 "Staff task 219", "Other artist 462", "Orchid", "Dana Reyes", "Night Swim",
                 "dana@harbormgmt.example", "harbor-lights", "<script", "href=\"http", "clearance"):
        assert text not in body
    assert path.stat().st_mode & 0o077 == 0
    record(act, [_edit("private-id-95", stage="draft", evidence="Withdrawal 723")])
    assert "Pick a color." in path.read_text()
    assert portal.write(act) == path and "Pick a color." not in path.read_text()


def test_changed_content_or_artist_invalidates_visibility(act):
    _clear(act)
    b = read(act)
    b.get("bulletin", "mix")["message"] = "Never reviewed"
    assert not portal.board(b, local_day(act))
    b = read(act)
    b.act.act = "Someone Else"
    assert not portal.board(b, local_day(act))
    with pytest.raises(ValueError, match="profile changed"):
        portal.write(act)


def test_watermarked_draft_preview_is_separate_and_read_only(act):
    other = new_act("finch", "Finch", "Jean", base=act.root.parent)
    record(other, [_draft(other, name="Other artist 492")])
    yesterday = str(local_day(act) - timedelta(days=1))
    _clear(act, "cover", name="Cleared cover")
    path = portal.write(act)
    initial = path.read_bytes()
    record(act, [_draft(act, "mix", message="New <script>1</script>", expires=""),
                 _draft(act, "old", name="Old draft 854", expires=yesterday),
                 _draft(act, "yesterday", name="Old show 912", section="upcoming", due=yesterday)])
    rev = read(act).revision
    with pytest.raises(ValueError, match="journal has changed"):
        portal.preview_drafts(act, expected=rev - 1)
    preview = portal.preview_drafts(act, expected=rev)
    assert "Draft preview · Manager only · Do not share" in preview
    assert preview.count("Draft · awaiting review") == 1
    assert "Cleared cover" in preview and "New &lt;script&gt;1&lt;/script&gt;" in preview
    assert not preview.startswith(portal.SIGNATURE)
    for private in ("Old draft 854", "Old show 912", "Other artist 492", "Private request 13579",
                    "Private review 88393", "Dana Reyes", "<script>"):
        assert private not in preview
    assert read(act).revision == rev and path.read_bytes() == initial
    assert portal.build(act).encode() == initial


def test_reserved_destination_rejects_links_and_unowned_files(act, tmp_path):
    path = act.root / "portal.html"
    for name in ("portal.html", "PORTAL.HTML"):
        with pytest.raises(ValueError, match="portal"):
            check_export(act.root / name, base=act.root.parent, act=act)
    original = tmp_path / "original"
    original.write_text("Keep this")
    path.symlink_to(original)
    with pytest.raises(ValueError):
        portal.write(act)
    path.unlink()
    os.link(original, path)
    with pytest.raises(ValueError):
        portal.write(act)
    path.unlink()
    path.write_text("Unrelated page")
    with pytest.raises(ValueError, match="Move"):
        portal.write(act)
    assert path.read_text() == "Unrelated page" and original.read_text() == "Keep this"


def test_offline_portal_layout_keyboard_and_untrusted_content(act):
    for section in portal.SECTIONS:
        _clear(act, section, section=section, name="Cover art & tour " + "A" * 160,
               due=str(local_day(act)), message='<img src="https://image.invalid">\n<script>throw 1</script>')
    path = portal.write(act)
    issues = []
    with sync_playwright() as browser_driver:
        browser = browser_driver.chromium.launch()
        page = browser.new_page(offline=True, service_workers="block")
        page.on("request", lambda r: issues.append(r.url) if r.url.startswith(("http:", "https:")) else None)
        page.on("pageerror", lambda err: issues.append(str(err)))
        page.on("console", lambda msg: issues.append(msg.text) if msg.type == "error" else None)
        page.goto(path.as_uri())
        assert page.locator("article").count() == 4
        assert page.locator("script, form, img, iframe").count() == 0
        assert "<script>" in page.locator("article p").first.inner_text()
        for width in (320, 390, 768, 1440):
            page.set_viewport_size({"width": width, "height": 794})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        page.wait_for_url("**#decision", timeout=2000)
        page.get_by_role("link", name="Back to top").click()
        page.wait_for_url("**#top", timeout=2000)
        browser.close()
    assert not issues
