"""Kepano's downloadable layout, adapted for private talent management.

See https://github.com/kepano/kepano-obsidian and https://stephango.com/vault
The MIT notice is included in every generated vault. No plugin installation.
"""
from __future__ import annotations

import json
import re

FOLDERS = ("Attachments", "Categories", "Clippings", "Daily", "Notes", "References", "Templates")
ADMIN = (".obsidian", "Templates/Bases")
# Plural category, template title, then reusable properties in reading order.
CATEGORIES = {
    "Roster": ("Roster", "type people genre topics"),
    "Artists": ("Artist", "people genre topics"),
    "Creators": ("Creator", "people genre topics"),
    "People": ("People", "org artist last topics"),
    "Companies": ("Company", "people artist topics"),
    "Places": ("Place", "loc artist topics"),
    "Projects": ("Project", "artist people status start end"),
    "Journal": ("Journal", "created artist people topics"),
    "Reviews": ("Review", "date artist start end people"),
    "Clippings": ("Clipping", "date artist source people"),
    "Meetings": ("Meeting", "date type people org artist loc topics"),
    "Decisions": ("Decision", "date artist people related status"),
    "Actions": ("Action", "due artist people status related"),
    "Approvals": ("Approval", "date artist people status type"),
    "Recordings": ("Recording", "artist isrc genre related"),
    "Releases": ("Release", "date artist type related"),
    "Rights": ("Rights check", "due artist people isrc status type related"),
    "Shows": ("Show", "date artist loc org sold capacity"),
    "Trips": ("Trip", "date artist type status"),
    "Deals": ("Deal", "due artist org status people start end"),
    "Deliverables": ("Deliverable", "due artist people status related"),
    "Receivables": ("Receivable", "due artist org status currency balance"),
    "Expenses": ("Expense", "due artist org status currency amount"),
    "Statements": ("Statement", "date artist source rows flagged"),
    "Campaigns": ("Campaign", "due artist people status metric result target"),
}
LIST_FIELDS = set("categories type people org loc artist genre topics tags status related".split())
DATE_FIELDS = set("created start end date due last published".split())
NUM_FIELDS = set("sold capacity target result rows flagged year rating".split())

# The defaults are only written for a new file. Local preferences and templates stay editable.
TYPE_MAP = {**dict.fromkeys(LIST_FIELDS,"multitext"), **dict.fromkeys(DATE_FIELDS,"date"),
            **dict.fromkeys(NUM_FIELDS,"number"),"tags":"tags","aliases":"aliases",
            **dict.fromkeys("currency isrc source amount balance metric".split(),"text")}
PLUGINS = dict.fromkeys(("file-explorer","global-search","switcher","graph","backlink","outgoing-link",
                        "tag-pane","page-preview","daily-notes","templates","note-composer","command-palette",
                        "editor-status","zk-prefixer","random-note","outline","file-recovery","properties",
                        "bookmarks","word-count","bases"), True)
PLUGINS.update({"publish":False,"sync":False,"webviewer":False})
SETTINGS = {
    "app": {"attachmentFolderPath":"Attachments","alwaysUpdateLinks":True},
    "templates": {"folder":"Templates"},
    "core-plugins": PLUGINS,
    "daily-notes": {"folder":"Daily","template":"Templates/Daily Note Template","format":"YYYY-MM-DD"},
    "types": {"types":TYPE_MAP},
    "zk-prefixer": {"format":"YYYY-MM-DD HHmm","folder":"/","template":"Templates/Journal Template"},
}

TIPS = {
    "Meeting": "## What changed\n\n\n## Decisions\n\n\n## Next actions\n\n- [ ] Owner · date · proof\n",
    "Artist": "## Direction\n\n\n## Boundaries\n\n\n## Relationships\n\n![[Meetings.base#Artist]]\n",
    "Creator": "## Audience and formats\n\n\n## Usage boundaries\n\n\n![[Deals.base#Artist]]\n",
    "People": "## How we work together\n\n\n## Meetings\n\n![[Meetings.base#Person]]\n",
    "Deal": "## What the artist gets\n\n\n## What the artist gives up\n\n\n## Usage, exclusivity and approval\n\n\n## Terms to review with counsel\n",
    "Campaign": "## Hypothesis\n\n\n## Evidence\n\n\n## What to repeat or stop\n",
    "Review": "## What moved\n\n\n## What needs a decision\n\n\n## Who owns the next step\n",
    "Decision": "## Options\n\n\n## Choice and reasoning\n\n\n## Evidence and revisit date\n",
    "Show": "## Advance\n\n\n## Ticket pace and break-even\n\n\n## Settlement\n",
    "Statement": "## Control totals by currency\n\n\n## Exceptions to investigate\n\n\n## Distributor response\n",
    "Project": "## Outcome\n\n\n## Dependencies\n\n\n## Next milestone\n",
}


def link(title):
    return "[["+title+"]]"


def front(properties, *, template=False):
    """A small, deterministic YAML subset. Quote all strings except dates and template tokens."""
    def scalar(value):
        if value is None:
            return ""
        if isinstance(value,int) or re.fullmatch(r"\d{4}-\d\d-\d\d", str(value)):
            return str(value)
        if template and value=="{{date}}":
            return value
        return json.dumps(str(value),ensure_ascii=False)
    lines = ["---"]
    for key, value in properties.items():
        if key in LIST_FIELDS and not isinstance(value,list):
            value = [value] if value else []
        if isinstance(value,list) and value:
            lines.append(key+":")
            lines += ["  - "+scalar(item) for item in dict.fromkeys(value)]
        else:
            raw = "[]" if isinstance(value,list) else scalar(value)
            lines.append(key+(": "+raw if raw else ":"))
    return "\n".join(lines)+"\n---\n"


def _view(title, fields, *, extra="", sort="", desc=False):
    lines = ["  - type: table","    name: "+title]
    if extra:
        lines += ["    filters:", "      and:", "        - "+json.dumps(extra)]
    lines += ["    order:", "      - file.name"]
    lines.extend("      - "+k for k in fields)
    lines += ["    sort:","      - property: "+(sort or "file.name"),
              "        direction: "+("DESC" if desc else "ASC")]
    return "\n".join(lines)+"\n"


def _base(filters, views, name="Note"):
    lines = ["filters:", "  and:", '    - file.ext == "md"', "    - '!file.inFolder(\"Templates\")'"]
    lines.extend("    - "+json.dumps(f) for f in filters)
    lines += ["properties:","  file.name:","    displayName: "+name,"views:"]
    return "\n".join(lines)+"\n"+views


def category_base(category, label, fields):
    sort=next((v for v in ("due","date","start","last","created") if v in fields),"file.name")
    desc=category in {"Meetings","Statements","Journal","Decisions","Reviews","Clippings"}
    views = _view(category,fields,sort=sort,desc=desc)
    for key,view in (("artist","Artist"),("people","Person"),("org","Company"),("related","Related"),("type","Type")):
        if key in fields:
            views += _view(view,[k for k in fields if k!=key],
                           extra=f"list({key}).contains(this)",sort=sort,desc=desc)
    return _base([f'list(categories).contains(link("{category}"))'], views,label)


def day_body():
    return front({"tags":["daily"]})+"\n## Notes\n\n![[Daily.base#Daily]]\n"


def bootstrap():
    """Yield starter files using the same paths and core plugin conventions as Kepano."""
    for name, data in SETTINGS.items():
        yield f".obsidian/{name}.json", json.dumps(data,indent=2,sort_keys=True)+"\n"
    yield ".gitignore", ".DS_Store\n.obsidian/workspace*.json\n.trash/\n"
    yield "LICENSE", VAULT_LICENSE
    for category,(label, columns) in CATEGORIES.items():
        fields=columns.split()
        yield f"Categories/{category}.md", front({"tags":["categories"]})+f"\n![[{category}.base]]\n"
        yield f"Templates/Bases/{category}.base",category_base(category,label,fields)
        props={"categories":[link(category)]}
        if category in {"Artists","Creators"}:
            props["categories"].append(link("Roster"))
        for key in fields:
            props[key] = "{{date}}" if key in ("date","created") else None
        props.setdefault("created","{{date}}")
        yield f"Templates/{label} Template.md",front(props,template=True)+"\n"+TIPS.get(label,"")
    basic="categories artist people created".split()
    yield "Templates/Bases/Everything.base", _base([], _view("Everything",basic,sort="created",desc=True))
    yield "Templates/Bases/Backlinks.base", _base(["file.hasLink(this.file)"],_view("Backlinks",basic))
    yield "Templates/Bases/Attachments.base", ('filters:\n  and:\n    - file.inFolder("Attachments")\nviews:\n'
                                               +_view("Attachments",["file.ext","file.size"]))
    day_filter = ' || '.join(f'{key}.toString().contains(this.file.name)' for key in
                             ("file.name","created","date","due","start","end"))
    dates = _view("Daily",basic)+_view("Monthly",basic,sort="created",desc=True)+_view("Yearly",basic,sort="created")
    yield "Templates/Bases/Daily.base", _base(['!file.inFolder("Daily")','file.name != this.file.name',
                                             f"({day_filter} || file.hasLink(this.file))"],dates)
    yield "Templates/Daily Note Template.md",day_body()
    for name in ("Monthly","Yearly"):
        yield f"Templates/{name} Note Template.md", (
            front({"categories":[link("Reviews")],"tags":[name.lower()]})
            +"\n## Decisions to carry forward\n\n\n## Entries\n\n![[Daily.base#"+name+"]]\n")


VAULT_LICENSE = """MIT License

Copyright (c) 2023 Steph Ango
Copyright (c) 2026 Florra LLC

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
