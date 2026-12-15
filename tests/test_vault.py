"""End-to-end tests of the published Kepano structure and its private projection."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import pytest

from mimh import Agent, threads, vault
from mimh.act import new_act
from mimh.cli import main
from mimh.desk import write
from mimh.exports import artist_update
from mimh.records import read
from mimh.vault_files import Files, check, filename
from mimh.vault_schema import CATEGORIES
from test_core import brain
from test_management import bill, deal, payment, save

STAMP = datetime(2026, 12, 14, 19, tzinfo=timezone.utc).timestamp()


def test_published_layout_bases_links_and_credits(act, acts):
    person = new_act("june-park", "June Park", "Sam", base=acts, talent="creator")
    save(act, deal(), bill(), payment())
    report = vault.sync([act, person], stamp=STAMP)
    root = acts / "Vault"
    assert {p.name for p in root.iterdir()} == {
        "Attachments","Categories","Clippings","Daily","Notes","References","Templates",
        ".obsidian",".gitignore","LICENSE","Readme.md"}
    assert "2023 Steph Ango" in (root/"LICENSE").read_text()
    assert json.loads((root/".obsidian/app.json").read_text())["attachmentFolderPath"]=="Attachments"
    assert json.loads((root/".obsidian/core-plugins.json").read_text())["bases"]
    assert not json.loads((root/".obsidian/core-plugins.json").read_text())["sync"]
    daily=json.loads((root/".obsidian/daily-notes.json").read_text())
    assert daily["format"]=="YYYY-MM-DD" and daily["folder"]=="Daily"
    assert (root/(daily["template"]+".md")).is_file()
    for name,(label,_) in CATEGORIES.items():
        assert f"![[{name}.base]]" in (root/"Categories"/(name+".md")).read_text()
        assert f'"[[{name}]]"' in (root/"Templates"/(label+" Template.md")).read_text()
        assert (root/"Templates/Bases"/(name+".base")).is_file()
    assert "list(people).contains(this)" in (root/"Templates/Bases/Meetings.base").read_text()
    assert "![[Daily.base#Daily]]" in (root/"Daily/2026-12-14.md").read_text()
    assert "[[2026-12-14 · Harbor Lights · Weekly review]]" in (root/"Notes/Manager review.md").read_text()
    assert "[[Creators]]" in (root/"References/June Park.md").read_text()
    profile=(root/"References/Harbor Lights.md").read_text()
    assert '"[[Roster]]"' in profile and "[[Dana Reyes]]" in profile
    path=unquote(profile.split("](../Attachments/")[1].split(")")[0])
    assert (root/"Attachments"/path).is_file()
    assert "First installment" not in (root/"Attachments"/path).read_text()
    assert "[[First installment]]" not in profile
    invoice=(root/"Notes/Harbor Lights · First installment.md").read_text()
    assert "receipt 88201" in invoice and "300.20" in invoice
    assert report["changed"] > report["managed"] > 10
    assert check(root)["issues"]==[]
    assert vault.sync([person,act],stamp=STAMP)["changed"]==0


def test_backup_safety_conflicts_and_week_rollover(act, acts):
    root=acts/"Vault"
    vault.sync([act],stamp=STAMP)
    weekly=root/"Notes/2026-12-14 · Harbor Lights · Weekly review.md"
    profile=root/"References/Harbor Lights.md"
    human=b"\r\nKeep this annotation exactly.\r\n"
    weekly.write_bytes(weekly.read_bytes().replace(b"\n", b"\r\n")+human)
    for path in (root/"City map.md",root/"Templates/Meeting Template.md",root/"Daily/2026-12-14.md"):
        path.write_text("User writing.\n")
    act.focus=["Live record"]
    assert not vault.sync([act],stamp=STAMP+86400)["conflicts"]
    assert weekly.read_bytes().endswith(human)
    assert "Live record" in profile.read_text()
    for path in (root/"City map.md",root/"Templates/Meeting Template.md",root/"Daily/2026-12-14.md"):
        assert path.read_text()=="User writing.\n"
    version=profile.read_text().replace("Live record","Confidential direction")
    profile.write_text(version)
    result=vault.sync([act],stamp=STAMP+7*86400)
    assert result["conflicts"]==["References/Harbor Lights.md"]
    assert profile.read_text()==version
    assert "Confidential direction" not in json.dumps(vault.desk_data(result))
    assert "Changed managed text" in check(root)["issues"][0]
    assert weekly.read_bytes().endswith(human) and len(list((root/"Notes").glob("*Weekly review.md")))==2
    assert "[[2026-12-21 · Harbor Lights · Weekly review]]" in (root/"Notes/Manager review.md").read_text()


def test_preexisting_handwritten_note_survives_with_distinct_title(act, acts):
    root=acts/"Vault"
    vault.sync([act],stamp=STAMP)
    existing=root/"June Park.md"
    existing.write_text("A personal note.")
    separate=new_act("june-park","June Park","Dana Reyes",base=acts)
    twin=new_act("june-park-2","June Park","Dana Reyes",base=acts)
    result=vault.sync([separate,twin,act],stamp=STAMP)
    names=result["artist_names"]
    assert len(set(names.values()))==3 and "June Park" not in names.values()
    assert existing.read_text()=="A personal note."
    assert check(root)["issues"]==[]
    assert vault.sync([twin,act,separate],stamp=STAMP)["changed"]==0


def test_existing_user_folder_and_linked_subfolders_are_never_repurposed(act,tmp_path):
    root=tmp_path/"Other vault"
    root.mkdir()
    (root/"Readme.md").write_text("Someone else's project")
    with pytest.raises(ValueError,match="unmanaged"):
        vault.sync([act],root)
    assert len(list(root.iterdir()))==1
    managed=tmp_path/"Managed"
    vault.sync([act],managed)
    (managed/"Notes"/"shortcut").symlink_to(root)
    with pytest.raises(ValueError,match="Linked"):
        vault.sync([act],managed)
    assert check(managed)["issues"]
    assert (root/"Readme.md").read_text()=="Someone else's project"


def test_actor_scopes_are_stable_with_separate_opaque_roster_identity(acts,act,tmp_path):
    second=new_act("june-park","June Park","Sam",base=acts)
    root=acts/"Vault"
    vault.sync([act,second])
    with pytest.raises(ValueError,match="another scope"):
        vault.sync([act],root,single=True)
    with pytest.raises(ValueError,match="another scope"):
        vault.sync([act,second],root,demo=True)
    outside=new_act(act.slug,act.act,act.decider,base=tmp_path/"another")
    with pytest.raises(ValueError,match="another scope"):
        vault.sync([outside],root)
    with pytest.raises(ValueError,match="outside agent workspaces"):
        vault.sync([second],act.work/"public",single=True)
    personal=Path(vault.sync([second],single=True)["root"])
    assert personal==second.root/"Vault"
    assert "Harbor Lights" not in "".join(p.read_text() for p in personal.rglob("*.md"))
    assert str(acts) not in (root/"Readme.md").read_text()


def test_cli_preview_refresh_check_and_authored_notes(act,acts,capsys):
    root=acts/"Vault"
    assert main(["vault","--dry-run","--json"])==0
    assert json.loads(capsys.readouterr().out)["changed"]>0
    assert not root.exists() and not (acts/".vault-id").exists()
    assert main(["vault","--json"])==0
    assert json.loads(capsys.readouterr().out)["changed"]>0
    assert main(["vault","--check","--json"])==0
    assert not json.loads(capsys.readouterr().out)["issues"]
    args=["-a",act.slug,"note","New record","--body","A new direction\n\n[[Harbor Lights]]",
          "--type","meeting","--date","2026-12-14"]
    assert main(args)==0
    p=Path(capsys.readouterr().out.strip())
    assert p.is_file() and "[[Meetings]]" in p.read_text()
    assert main(args)==2 and "already exists" in capsys.readouterr().err
    assert not check(root)["issues"]
    p.write_text(p.read_text().replace("[[Harbor Lights]]","[[A missing note]]"))
    assert main(["vault","--check"])==1
    assert "Unresolved note" in capsys.readouterr().out


@pytest.mark.parametrize("title,body,kind,day",[
    (" ", "Context", "meeting", "2026-12-14"), ("Planning","","decision",None),
    ("A","Context","invoice",None), ("A","Context","meeting","2026-02-30"),
    ("A","Context","meeting","next week")])
def test_incomplete_capture_does_not_create_a_vault(act, acts, title,body,kind,day):
    with pytest.raises(ValueError):
        vault.capture(act,title,body,kind=kind,day=day)
    assert not (acts/"Vault").exists()


def test_private_writing_stays_in_markdown_only(act, acts):
    target=vault.capture(act,"Options","Personal sunflower draft.\r\n\r\n[[Harbor Lights]]",kind="decision")
    root=acts/"Vault"
    profile=root/"References/Harbor Lights.md"
    profile.write_text(profile.read_text()+"Personal sundial.\n")
    (root/"Notes/Owner only.md").write_text("Personal solstice.")
    result=vault.sync([act])
    index=vault.desk_data(result)
    out=write([act],acts/"roster.html")
    assert "Options" in out.read_text() and "Personal sunflower" in target.read_text()
    assert any(x.get("captured") and x["categories"]==["Decisions"] for x in index["entries"])
    agent=Agent(act.work,act=act,brain=brain([]),web=False,persona="chief")
    for surface in (out.read_text(),json.dumps(index),artist_update(act),agent._system()):
        for token in ("Personal sunflower","Personal sundial","Personal solstice","Owner only"):
            assert token not in surface
    assert read(act).revision==0


def test_invalidated_projection_never_copies_author_text_into_ui(act,acts):
    result=vault.sync([act])
    note=acts/"Vault/References/Harbor Lights.md"
    note.write_text("Rewritten in person, including all private notes.")
    assert "Rewritten in person" not in json.dumps(vault.desk_data(result))


def test_racing_update_keeps_latest_user_edits(act,acts):
    vault.sync([act])
    root=acts/"Vault"
    scope=(root/"Readme.md").read_text().split("florra-vault-1 ")[-1].split(" -->")[0]
    plan=Files(root,scope)
    plan.note("management","Notes","Manager review",{"categories":["[[Reviews]]"]},"Next version")
    path=root/"Notes/Manager review.md"
    path.write_text(path.read_text()+"Writing during the refresh.\n")
    assert plan.commit("Read me")["conflicts"]==["Notes/Manager review.md"]
    assert path.read_text().endswith("Writing during the refresh.\n")


def test_external_record_text_cannot_inject_links_into_graph(act,acts):
    act.act="../[[Artist]]: #2027 /<script>"
    act.focus=["Unrelated ![[secret.pdf]] or <img src=bad>"]
    act.genre="[[Bad genre]]"
    act.releases[0]["title"]="[[Unrelated]]"
    save(act,bill(evidence="Read [[nonexistent partner]] before approving."))
    vault.sync([act])
    root=acts/"Vault"
    md="\n".join(p.read_text() for p in root.rglob("*.md"))
    assert all(x not in md for x in ["[[secret.pdf]]","<img src=bad>","[[Bad genre]]","[[nonexistent partner]]"])
    assert check(root)["issues"]==[]
    assert filename("CON")!="CON" and len(filename("🗺"*260).encode())<=140


def test_clipping_excerpts_only_by_opt_in_and_only_when_quote_still_verifies(act,acts):
    phrase="The private teal color is final."
    src=threads.ingest_meeting(act,{"title":"Art direction","start":"2026-12-12",
         "transcript":"Dana: "+phrase+"\nLee: We will discuss the next campaign on Friday."})
    threads.add_item(act,run_id="proof",transcript=src,kind="decision",what="Confirm cover color",quote=phrase)
    vault.sync([act])
    root=acts/"Vault"
    clip=next((root/"Clippings").glob("*.md"))
    assert "Line 1" in clip.read_text() and phrase not in clip.read_text()
    vault.sync([act],quotes=True)
    assert phrase in clip.read_text() and "discuss the next" not in clip.read_text()
    (act.work/"transcripts"/src).write_text("Changed content.")
    vault.sync([act],quotes=True)
    assert phrase not in clip.read_text() and "Source unavailable" in clip.read_text()
    assert check(root)["issues"]==[]


def test_intake_validates_before_creating_and_only_accepts_profile_fields(tmp_path):
    from mimh.act import local_profile
    base=tmp_path/"private"
    fields={"slug":"new-profile","name":"Sample","talent":"group","decider":"Mo","timezone":"UTC"}
    for bad in ({"daily":True},{"slug":"vault"},{"slug":"../workspace"},{"talent":"unknown"},
                {"name":" "},{"decider":" "},{"name":"one\ntwo"},{"timezone":"No/Zone"},
                {"sources":{}},{"rules":{}},{"root":"."}):
        with pytest.raises(ValueError):
            local_profile(base,{**fields,**bad})
        assert not base.exists() or not list(base.iterdir())
    a=local_profile(base,fields)
    assert not a.daily and a.talent=="group"
    with pytest.raises(ValueError,match="already in use"):
        local_profile(base,fields)


def test_standalone_starter_never_reads_in_clips_or_merges_without_an_explicit_adoption(act,acts):
    root=acts/"Vault"
    assert main(["vault","--starter","--out",str(root)])==0
    assert not check(root)["issues"]
    assert not (acts/".vault-id").exists()
    assert not list((root/"References").iterdir())
    assert "Harbor Lights" not in "".join(p.read_text() for p in root.rglob("*.md"))
    custom=root/"Notes/Session notes.md"
    custom.write_text("New direction for [[Artists]].")
    assert main(["vault"])==2
    assert main(["vault","--adopt-starter","--dry-run"])==0
    assert "florra-vault-1 starter" in (root/"Readme.md").read_text()
    assert not (root/"References/Harbor Lights.md").exists()
    assert main(["vault","--adopt-starter"])==0
    assert "florra-vault-1 starter" not in (root/"Readme.md").read_text()
    assert (root/"References/Harbor Lights.md").is_file()
    assert custom.read_text()=="New direction for [[Artists]]."
    assert main(["vault"])==0
    assert not check(root)["issues"]


def test_adoption_refuses_to_replace_unrelated_vault(act,acts):
    root=acts/"Vault"
    root.mkdir()
    (root/"Readme.md").write_text("My unrelated vault\n")
    assert main(["vault","--adopt-starter"])==2
    assert (root/"Readme.md").read_text()=="My unrelated vault\n"
    assert len(list(root.iterdir()))==1
