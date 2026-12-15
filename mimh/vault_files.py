"""File ownership, reversible refreshes and link integrity for the manager's vault."""
from __future__ import annotations

import hashlib
import os
import sys
import re
import unicodedata
from datetime import date
from pathlib import Path

from .exports import write_private
from .vault_schema import ADMIN, FOLDERS, bootstrap, day_body, front, link

# Checksums cover only generated content. Leave all writing below the boundary untouched.
BOUNDARY = re.compile(r"(?m)^<!-- florra:([0-9a-f]{24}):([0-9a-f]{64}) -->(?=\r?$)")
WIKI = re.compile(r"\[\[([^]\n|#]+)(?:#([^]\n|]+))?(?:\|[^]\n]*)?\]\]")
VERSION = "florra-vault-1"


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def filename(s):
    value = unicodedata.normalize("NFC", str(s))
    value = re.sub(r'[\x00-\x1f\x60\x7f\\/:*?"<>|#^\[\]{}%~]+'," ",value)
    value = " ".join(value.split()).strip(". ")
    value = value.encode("utf-8")[:140].decode("utf-8","ignore").rstrip(". ")
    if re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?",value):
        value = "Note "+value
    return value or "Untitled"


def ident(name):
    return unicodedata.normalize("NFKC", name).casefold()


def safe(path):
    """Do not follow a symlink to somewhere outside the vault."""
    p=Path(os.path.abspath(Path(path).expanduser()))
    # macOS exposes its system temporary folders through /var and /tmp aliases.
    if sys.platform == "darwin" and p.parts[1:2] in (("var",), ("tmp",)):
        alias = Path("/", p.parts[1])
        if alias.resolve() == Path("/private", p.parts[1]):
            p = alias.resolve().joinpath(*p.parts[2:])
    if p.is_symlink() or any(parent.is_symlink() for parent in p.parents):
        raise ValueError(f"Vault path contains a symlink · {p.name}")
    return p


def _read(path):
    return path.read_bytes().decode("utf-8")


def inspect_file(text):
    match=BOUNDARY.search(text)
    if not match:
        return None
    head=text[:match.start()].replace("\r\n","\n")
    return match[1],digest(head)==match[2],text[match.end():]


def check(root):
    """Check internal targets, views, duplicate titles and hand-edited records."""
    root = safe(root)
    errors, notes, bases = [], {}, {}
    for directory in FOLDERS + ADMIN:
        if not safe(root/directory).is_dir():
            errors.append(f"Missing directory · {directory}")
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            errors.append(f"Linked path · {p.relative_to(root)}")
            continue
        if not p.is_file():
            continue
        if p.suffix == ".base":
            bases[p.name] = _read(p)
        if p.suffix == ".md":
            name = ident(p.stem)
            if name in notes:
                errors.append(f"Ambiguous name · {p.stem}")
            notes[name]=p
    for path in notes.values():
        body=_read(path).replace("\r\n","\n")
        state=inspect_file(body)
        if state and not state[1]:
            errors.append(f"Changed managed text · {path.relative_to(root)}")
        for m in WIKI.finditer(body):
            target,view=m.groups()
            if target.endswith(".base"):
                if target not in bases or (view and f"    name: {view}\n" not in bases[target]):
                    errors.append(f"Missing base or view · {m[0]} in {path.name}")
            elif ident(Path(target).name.removesuffix(".md")) not in notes:
                errors.append(f"Unresolved note · {m[0]} in {path.name}")
    return {"root":str(root),"notes":len(notes),"bases":len(bases),"issues":errors}


class Files:
    """Resolve collisions before writing, retain stable filenames and protect existing vaults."""

    def __init__(self, root, scope, *, adopt_starter=False):
        self.adopt_starter=adopt_starter
        self.root=safe(root)
        self.marker=f"<!-- {VERSION} {scope} -->"
        self.conflicts=[]
        self.planned={}
        self.allocations={}
        self.managed={}
        self.taken={}
        self.index={}
        self.originals={}
        self._prepare()

    def _prepare(self):
        root=self.root
        if root.exists() and not root.is_dir():
            raise ValueError("Choose a directory for the vault")
        readme=safe(root/"Readme.md")
        if root.is_dir() and any(p.name!=".DS_Store" for p in root.iterdir()):
            raw=_read(readme) if readme.is_file() else ""
            starter=f"<!-- {VERSION} starter -->"
            if self.adopt_starter and starter in raw.splitlines() and raw.count(starter)==1:
                rel=Path("Readme.md")
                self.originals[rel]=raw
                self.planned[rel]=raw.replace(starter,self.marker)
            elif self.marker not in raw.splitlines():
                raise ValueError("This vault belongs to another scope or is unmanaged. Choose an empty folder.")
        for folder in FOLDERS+ADMIN:
            p=safe(root / folder)
            if p.exists() and not p.is_dir():
                raise ValueError(f"Expected a directory · {folder}")
        for p in sorted(root.rglob("*")):
            if p.is_symlink():
                raise ValueError(f"Linked vault entry · {p.name}")
            if not p.is_file() or p.suffix.lower()!=".md":
                continue
            relative=p.relative_to(root)
            self.taken[ident(p.stem)]=relative
            if relative.parts[0] not in ("Notes","References","Clippings") or len(relative.parts)!=2:
                continue
            raw=_read(p)
            state=inspect_file(raw)
            if state:
                key,valid,tail=state
                if key in self.managed:
                    raise ValueError(f"Duplicate managed note · {p.name}")
                self.managed[key]=(relative,valid,tail)
                self.originals[relative]=raw
        for path,body in bootstrap():
            self.starter(path,body)
        self.taken["readme"]=Path("Readme.md")

    def starter(self,relative,body):
        path=Path(relative)
        if path.suffix==".md":
            self.taken[ident(path.stem)]=path
        if not (self.root/path).exists():
            self.planned[path]=body.rstrip()+"\n"

    def day(self, iso):
        if not iso:
            return ""
        try:
            d = date.fromisoformat(str(iso)[:10]).isoformat()
        except ValueError:
            return ""
        self.starter(f"Daily/{d}.md",day_body())
        return link(d)

    def name(self,uid,folder,title):
        key=digest(uid)[:24]
        if key in self.allocations:
            return self.allocations[key].stem
        if key in self.managed:
            path=self.managed[key][0]
        else:
            stem=filename(title)
            if ident(stem) in self.taken or re.fullmatch(r"\d{4}-\d\d-\d\d",stem):
                stem+=f" · {key[:8]}"
            path=Path(folder)/(stem+".md")
            if ident(stem) in self.taken:
                raise ValueError(f"Conflicting note · {stem}")
        self.allocations[key]=path
        self.taken[ident(path.stem)]=path
        return path.stem

    def note(self,uid,folder,title,props,body,*,tail="\n\n## My notes\n\n",slug=""):
        name=self.name(uid,folder,title)
        key=digest(uid)[:24]
        rel=self.allocations[key]
        self.index[uid]={"name":name,"path":rel.as_posix(),"slug":slug,
                         "categories":[s[2:-2] for s in props["categories"]],
                         "date":props.get("date") or props.get("due") or props.get("created") or ""}
        if key in self.managed:
            _,valid,tail=self.managed[key]
            if not valid:
                self.conflicts.append(rel.as_posix())
                return link(name)
        else:
            tail=tail.rstrip()+"\n"
        content=front(props)+"\n"+body.strip()+"\n\n"
        self.planned[rel]=content+f"<!-- florra:{key}:{digest(content)} -->"+tail
        return link(name)

    def commit(self, readme, *, dry=False):
        if not (self.root/"Readme.md").exists():
            self.planned[Path("Readme.md")]=readme.strip()+"\n\n"+self.marker+"\n"
        # Write the ownership marker first so an interruption can be resumed safely.
        writes=sorted(self.planned.items(),key=lambda pair:(pair[0].name!="Readme.md",str(pair[0])))
        if not dry:
            self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
            for folder in FOLDERS+ADMIN:
                (self.root/folder).mkdir(mode=0o700,exist_ok=True)
        changed=0
        for rel,body in writes:
            p=safe(self.root/rel)
            # Recheck ownership after rendering. Preserve a concurrent edit rather than
            # overwriting it with the copy we read at the start of a long refresh.
            current=_read(p) if p.exists() else None
            if current==body:
                continue
            if current!=self.originals.get(rel):
                self.conflicts.append(rel.as_posix())
                continue
            if not dry:
                write_private(p,body)
            changed+=1
        return {"root":str(self.root),"dry":dry,"changed":changed,
                "managed":len(self.index),"conflicts":self.conflicts,
                "notes":list(self.index.values())}
