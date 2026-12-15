"""Manager-owned Obsidian vault entry points. The vault is never an agent workspace."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from .act import Act, acts_dir
from .exports import write_private
from .notebook import ArtistNotes, join, section, text
from .records import clean, local_day
from .vault_files import BOUNDARY, Files, check, filename, ident, inspect_file, safe
from .vault_schema import CATEGORIES, front, link

NOTE_TYPES={"journal":"Journal","meeting":"Meetings","decision":"Decisions","project":"Projects","review":"Reviews"}
START = """# Florra · Manager vault

Start at [[Manager review]]. Each name links to a working file, the current week's priorities and a dated artist update. Use the quick switcher to find a song, partner or place. Open backlinks to see where it came up.

## The working week

- **Before a call** open [[Roster]] and the artist’s latest [[Reviews]]. Check [[Deals]], [[Actions]] and [[Receivables]].
- **In a call** create a note in Notes with the Meeting Template. Link the artist, people and date. Enter confirmed commitments in the manager desk with their source.
- **After a call** open [[Meetings]], [[Decisions]] and [[Clippings]]. Source notes identify where to verify what was said. A tentative date stays tentative in the desk.
- **Before a release** review [[Recordings]], [[Rights]], [[Releases]] and [[Campaigns]]. Check [[Statements]] before treating a reported amount as collected.
- **At week’s end** write what to repeat, what to stop and the next owner under My notes in the weekly review. Use the Monthly Note Template for a YYYY-MM page.

## Writing and refreshing

Use one vault for the management team. Write anywhere in a new personal note, or below **My notes** in a generated record. Those additions survive a refresh. Changes to the generated section are preserved and flagged. Make factual changes and approvals in the desk, then rebuild. All Markdown, Bases and templates are local files. Opening this folder in Obsidian uses only core plugins.

This is a private workspace. It can contain fees, names, schedules and decision details. Share only a separate artist update after reviewing it. User-authored notes are excluded from agent context by default.

## Organization

This adapts [Kepano’s vault template](https://github.com/kepano/kepano-obsidian) and [his description of the workflow](https://stephango.com/vault). The included LICENSE credits Steph Ango and Florra. The categories, records and review prompts here are specific to talent management.

![[Roster.base]]
"""


def default_root(acts, *, single=False):
    if single and len(acts)!=1:
        raise ValueError("Choose one artist for a single-artist vault")
    base=acts[0].root.parent if acts else acts_dir()
    return (acts[0].root if single else base)/"Vault"


def _validate_root(acts,root, *, single=False):
    p=safe(root).resolve()
    base=acts[0].root.parent if acts else acts_dir()
    for a in Act.all(base):
        if a.work.resolve() in (p,*p.parents):
            raise ValueError("Choose a private vault outside agent workspaces")
        if a.root.resolve() in (p,*p.parents) and (not single or a.slug != acts[0].slug):
            raise ValueError("Choose a private vault outside other profiles")
    return p


def _identity(base, dry):
    """Use an opaque local roster identifier so two rosters cannot write to one vault."""
    sidecar=safe(base/".vault-id")
    if not sidecar.exists():
        if dry:
            return "preview"
        sidecar.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            with sidecar.open("x", encoding="utf-8") as f:
                sidecar.chmod(0o600)
                f.write(uuid.uuid4().hex+"\n")
        except FileExistsError:
            pass
    try:
        return uuid.UUID(sidecar.read_text(encoding="utf-8").strip()).hex
    except ValueError as exc:
        raise ValueError("Invalid roster identity. Restore the original .vault-id from backup.") from exc


def sync(acts, root=None, *, stamp=None, quotes=False, demo=False, single=False, dry=False,
         starter=False, adopt_starter=False):
    """Refresh one roster vault. Never touch a pre-existing unrelated Obsidian folder."""
    actors=sorted(acts,key=lambda a:a.slug)
    if len({a.root.parent.resolve() for a in actors})>1 or len({a.slug for a in actors})!=len(actors):
        raise ValueError("Choose one roster with unique artist IDs")
    if starter and (actors or demo or single or not root or adopt_starter):
        raise ValueError("Create the blank starter in a dedicated directory with --out")
    if adopt_starter and (demo or single):
        raise ValueError("Only a private roster can adopt the blank starter")
    default=default_root(actors,single=single)
    root=_validate_root(actors,root or default,single=single)
    stamp=time.time() if stamp is None else stamp
    scope=("demo-" if demo else "")+("single-"+actors[0].slug if single else "roster")
    if starter:
        scope="starter"
    elif not demo:
        base=actors[0].root.parent if actors else acts_dir()
        if root==base.resolve():
            raise ValueError("Choose a dedicated folder for the vault")
        scope+="-"+_identity(base,dry)
    files=Files(root,scope,adopt_starter=adopt_starter)
    cover=files.name("management","Notes","Manager review")
    lines=[]
    actions=[]
    artist_names={}
    for a in actors:
        projection=ArtistNotes(files,a,stamp,quotes=quotes)
        artist,review=projection.render()
        artist_names[a.slug]=artist[2:-2]
        lines.append(join(artist,review,projection.manager))
        for row in projection.s["queue"]:
            if row["priority"]!=0:
                continue
            issue=join(artist,text(row["title"]),files.day(row["due"]),projection.queue_link(row))
            actions.append((row["rank"],row["due"] or "9999",issue))
    menu=section("This week",lines or ["Create an artist or creator profile in References with a template, or add one in the local editor."])
    menu+=section("Check first",[r[-1] for r in sorted(actions)] or ["No urgent items recorded."])
    menu+=["## Browse by category"," · ".join(link(c) for c in CATEGORIES),
           "## Workspace","![[Everything.base]]"]
    files.note("management","Notes","Manager review",{"categories":[link("Reviews")]},
               "\n\n".join(menu),tail="\n\n## My notes\n\n")
    reader=START.replace("[[Manager review]]",link(cover))
    if starter:
        reader=reader.replace("## The working week", """## Start with a blank roster

1. Create a note with your artist’s name under References. Use the core Templates command to insert [[Artist Template]] or [[Creator Template]].
2. Make a new meeting note in Notes. Insert [[Meeting Template]]. Link the profile in the artist property and add the people and date.
3. Open [[Roster]] and [[Meetings]] to see the linked tables. Try [[Deal Template]] and [[Review Template]] when ready.

This folder also works on its own. To attach the untouched starter layout or your own notes to the harness, put the folder at acts/Vault, then run the command below once from the project root. Back it up first. This attaches the folder and preserves your writing. For structured tracking, enter your records in the desk.

    python3 -m mimh vault --adopt-starter

## The working week""")
    if demo:
        reader=reader.replace("# Florra · Manager vault",
            "# Florra · Manager vault\n\n**Fictional demonstration.** All people, financial figures and agreements here are sample data.")
    result=files.commit(reader,dry=dry)
    result.update(artist_names=artist_names,cover=cover)
    return result


def capture(act, title, body, *, kind="journal", day=None, prepared=None, demo=False):
    """Write a new, fully owner-editable note. It does not update the payment or approval journal."""
    from datetime import date
    if kind not in NOTE_TYPES:
        raise ValueError("Choose a supported template")
    title=clean(title,"Title",120)
    if not isinstance(body,str):
        raise ValueError("Add the note text")
    body=clean(body.replace("\r\n","\n"),"Body",30000)
    if not title or not body:
        raise ValueError("Add a note title and body")
    day=day or local_day(act).isoformat()
    if date.fromisoformat(day).isoformat()!=day:
        raise ValueError("Use a YYYY-MM-DD date")
    result=prepared or sync(Act.all(act.root.parent),demo=demo)
    root=Path(result["root"])
    artist=link(result["artist_names"][act.slug])
    base=filename(join(day,act.act,title))
    existing={ident(p.stem) for p in root.rglob("*.md")}
    if ident(base) in existing:
        raise ValueError("This note title already exists. Open that note or choose a different title.")
    target=safe(root/"Notes"/(base+".md"))
    props={"categories":[link(NOTE_TYPES[kind])],"artist":[artist],
           "created":local_day(act).isoformat(),"date":day,"topics":[]}
    if kind=="meeting":
        props.update(people=[],org=[],loc=[],type=[])
    from .vault_schema import day_body
    day_file=safe(root/"Daily"/(day+".md"))
    if not day_file.exists():
        write_private(day_file,day_body())
    # Open exclusively so simultaneous captures cannot replace one another.
    with target.open("x",encoding="utf-8") as fp:
        target.chmod(0o600)
        fp.write(front(props)+"\n"+join(artist,link(day))+"\n\n"+body+"\n\n"+f"<!-- florra-capture:{act.slug} -->\n")
    return target


def desk_data(report):
    """Include checked projections, never private annotations or user-authored note bodies."""
    root=Path(report["root"])
    entries=[]
    for row in report["notes"]:
        path=safe(root/row["path"])
        source=path.read_text(encoding="utf-8") if path.is_file() else ""
        state=inspect_file(source)
        if row["path"] in report["conflicts"] or not state or not state[1]:
            entries.append({**row,"body":"Hand-edited record. Review in Obsidian.","conflict":True})
            continue
        generated=BOUNDARY.split(source,maxsplit=1)[0]
        content=generated.partition("\n---\n")[2].strip()
        entries.append({**row,"body":content})
    # Explicit captures only. Unrelated markdown in the same vault stays out of the HTML.
    for p in sorted((root/"Notes").glob("*.md")):
        if p.is_symlink() or p.stat().st_size>150000:
            continue
        content=p.read_text(encoding="utf-8")
        if BOUNDARY.search(content) or "<!-- florra-capture:" not in content:
            continue
        for slug in report["artist_names"]:
            if content.rstrip().endswith(f"<!-- florra-capture:{slug} -->"):
                category=next((x for x in NOTE_TYPES.values() if link(x) in content.partition("\n---\n")[0]),"Journal")
                entries.append({"slug":slug,"path":p.relative_to(root).as_posix(),"name":p.stem,
                                "categories":[category],"date":p.stem[:10],"captured":True,
                                "body":"Private writing. Open this note in Obsidian to read or edit it."})
    return {"cover":report["cover"],"artists":report["artist_names"],"entries":entries,
            "conflicts":len(report["conflicts"])}


def register(sub):
    p=sub.add_parser("vault",help="refresh the linked Obsidian vault, with no model or network")
    p.add_argument("--out",type=Path,help="empty or harness-managed directory")
    p.add_argument("--quotes",action="store_true",help="include supported meeting excerpts in private clippings")
    options=p.add_mutually_exclusive_group()
    options.add_argument("--starter",action="store_true",help="write a blank, independent starter to --out")
    options.add_argument("--adopt-starter",action="store_true",help="attach the supplied blank starter to this roster")
    p.add_argument("--check",action="store_true",help="check links and view names without changing files")
    p.add_argument("--dry-run",action="store_true",help="plan a refresh without writing notes")
    p.add_argument("--json",action="store_true")
    n=sub.add_parser("note",help="capture a fully editable note for an artist in the roster vault")
    n.add_argument("title")
    n.add_argument("--body",required=True)
    n.add_argument("--type",dest="kind",choices=tuple(NOTE_TYPES),default="journal")
    n.add_argument("--date")


def run(a):
    if a.cmd=="note":
        if not a.act:
            raise ValueError("Choose an artist with -a SLUG before note")
        artist=Act.load(a.act)
        print(capture(artist,a.title,a.body,kind=a.kind,day=a.date,demo=is_demo(artist.root.parent)))
        return 0
    if a.starter and (not a.out or a.act or a.quotes):
        raise ValueError("Use vault --starter --out FOLDER with no artist or quotes")
    acts=[] if a.starter else [Act.load(a.act)] if a.act else Act.all()
    single=bool(a.act)
    root=a.out or default_root(acts,single=single)
    if a.check:
        report=check(root)
        print(json.dumps(report,indent=2) if a.json else
              "\n".join([f"{report['notes']} notes · {report['bases']} Bases · {len(report['issues'])} issues",
                         *report["issues"]]))
        return 1 if report["issues"] else 0
    report=sync(acts,root,quotes=a.quotes,dry=a.dry_run,demo=not a.starter and is_demo(acts_dir()),
                single=single,starter=a.starter,adopt_starter=a.adopt_starter)
    if a.json:
        print(json.dumps(report,indent=2,ensure_ascii=False))
    else:
        label="Would write" if a.dry_run else "Updated"
        print(f"{label} {report['changed']} files · {report['managed']} linked records · {root}")
        for path in report["conflicts"]:
            print(f"Local edit preserved · {path}")
    return 1 if report["conflicts"] else 0


def is_demo(root):
    return (Path(root)/".fictional-roster").is_file()
