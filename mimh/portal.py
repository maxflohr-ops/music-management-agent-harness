"""Prepare an offline, artist-specific bulletin. No manager snapshot or delivery."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from html import escape


SECTIONS = {"decision": "Decisions", "upcoming": "Upcoming", "progress": "Progress",
            "opportunity": "Opportunities"}
PUBLIC = ("section", "name", "message", "due")
REVIEWED = (*PUBLIC, "expires")
SIGNATURE = "<!doctype html>\n<!-- Florra artist portal v1 -->\n"


def schemas(Field, choice):
    return {"bulletin": {
        "section": choice("Section", "progress decision opportunity upcoming", "progress", required=True),
        "name": Field("Artist-facing title", required=True),
        "message": Field("Message for the artist", "textarea", True,
                         hint="Write exactly what the artist should see. Leave private terms and contacts out."),
        "due": Field("Date for the artist", "date", hint="Required for upcoming events."),
        "expires": Field("Last day to include", "date",
                         hint="Set before review. Rebuild the file after expiry or withdrawal."),
        "stage": choice("Portal visibility", "draft visible", "draft", required=True,
                        hint="Save the draft first. To clear the exact wording, select visible and cite a separate review."),
    }}


def _fingerprint(act, row):
    """A stale-data check, not authentication. The source and digest stay in the journal."""
    content = [act.slug, act.act, row["id"], *(row[k] for k in REVIEWED), row["evidence"]]
    return hashlib.sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()


def validate(book, kind, row, old, today_iso):
    if kind != "bulletin":
        return
    if row["section"] == "upcoming" and not row["due"]:
        raise ValueError("Add a date for the upcoming event")
    if row["stage"] == "draft":
        return
    if not row["expires"] or row["expires"] < today_iso:
        raise ValueError("Set a current or future expiry on the draft before review")
    if row["section"] == "upcoming" and row["due"] < today_iso:
        raise ValueError("This event has passed. Revise the draft first")
    if old.get("stage") != "draft" or any(row[k] != old.get(k) for k in REVIEWED):
        raise ValueError("Save the exact text and dates as a draft, then review them separately")
    if " ".join(old["evidence"].split()).casefold() == " ".join(row["evidence"].split()).casefold():
        raise ValueError("Cite a separate review for this exact bulletin")
    # A batch must not create a draft and clear it before anyone can inspect it.
    from .records import read
    stored = read(book.act)
    if stored.data[kind].get(row["id"]) != old:
        raise ValueError("Save this draft in a separate change before review")
    row["clearance"] = _fingerprint(book.act, row)


def board(book, today):
    """Return only cleared artist-facing strings, never journal or evidence metadata."""
    current = today.isoformat()
    rows = []
    for row in book.all("bulletin"):
        if row.get("stage") != "visible" or row.get("section") not in SECTIONS:
            continue
        if not all(isinstance(row.get(k), str) for k in (*REVIEWED, "id", "evidence")):
            continue
        if row["expires"] < current or row.get("clearance") != _fingerprint(book.act, row):
            continue
        if row["section"] == "upcoming" and row["due"] < current:
            continue
        rows.append({k: row[k] for k in PUBLIC})
    return sorted(rows, key=_order)


def _order(row):
    return (list(SECTIONS).index(row["section"]), not row["due"], row["due"], row["name"].casefold())


def _snapshot(act, expected=None, *, include_drafts=False):
    from .act import Act
    from .records import local_day, read
    if act.root is None or act.root.name != act.slug:
        raise ValueError("Choose one saved profile for the artist portal")
    current = Act.load(act.slug, base=act.root.parent)
    if current.act != act.act or current.timezone != act.timezone:
        raise ValueError("This artist profile changed. Reopen it before preparing the portal")
    book = read(current)
    if expected is not None and (type(expected) is not int or expected != book.revision):
        raise ValueError("The journal has changed. Refresh the preview before preparing the portal")
    today = local_day(current)
    items = board(book, today)
    if include_drafts:
        day = today.isoformat()
        for row in book.all("bulletin"):
            if row.get("stage") != "draft" or row.get("section") not in SECTIONS:
                continue
            if row["expires"] and row["expires"] < day:
                continue
            if row["section"] == "upcoming" and row["due"] < day:
                continue
            items.append({**{k: row[k] for k in PUBLIC}, "_draft": True})
        items.sort(key=_order)
    return {"artist": current.act, "as_of": today.isoformat(), "items": items}


def _time(iso):
    day = date.fromisoformat(iso)
    return f'<time datetime="{day.isoformat()}">{day:%b} {day.day}, {day.year}</time>'


def _entry(item, today):
    due = item["due"]
    timing = ""
    badge = '<span class="pending">Draft · awaiting review</span>' if item.get("_draft") else ""
    if due:
        label = "Reply by " if item["section"] == "decision" else ""
        if label and due < today:
            label = "Requested by "
        timing = f'<div class="date">{label}{_time(due)}</div>'
    return (f'<article>{badge}{timing}<h3 dir="auto">{escape(item["name"])}</h3>'
            f'<p dir="auto">{escape(item["message"])}</p></article>')


def _sections(items, today):
    if not items:
        return ('<div class="empty"><h2>No updates in this edition</h2>'
                '<p>Your next update will appear in a new copy from your team.</p></div>')
    links, sections = [], []
    for key, label in SECTIONS.items():
        rows = [r for r in items if r["section"] == key]
        if not rows:
            continue
        links.append(f'<a href="#{key}">{label} <span>{len(rows):02}</span></a>')
        entries = "".join(_entry(r, today) for r in rows)
        sections.append(f'<section id="{key}" tabindex="-1" aria-labelledby="{key}-heading">'
                        f'<h2 id="{key}-heading">{label}</h2><div>{entries}</div></section>')
    return f'<nav aria-label="In this edition">{"".join(links)}</nav>{"".join(sections)}'


LOGO = """<svg width="25" height="25" aria-hidden="true" viewBox="0 0 32 32">
<path fill="currentColor" d="M1 9L7 6v20l-6 3zM9 5l6-3v28l-6 2zM17 5l6-3v17l-6 3zM25 4l6-3v10l-6 3z"/></svg>"""


def _vinyl():
    grooves = "".join(f'<circle r="{r}" />' for r in range(48, 114, 3) if r not in (66, 90))
    return f"""<svg aria-hidden="true" class="vinyl" viewBox="0 0 288 242">
<rect x="0" y="4" width="234" height="234" rx="3" fill="var(--orange)"/>
<g transform="translate(169 121)">
<circle r="117" fill="#161715"/>
<g fill="none" stroke="#494a46" stroke-width="1.1">{grooves}</g>
<path d="M0 0 44 -109A117 117 0 0 1 78 -87L-78 87A117 117 0 0 1 -44 109Z" fill="#fff" opacity=".085"/>
<circle r="42" fill="var(--paper)"/>
<path d="M-42 0a42 42 0 0 1 84 0" fill="var(--orange)"/>
<circle r="5" fill="#161715"/></g></svg>"""


STYLE = """
:root{--paper:#f7f6f0;--ink:#191a17;--muted:#54554e;--orange:#fa6136;--line:#c9c9be}
*{box-sizing:border-box}
body{margin:0 auto;padding:0 clamp(20px,6vw,90px);max-width:1320px;background:var(--paper);color:var(--ink);
  font:18px/1.5 "Helvetica Neue",Helvetica,Arial,sans-serif;letter-spacing:-.014em;overflow-wrap:anywhere}
header,footer,.mark,.hero,nav,nav a{display:flex;align-items:center;justify-content:space-between}
header{padding:24px 0 20px;border-bottom:2px solid}
.mark{gap:7px;letter-spacing:-.065em;font-size:26px;font-weight:700;line-height:1}
header span,.eyebrow,.date,nav span{font:600 13px/1.4 ui-monospace,Menlo,monospace;text-transform:uppercase;letter-spacing:.04em}
.hero{gap:24px;padding:clamp(36px,6vw,78px) 0}
.hero>div{min-width:0}
.vinyl{display:block;flex:0 0 25%;width:25%;transform:rotate(7deg);margin-right:1.6%}
.eyebrow{display:flex;align-items:center;gap:.7em}
.eyebrow::before{content:"";display:inline-block;width:11px;height:11px;border-radius:50%;background:var(--orange)}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(52px,9vw,124px);line-height:.99;letter-spacing:-.055em;margin:.12em 0 .2em -.046em;text-wrap:balance}
h1.long{font-size:clamp(44px,6vw,88px)}
.asof{font-size:17px;color:var(--muted)}
nav{border-top:2px solid;justify-content:flex-start;flex-wrap:wrap;gap:0 clamp(18px,5vw,64px)}
nav a{padding:16px 0;gap:10px;font-size:16px;color:inherit;font-weight:600;text-decoration:none;line-height:1.25}
nav span{color:var(--muted)}
a{color:inherit;text-underline-offset:.23em}
nav a:hover,nav a:focus-visible{text-decoration:underline;text-decoration-color:#bb3b13;text-decoration-thickness:2px}
a:focus-visible{outline:3px solid #bc3c13;outline-offset:2px}
section{display:grid;grid-template-columns:32% minmax(0,1fr);padding:34px 0 42px;border-top:1px solid var(--line);
  scroll-margin-top:15px}
section:target{border-top-color:var(--ink)}
section>h2{padding-right:16px}
h2{font-weight:600;letter-spacing:-.055em;line-height:1.1;font-size:clamp(26px,3vw,38px)}
#decision h2::before{display:block;content:"";width:40px;height:6px;background:var(--orange);margin:3px 0 13px}
article{break-inside:avoid}
article+article{border-top:1px solid var(--line);margin-top:24px;padding-top:24px}
.date{margin-bottom:8px;color:var(--muted)}
#decision .date{color:#a43313}
h3{font-size:clamp(23px,2.25vw,29px);line-height:1.14;letter-spacing:-.041em;font-weight:600}
p{white-space:pre-wrap;margin-top:8px;max-width:66ch;color:#454640}
.empty{border-top:2px solid;padding:36px 0}
footer{font-size:14px;color:var(--muted);padding:24px 0 50px;gap:20px;border-top:2px solid var(--ink)}
footer a{flex:none}
@media(max-width:840px){
  section{grid-template-columns:minmax(0,1fr);gap:22px;padding:25px 0 30px}
  #decision h2::before{display:inline-block;margin:0 12px 4px 0;height:17px;width:5px}
  nav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 14px;padding:8px 0}
  nav a{padding:12px 0;font-size:15px;justify-content:flex-start;gap:7px}
}
@media(max-width:560px){
  header{padding:20px 0 16px}
  header span,.eyebrow,nav span,.date{font-size:12px}
  .hero{position:relative;display:block;padding:34px 0}
  .vinyl{position:absolute;right:0;top:14px;width:65px}
  h1,h1.long{margin-top:38px;font-size:clamp(41px,11.6vw,68px)}
  .asof,body{font-size:16px}
}
@media(max-width:345px){nav a{font-size:14px;gap:4px}}
@media print{
  body{background:white;padding:0;color:black;font-size:12pt}
  .hero{padding:18px 0}.vinyl,nav,footer a{display:none}
  h1,h1.long{font-size:40pt;margin-top:6pt}
  h2{break-after:avoid}section{display:block;padding:16px 0}article{margin-top:12px}
}
"""


PREVIEW_STYLE = """
.warning,.pending{font:700 13px/1.4 ui-monospace,Menlo,monospace;text-transform:uppercase;letter-spacing:.03em}
.warning{position:sticky;top:0;z-index:1;text-align:center;padding:12px;background:#77290e;color:white}
.pending{display:inline-block;background:#ffe0c8;color:#77290e;border:1px solid;padding:3px 7px;margin-bottom:10px}
section{scroll-margin-top:80px}
@media print{.warning{position:static;color:black;border:3px solid}.pending{color:black}}
"""


def _render(snapshot, *, manager_preview=False):
    artist = escape(snapshot["artist"])
    size = ' class="long"' if len(snapshot["artist"]) > 13 else ""
    today = snapshot["as_of"]
    body = _sections(snapshot["items"], today)
    signature, banner, style = SIGNATURE, "", STYLE
    edition, title, instruction = "Private edition", "Artist portal", "Reply directly to your team."
    if manager_preview:
        signature = "<!doctype html>\n<!-- Florra manager draft preview -->\n"
        banner = '<div class="warning">Draft preview · Manager only · Do not share</div>'
        style += PREVIEW_STYLE
        edition, title, instruction = "Manager preview", "Draft preview", "For internal review only."
    return f"""{signature}<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><meta name="referrer" content="no-referrer">
<title>{artist} · {title}</title><style>{style}</style></head>
<body id="top">{banner}<header><div class="mark">{LOGO}Florra</div><span>{edition}</span></header>
<main><div class="hero"><div><div class="eyebrow">Artist portal</div>
<h1{size} dir="auto">{artist}</h1><div class="asof">Updated {_time(today)}</div></div>{_vinyl()}</div>
{body}</main><footer><span>Snapshot as of {_time(today)}. {instruction}</span>
<a href="#top">Back to top ↑</a></footer></body></html>"""


def build(act, *, expected=None):
    return _render(_snapshot(act, expected))


def preview_drafts(act, *, expected=None):
    """Read-only, manager-only mockup. Unapproved text is visibly marked."""
    return _render(_snapshot(act, expected, include_drafts=True), manager_preview=True)


def write(act, *, expected=None):
    """Replace only a previously generated portal in the selected artist's directory."""
    from .exports import check_export, write_private
    body = build(act, expected=expected)
    path = act.root / "portal.html"
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError("Choose an unlinked artist portal file")
    check_export(path, base=act.root.parent, act=act, purpose="portal")
    if path.exists():
        with path.open("rb") as stream:
            if stream.read(len(SIGNATURE)) != SIGNATURE.encode():
                raise ValueError("Move the existing portal.html aside. It is not a generated portal.")
    return write_private(path, body, suffix=".html")


def register(sub):
    command = sub.add_parser("portal", help="prepare a private, offline artist portal for local review")
    command.add_argument("--preview", action="store_true", help="print only the artist-facing data as JSON")


def run(act, args):
    if args.preview:
        print(json.dumps(_snapshot(act), ensure_ascii=False, indent=2))
    else:
        print(f"Review locally · {write(act)}")
    return 0
