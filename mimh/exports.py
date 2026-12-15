"""Prepare human-reviewed artifacts. No invitations, posting or synchronization."""
from __future__ import annotations

import csv
import hashlib
import io
import math
import os
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

from .boards import receivables
from .briefing import snapshot
from .desks import release_board
from .records import cash, local_day, read
from .sources import STALE_DAYS, age_days, load

# Both the numeric keys and their displayed names are fixed here. Never render arbitrary snapshot content.
ARTIST_METRICS = (
    ("chartex","spotify-monthly-listeners","Monthly listeners on Spotify","Chartex"),
    ("chartex","spotify-followers","Spotify followers","Chartex"),
    ("chartex","sound_creates_7d","Tracked TikTok creates in 7 days","Chartex"),
    ("chartex","shazams_7d","Tracked Shazams in 7 days","Chartex"),
    ("spotify_for_artists","streams_28d","Streams across 28 days","Spotify for Artists"),
)


def check_export(path, *, base, act=None, purpose="internal"):
    """Keep user-selected outputs out of another client's files and agent inputs.

    Only the standard per-artist dashboard belongs in work/. It is excluded from
    the model's file tools. Restrict reserved names even on case-insensitive disks.
    """
    dest = Path(path).resolve()
    message = ("Save outside artist workspaces, vaults and other profiles. "
               "Reserve artist-update.html for the limited artist update.")
    if purpose != "portal" and dest.name.casefold() == "portal.html":
        raise ValueError("Reserve portal.html for the individual artist portal.")
    if purpose != "artist-update" and dest.name.casefold() == "artist-update.html":
        raise ValueError(message)
    try:
        parts = dest.relative_to(Path(base).resolve()).parts
    except ValueError:
        return
    if not parts:
        raise ValueError(message)
    if parts[0].casefold() == "vault":
        raise ValueError(message)
    profile = Path(base) / parts[0].casefold()
    if not (profile / "act.json").is_file():
        return
    if act is None or profile.resolve() != act.root.resolve():
        raise ValueError(message)
    if len(parts) < 2:
        raise ValueError(message)
    if purpose == "dashboard" and parts[1:] == ("work", "dashboard.html"):
        return
    if parts[1].casefold() in {"work", "vault", "handoffs", "royalty-reviews"}:
        raise ValueError(message)


def write_private(path, body, *, suffix=None):
    p = Path(path)
    if suffix and p.suffix.lower() != suffix:
        raise ValueError(f"Choose a {suffix} file")
    if p.is_symlink():
        raise ValueError("Choose an output file rather than a symlink")
    p.parent.mkdir(parents=True,exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8",newline="") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp,p)
    finally:
        Path(temp).unlink(missing_ok=True)
    return p


def _ical_text(s):
    return (str(s).replace("\\","\\\\").replace("\r\n","\n").replace("\r","\n")
            .replace("\n","\\n").replace(";","\\;").replace(",","\\,"))


def _fold(line):
    # RFC 5545 counts UTF-8 octets including the continuation space, not code points.
    parts, part, n = [], "", 0
    for ch in line:
        size = len(ch.encode("utf-8"))
        if n + size > 75:
            parts.append(part)
            part, n = " ", 1
        part += ch
        n += size
    return "\r\n".join(parts+[part])


def calendar(acts, days=90, stamp=None):
    if not 1 <= days <= 730:
        raise ValueError("Choose 1–730 days")
    stamp = time.time() if stamp is None else stamp
    instant = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Florra//Manager desk//EN","CALSCALE:GREGORIAN"]
    events = []
    for act in acts:
        s = snapshot(act,stamp=stamp,journal=False)
        today = date.fromisoformat(s["today"])
        def event(day, key, label):
            if not day:
                return
            d = date.fromisoformat(day)
            if not 0 <= (d-today).days < days:
                return
            uid = hashlib.sha256(f"{act.slug}|{key}".encode()).hexdigest()[:32]
            events.append((d,uid,f"{act.act} · {label}"))
        for r in s["tour"]:
            event(r["date"], f"show:{r['id']}", f"Show · {r['city']}")
        for r in release_board(act,today):
            event(r["date"],f"release:{r['title']}",f"Release · {r['title']}")
        for x in s["queue"]:
            if not x["due"] or x.get("show"):
                continue
            # No payment details, call quotes, links, travel legs or counterparties in exported text.
            if x["area"] in ("Releases","Rights"):
                label = x["title"]
            else:
                label = {"invoice":"Check receivable","expense":"Check expense","deal":"Review agreement",
                         "delivery":"Deliverable due","goal":"Campaign review","task":"Team task"}.get(
                             x["kind"],f"{x['area']} · follow up")
            if x.get("milestone"):
                label = x["title"].split(" · ")[0]
            ref = x["id"] or str(x.get("legacy", x["title"]))
            event(x["due"],f"{x['area']}|{x['kind']}|{ref}|{x.get('milestone','')}|{x['reason']}",label)
    for day,uid,label in sorted(set(events)):
        lines += ["BEGIN:VEVENT",f"UID:{uid}@mimh.local",f"DTSTAMP:{instant}",
                  "DTSTART;VALUE=DATE:"+day.strftime("%Y%m%d"),
                  "DTEND;VALUE=DATE:"+(day+timedelta(days=1)).strftime("%Y%m%d"),
                  "CLASS:PRIVATE","TRANSP:TRANSPARENT","SUMMARY:"+_ical_text(label),"END:VEVENT"]
    return "\r\n".join(_fold(line) for line in lines + ["END:VCALENDAR"]) + "\r\n"


PAGE_STYLE = """
*{box-sizing:border-box}body{margin:0;color:#161616;background:white;font:17px/1.48 'Helvetica Neue',Helvetica,Arial,sans-serif}
main{width:min(860px,92%);margin:44px auto}header,footer,.row{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap}
header{border-bottom:3px solid;padding:0 0 12px}h1{font-size:clamp(40px,8vw,80px);margin:32px 0 4px;line-height:1;letter-spacing:-.055em}
h2{margin:32px 0 8px;letter-spacing:-.035em;font-size:26px;border-bottom:2px solid;padding-bottom:8px}
.row{padding:16px 0;border-bottom:1px solid #ddd;align-items:baseline;break-inside:avoid}
.num{font-size:32px;letter-spacing:-.035em;font-weight:650;line-height:1.1;font-variant-numeric:tabular-nums}
small,footer{color:#565656;font-size:15px}footer{margin-top:38px}p{white-space:pre-wrap}main{overflow-wrap:anywhere}
@media(max-width:540px){main{width:calc(100% - 32px);margin:22px auto}.row{gap:8px}}
@media print{main{margin:0;width:100%}h2{break-after:avoid}}
"""


def _page(title, label, day, body, footer):
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{escape(title)} · {escape(label)}</title>'
            f'<style>{PAGE_STYLE}</style><main><header><b>{escape(label)}</b><time>{day:%B %d, %Y}</time></header>'
            f'<h1>{escape(title)}</h1>{body}<footer>{escape(footer)}</footer></main></html>')


def artist_update(act, *, note="", releases=False, stamp=None):
    """A separate allowlisted draft. No roster, journal, web links, filenames or scripts."""
    stamp = time.time() if stamp is None else stamp
    day = local_day(act,stamp)
    snaps = load(act.home)
    body = f"<p>{escape(note)}</p>" if note else ""
    metrics = []
    for source,key,label,provider in ARTIST_METRICS:
        s = snaps.get(source) or {}
        if not s.get("ok") or not 0 <= age_days(s,stamp) <= STALE_DAYS:
            continue
        kpi = s.get("kpis",{}).get(key) or {}
        v = kpi.get("value")
        if type(v) not in (float,int) or not math.isfinite(v) or v < 0:
            continue
        try:
            when = date.fromisoformat(kpi["as_of"])
        except (KeyError,TypeError,ValueError):
            continue
        if not 0 <= (day-when).days <= STALE_DAYS:
            continue
        metrics.append(f'<div class="row"><div>{label}<br><small>{provider} · {when:%b %d}</small></div>'
                       f'<strong class="num">{v:,.0f}</strong></div>')
    if metrics:
        body += "<h2>Audience</h2>" + "".join(metrics)
    if releases:
        upcoming = sorted((r["date"],r["title"]) for r in release_board(act,day)
                          if r["date"] and r["date"] >= day.isoformat())
        if upcoming:
            body += "<h2>Planned releases</h2>" + "".join(
                f'<div class="row"><strong>{escape(title)}</strong><time>{dt}</time></div>' for dt,title in upcoming)
    if not body:
        body = "<p>No recent audience data is available for this update.</p>"
    return _page(act.act,"Artist update",day,body,"Prepared for review. Audience figures reflect the dates shown.")


def _cell(text):
    """Minimize spreadsheet formula interpretation when people open a private ledger export."""
    s = str(text if text is not None else "").replace("\r"," ").replace("\n"," ")
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) else s


def ledger_csv(act):
    """One row per active, void or closed entry. Receipts are already net of reversals."""
    today = local_day(act)
    b = read(act)
    out = io.StringIO(newline="")
    wr = csv.writer(out,quoting=csv.QUOTE_ALL)
    wr.writerow(["act","as_of","revision","direction","id","entry","counterparty","stage","currency","amount",
                 "received_or_paid","open","due","days_late","commission_percent","estimated_commission",
                 "after_commission","deal","evidence","payment_references"])
    for x in receivables(b,today):
        wr.writerow([_cell(z) for z in [act.slug,today,b.revision,"in",x["id"],x["entry"],x["counterparty"],
                     x["stage"],x["currency"],x["gross"],x["paid"],x["remaining"],x["due"],x["late"],x["rate"],
                     x["commission"],x["net"],x["deal"],x["evidence"],
                     " | ".join(r["date"]+" "+r["reference"] for r in x["payments"])]])
    for x in b.all("expense"):
        wr.writerow([_cell(z) for z in [act.slug,today,b.revision,"out",x["id"],x["name"],x["partner"],x["stage"],
                     x["currency"],x["amount"],x["amount"] if x["stage"]=="paid" else "0",
                     x["amount"] if x["stage"]=="committed" else "0",x["due"],"","","","",x["deal"],
                     x["evidence"],x["reference"]]])
    return out.getvalue()


def register(sub):
    p = sub.add_parser("calendar",help="private all-day calendar snapshot for one act or all acts")
    p.add_argument("--days",type=int,default=90)
    p.add_argument("--out",type=Path)
    p = sub.add_parser("artist-update",help="prepare a narrow, printable artist update for review")
    p.add_argument("--note",default="",help="include this reviewed message verbatim")
    p.add_argument("--releases", action="store_true",help="include upcoming release titles and dates")
    p.add_argument("--out",type=Path)
    p = sub.add_parser("ledger",help="private cash ledger snapshot as CSV, one act only")
    p.add_argument("--out",type=Path)


def run(a):
    from .act import Act, acts_dir
    if a.cmd == "calendar":
        acts = [Act.load(a.act)] if a.act else Act.all()
        dest = (acts[0].root if a.act else acts_dir()) / "calendar.ics"
        check_export(a.out or dest, base=acts_dir(), act=acts[0] if a.act else None)
        path = write_private(a.out or dest,calendar(acts,a.days),suffix=".ics")
    else:
        if not a.act:
            raise ValueError(f"{a.cmd} needs one act via -a SLUG")
        act = Act.load(a.act)
        if a.out:
            check_export(a.out, base=act.root.parent, act=act, purpose=a.cmd)
        if a.cmd == "ledger":
            path = write_private(a.out or act.root / "ledger.csv",ledger_csv(act),suffix=".csv")
        else:
            path = write_private(a.out or act.root / "artist-update.html",
                                 artist_update(act,note=a.note,releases=a.releases),suffix=".html")
    print(f"Review locally · {path}")
    return 0
