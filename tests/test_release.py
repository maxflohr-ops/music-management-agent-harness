"""Check the exact offline sample shipped to managers and its build boundary."""
import socket
from pathlib import Path

import pytest
from playwright.sync_api import expect

from mimh import vault
from scripts.build_demo import publishable_preview
from test_desk import chromium, click, page  # noqa: F401


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "demo"
EXPECTED = {".obsidian", "Notes", "Clippings", "Daily", "Attachments",
            "Categories", "References", "Templates", "Readme.md", ".gitignore", "LICENSE"}


@pytest.mark.parametrize("starter", [False, True])
def test_preview_cannot_import_private_roster_or_shared_calls(tmp_path, monkeypatch, starter):
    source = tmp_path / "private"
    calls = source / "meetings"
    calls.mkdir(parents=True)
    marker = "DO-NOT-INCLUDE-PRIVATE-MEETING-910"
    (calls / "Harbor Lights.txt").write_text(marker)
    (source / "act.json").write_text(marker)
    monkeypatch.setenv("MIMH_ACTS", str(source))
    monkeypatch.setenv("MIMH_CALLS_DIR", str(calls))
    monkeypatch.setenv("YOUTUBE_API_KEY", marker)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("No connections allowed"))
    out = tmp_path / "bundle"
    report = publishable_preview(out, starter=starter)
    assert not report["issues"] and report["bases"] == 29
    target = out if starter else out / "Vault"
    assert {p.name for p in target.iterdir()} == EXPECTED
    text = ""
    for p in out.rglob("*"):
        if p.is_file():
            assert not p.is_symlink()
            assert p.name not in {"act.json", ".env", ".vault-id"}
            assert p.suffix not in {".sqlite3", ".db", ".jsonl"}
            assert p.suffix != ".json" or p.parent.name == ".obsidian"
            text += p.read_text(encoding="utf-8")
    assert marker not in text and str(tmp_path) not in text
    assert ("Harbor Lights" in text) is (not starter)
    assert (calls / "Harbor Lights.txt").read_text() == marker
    assert {p.name for p in source.iterdir()} == {"meetings", "act.json"}
    (out / "user.md").write_text(marker)
    with pytest.raises(ValueError, match="empty"):
        publishable_preview(out, starter=starter)
    assert (out / "user.md").read_text() == marker


def test_downloaded_vault_has_all_views_and_links():
    target = SAMPLE / "Vault"
    assert {p.name for p in target.iterdir()} == EXPECTED
    checked = vault.check(target)
    assert checked["bases"] == 29 and not checked["issues"]
    assert "[[Manager review]]" in (target / "Readme.md").read_text()
    assert all((SAMPLE / slug / "artist-update.html").is_file()
               and (SAMPLE / slug / "work" / "dashboard.html").is_file()
               for slug in ("harbor-lights", "atlas-choir", "june-park"))


def test_unpacked_roster_desktop_and_mobile_work_offline(page):
    roster = (SAMPLE / "roster.html").as_uri()
    page.goto(roster)
    click(page, "Compare deals")
    expect(page.locator("dialog")).to_contain_text("Strideworks hold")
    page.keyboard.press("Escape")
    click(page, "Live shows", "nav")
    click(page, "Review pace")
    for expected in ("104 reported sold", "about 140", "260 sales target", "Straight-line estimate"):
        expect(page.locator("dialog")).to_contain_text(expected)
    assert not page.get_by_role("button", name="Queue decision").count()
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 844})
    click(page, "Open navigation")
    click(page, "Vault", "dialog nav")
    click(page, "Open review")
    page.locator("dialog .wiki-link").filter(has_text="Harbor Lights").first.click()
    expect(page.locator("dialog")).to_contain_text("References/Harbor Lights.md")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.keyboard.press("Escape")
    page.goto((SAMPLE / "harbor-lights" / "work" / "dashboard.html").as_uri() + "#tour")
    expect(page.get_by_role("tab", name="Tour")).to_have_attribute("aria-selected", "true")
    expect(page.get_by_role("tabpanel")).to_contain_text("Chicago")


def test_zip_preserves_unicode_names_and_shortcut_permissions(tmp_path):
    from zipfile import ZipFile, ZipInfo
    from scripts.package_release import repackage
    src, dest = tmp_path / "git.zip", tmp_path / "export.zip"
    note = "Notes/2026-12-14 · Montréal · Release.md"
    item = ZipInfo(note)
    item.create_system = 0
    cmd = ZipInfo("Open Demo.command")
    cmd.create_system = 3
    cmd.external_attr = 0o100755 << 16
    with ZipFile(src, "w") as z:
        z.writestr(item, b"example")
        z.writestr(cmd, b"example")
    repackage(src, dest, "demo")
    with ZipFile(dest) as z:
        assert all(i.create_system == 3 for i in z.infolist())
        assert z.getinfo("demo/" + note).flag_bits & 0x800
        assert (z.getinfo("demo/Open Demo.command").external_attr >> 16) & 0o111
        z.extractall(tmp_path)
    assert (tmp_path / "demo" / note).read_text() == "example"


DESK_FILES = ["roster/harbor-lights/fans/fans.json", "roster/_money/remittance/florra.txt",
              "roster/_money/invoices/FLR-2026-1217.html", "roster/_money/state.json",
              "roster/harbor-lights/tour/signups/laylo.csv", "roster/harbor-lights/rights/use-abc.md"]


@pytest.mark.parametrize("private", ["acts/example/act.json", ".env", "client/manager.sqlite3",
                                     "work/.mimh/runs/log.jsonl", "../private.txt", *DESK_FILES])
def test_release_refuses_private_files(tmp_path, private):
    from zipfile import ZipFile
    from scripts.package_release import repackage
    src, dest = tmp_path / "git.zip", tmp_path / "export.zip"
    with ZipFile(src, "w") as z:
        z.writestr(private, b"sample")
    with pytest.raises(ValueError, match="unexpected release path"):
        repackage(src, dest, "demo")
    assert not dest.exists()


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="a clean copy has no Git directory")
@pytest.mark.parametrize("private", DESK_FILES)
def test_git_ignores_the_desks_private_folders_wherever_the_roster_lives(private):
    import subprocess
    assert subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", private]).returncode == 0
