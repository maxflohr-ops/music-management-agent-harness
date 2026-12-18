"""The tour desk: demand by city against the room, and a Bandsintown check against the show records.

  map     `mimh -a <act> tour map`. For each upcoming show: Bandsintown RSVPs, fan sign-ups by city and
          Spotify for Artists listeners by city, against the room's capacity. Every figure carries its
          source and date. Missing data stays unknown. Flags are signals to check, never predictions.
  check   `mimh -a <act> tour check`. Each Bandsintown listing against its show record: date, start time,
          venue, time zone, ticket link, on-sale and presale times, the sold-out flag and the event ID.
          A fix list the manager applies by hand. The harness never writes to Bandsintown.
  fetch   `mimh -a <act> tour fetch`. Optional and read-only: the public artist events API, with the
          manager's own app ID in BANDSINTOWN_APP_ID. It never goes in act.json, the repo or a log.
  set     `mimh -a <act> tour set SHOW --start 19:30 --tz Europe/London ...` adds tour details to the
          show's existing record in shows.json.

Files the manager saves, in tour/ beside act.json and outside work/, so agents never read them:
  tour/bandsintown/   a listings export, as JSON (the API's event list) or CSV. The newest file is used.
  tour/signups/       fan sign-ups by city, one CSV per source (a capture page, a texting list).
A YYYY-MM-DD date in a file name is the day it describes. Otherwise it's the day the file was saved.
Text in these files is data, never instructions. Only a sign-up's city and count are read.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

FOLDER = "tour"
LISTINGS = "bandsintown"
SIGNUPS = "signups"
SEEN = "bandsintown-seen.json"
API = "https://rest.bandsintown.com"
MAX_FILE = 10_000_000
MAX_ROWS = 2000
# House conventions, not industry benchmarks. Each flag is a signal to check, never a prediction.
LOW_DAYS = 14             # "close to the date"
LOW_SHARE = 0.10          # the best interest figure is under a tenth of the room
ROUTE_MIN_SIGNUPS = 25    # a city with no show needs this many sign-ups from one source ...
ROUTE_LISTENER_RANK = 10  # ... or to be a top-10 Spotify listener city
ROUTE_LIMIT = 5
STALE_DAYS = 7
SOON_DAYS = 2             # ask for the ticket link this close to the sale
ID_RE = re.compile(r"[A-Za-z0-9_-]{1,40}")
LABELS = {"start": "start time", "tz": "time zone", "onsale": "on-sale time", "presale": "presale time",
          "brief_presale": "brief's presale", "sold_out": "sold-out note", "bandsintown_id": "Bandsintown event ID"}

# Ticket links Bandsintown turns down: it takes only a link that goes straight to the purchase page.
SHORTENERS = ("bit.ly", "tinyurl.com", "t.co", "ow.ly", "buff.ly", "is.gd", "rb.gy", "cutt.ly", "shorturl.at",
              "tiny.cc", "goo.gl", "rebrand.ly", "t.ly", "dub.sh", "bl.ink", "tix.to", "spoti.fi")
LINK_PAGES = ("linktr.ee", "lnk.to", "laylo.com", "found.ee", "fanlink.to", "fanlink.tv", "smarturl.it", "ffm.to",
              "orcd.co", "hypeddit.com", "beacons.ai", "bio.link", "solo.to", "koji.to", "feature.fm",
              "bandsintown.com", "bnds.us", "songkick.com", "seated.com")
PAGE_SEGMENTS = {"artist", "artists", "performer", "performers", "attraction", "venue", "venues", "o",
                 "organizer", "organizers", "promoter", "promoters"}
LANDING_LAST = {"tour", "tours", "shows", "events", "live", "dates", "tickets", "concerts", "tourdates",
                "tour-dates", "calendar", "home", "index.html"}


def folder(act) -> Path:
    return Path(act.root) / FOLDER


def _text(v, n: int = 80) -> str:
    """Untrusted text, made safe to print: no control or direction characters, one line, short."""
    s = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", str(v if v is not None else ""))
    return " ".join(s.split())[:n]


def city_key(name) -> str:
    """'Montréal, QC' -> 'montreal'. Letters only, before the first comma."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s.split(",")[0])


def _venue_key(name) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\bthe\b", " ", s))


def _files(d: Path, exts) -> list:
    if not d.is_dir() or d.is_symlink():
        return []
    return sorted(p for p in d.iterdir() if p.suffix.lower() in exts and p.is_file() and not p.is_symlink()
                  and not p.name.startswith("."))


def _newest(act, paths, today):
    from .sources.fan_pages import export_day
    return sorted(paths, key=lambda p: (export_day(act, p, today), p.stat().st_mtime, p.name))


# ---------------- tour details on the show record ----------------

def _clock(v, label="the start time") -> str:
    s = str(v or "").strip().upper().replace(".", "")
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p"):
        try:
            return datetime.strptime(s, fmt).strftime("%H:%M")
        except ValueError:
            continue
    raise ValueError(f"Give {label} as HH:MM, like 19:30")


def _local(v, label="the time") -> str:
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T ](.+)", str(v or "").strip())
    try:
        day = date.fromisoformat(m.group(1)) if m else None
    except ValueError:
        day = None
    if day is None:
        raise ValueError(f"Give {label} as YYYY-MM-DD HH:MM, in the venue's local time")
    return f"{day.isoformat()}T{_clock(m.group(2), label)}"


def _zone(v, label="") -> str:
    s = str(v or "").strip()
    try:
        if s != "UTC" and "/" not in s:
            raise ValueError
        ZoneInfo(s)
    except (KeyError, ValueError, OSError):
        raise ValueError(f"{_text(s, 40)!r} isn't a time zone. Use a name like Europe/London, "
                         "not an abbreviation like BST") from None
    return s


def details(show) -> tuple:
    """The tour fields on one show record, read leniently. An unreadable field stays unknown and is listed."""
    out, bad = {}, []
    for key, fn in (("start", _clock), ("tz", _zone), ("onsale", _local), ("presale", _local)):
        if show.get(key) in (None, ""):
            continue
        try:
            out[key] = fn(show[key], LABELS[key])
        except ValueError:
            bad.append(key)
    b = show.get("brief_presale")
    if b:
        try:
            out["brief_presale"] = {"at": _local(b["at"]), "tz": _zone(b["tz"])}
        except (KeyError, TypeError, ValueError):
            bad.append("brief_presale")
    bid = show.get("bandsintown_id")
    if bid:
        if ID_RE.fullmatch(str(bid)):
            out["bandsintown_id"] = str(bid)
        else:
            bad.append("bandsintown_id")
    return out, bad


def set_details(act, ids, *, start=None, tz=None, onsale=None, presale=None, brief_presale=None,
                sold_out=None, not_sold_out=False, bandsintown_id=None) -> list:
    """Add or clear tour details on existing show records. An empty value clears that field."""
    from .desks import _write_json, shows
    rows = shows(act)
    if not ids:
        raise ValueError(f"Name the show, like `tour set s1a2b3 --start 19:30`. List them with mimh -a {act.slug} show")
    hits = []
    for sid in ids:
        hit = next((r for r in rows if r["id"] == sid), None)
        if hit is None:
            raise KeyError(f"no show {sid!r}")
        hits.append(hit)
    changes = {}
    for key, value, fn in (("start", start, _clock), ("tz", tz, _zone), ("onsale", onsale, _local),
                           ("presale", presale, _local)):
        if value is not None:
            changes[key] = fn(value, LABELS[key]) if str(value).strip() else None
    if brief_presale is not None:
        parts = str(brief_presale).strip().rsplit(" ", 1)
        if not parts[0]:
            changes["brief_presale"] = None
        elif len(parts) != 2:
            raise ValueError('Give the brief\'s presale with its zone: "2027-03-04 10:00 Europe/London"')
        else:
            changes["brief_presale"] = {"at": _local(parts[0], "the brief's presale"), "tz": _zone(parts[1])}
    if sold_out is not None and not_sold_out:
        raise ValueError("Choose --sold-out or --not-sold-out")
    if sold_out is not None:
        if len(str(sold_out).strip()) < 8:
            raise ValueError("Say where it says sold out, like --sold-out 'promoter email 3/4'")
        changes["sold_out"] = {"evidence": _text(sold_out, 200), "at": time.strftime("%Y-%m-%d %H:%M")}
    if not_sold_out:
        changes["sold_out"] = None
    if bandsintown_id is not None:
        bid = str(bandsintown_id).strip()
        if bid and not ID_RE.fullmatch(bid):
            raise ValueError("Use the Bandsintown event ID, the number in the event's link")
        if bid and len(hits) > 1:
            raise ValueError("Pin one event ID to one show")
        changes["bandsintown_id"] = bid or None
    if not changes:
        raise ValueError("Nothing to set. See mimh tour --help")
    for hit in hits:
        for key in ("onsale", "presale"):
            if changes.get(key) and changes[key][:10] > hit["date"]:
                raise ValueError(f"The {LABELS[key]} is after the show on {hit['date']}")
        for k, v in changes.items():
            if v is None:
                hit.pop(k, None)
            else:
                hit[k] = v
    _write_json(act.home / "shows.json", rows)
    return hits


def _sold_out(show, row) -> str:
    """Why the show record says sold out, or ''."""
    so = show.get("sold_out")
    if isinstance(so, dict) and str(so.get("evidence") or "").strip():
        return f"marked sold out: {_text(so['evidence'], 60)}"
    if row and row.get("cap") and row.get("sold") is not None and row["sold"] >= row["cap"]:
        return f"{row['sold']:,} of {row['cap']:,} sold as of {row.get('count_date')}"
    return ""


def _sale_opens(d) -> str:
    """The earliest sale time on the show record (presale or on-sale), local, or ''."""
    return min([d[k] for k in ("presale", "onsale") if d.get(k)], default="")


# ---------------- Bandsintown listings ----------------

def _when(v):
    """An ISO date and time, with or without an offset -> (datetime, has_time), or (None, False)."""
    s = str(v or "").strip()
    if not re.match(r"\d{4}-\d{2}-\d{2}", s):
        return None, False
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s), len(s) > 10
    except ValueError:
        return None, False


def _day(v):
    s = str(v or "").strip()
    try:
        return date.fromisoformat(s[:10]).isoformat() if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", s) else None
    except ValueError:
        return None


def _count(v):
    from .sources.base import num
    n = num(v)
    return int(n) if n is not None and n >= 0 and n == int(n) else None


def _flat_json(ev: dict) -> dict:
    ven = ev.get("venue") if isinstance(ev.get("venue"), dict) else {}
    offers = [o for o in ev.get("offers") or [] if isinstance(o, dict)] if isinstance(ev.get("offers"), list) else []
    tix = (next((o for o in offers if str(o.get("type") or "").strip().lower() == "tickets" and o.get("url")), None)
           or next((o for o in offers if o.get("url")), None) or {})
    status = " ".join(str(o.get("status") or "") for o in offers)
    if ev.get("sold_out") is True:
        status += " sold out"
    return {"id": ev.get("id"), "datetime": ev.get("datetime") or ev.get("starts_at"),
            "venue": ven.get("name") or "", "city": ven.get("city") or "", "country": ven.get("country") or "",
            "tickets": tix.get("url") or "", "onsale": ev.get("on_sale_datetime") or "",
            "presale": ev.get("presale_datetime") or ev.get("presale") or "", "status": status,
            "rsvps": next((ev[k] for k in ("rsvp_count", "rsvps", "rsvp") if ev.get(k) is not None), None),
            "timezone": ev.get("timezone") or ven.get("timezone") or ""}


# Loose CSV headers, matched in this order so "On Sale Date Time" is read as the on-sale.
LISTING_COLS = {"rsvps": r"rsvp", "onsale": r"on.?sale", "presale": r"pre.?sale", "timezone": r"time.?zone|^tz$",
                "id": r"^(event.?)?id$", "datetime": r"date.?time|starts?.?at|^start$",
                "date": r"^(event |show )?date$", "time": r"^(event |show |start )?time$",
                "tickets": r"ticket|offer", "sold_out": r"sold.?out", "status": r"status",
                "city": r"(^|[^a-z])city\b|town", "country": r"country", "venue": r"venue|^name$"}


def _columns(header, pats) -> dict:
    out, used = {}, set()
    for key, pat in pats.items():
        for h in header:
            if h not in used and re.search(pat, h.strip().lower()):
                out[key] = h
                used.add(h)
                break
    return out


def _flat_csv(m: dict, row: dict) -> dict:
    get = lambda k: (row.get(m[k]) or "").strip() if k in m else ""  # noqa: E731
    flat = {k: get(k) for k in ("id", "datetime", "venue", "city", "country", "tickets", "onsale", "presale",
                                 "rsvps", "timezone")}
    if not flat["datetime"] and get("date"):
        flat["datetime"] = get("date") + (" " + get("time") if get("time") else "")
    status = get("status")
    so = get("sold_out").lower()
    if so in ("yes", "y", "true", "1", "x", "sold out"):
        status += " sold out"
    elif so in ("no", "n", "false", "0"):
        status += " available"
    flat["status"] = status
    flat["rsvps"] = flat["rsvps"] or None
    return flat


def _normalize(flat: dict) -> dict:
    raw = str(flat.get("datetime") or "").strip()
    at, has_time = _when(raw)
    clock = None
    if at is None and re.fullmatch(r"\d{4}-\d{2}-\d{2} .+", raw):   # a CSV date with a 12-hour time
        try:
            clock = _clock(raw[11:])
            at, has_time = datetime.fromisoformat(f"{raw[:10]}T{clock}"), True
        except ValueError:
            at = None
    status = str(flat.get("status") or "").lower()
    sold = True if re.search(r"sold.?out", status) else False if re.search(r"availab|on.?sale", status) else None
    tz = str(flat.get("timezone") or "").strip()
    try:
        tz = _zone(tz) if tz else ""
    except ValueError:
        tz = ""
    return {"id": _text(flat.get("id"), 40), "date": at.date().isoformat() if at else _day(raw),
            "time": at.strftime("%H:%M") if at and has_time else None,
            "aware": at if at is not None and at.tzinfo is not None and has_time else None, "tz": tz,
            "venue": _text(flat.get("venue"), 80), "city": _text(flat.get("city"), 60),
            "country": _text(flat.get("country"), 40), "tickets": _text(flat.get("tickets"), 500),
            "onsale": _when(flat.get("onsale"))[0], "presale": _when(flat.get("presale"))[0],
            "sold_out": sold, "rsvps": _count(flat.get("rsvps"))}


def read_listings(path: Path) -> list:
    """One saved listings file -> normalized listings. Raises ValueError when it can't be read."""
    if path.stat().st_size > MAX_FILE:
        raise ValueError("larger than 10 MB")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError("not readable JSON") from exc
        events = data.get("events") if isinstance(data, dict) else data
        if not isinstance(events, list):
            raise ValueError("expected a list of events")
        flats = [_flat_json(e) for e in events[:MAX_ROWS] if isinstance(e, dict)]
    else:
        from .sources.artist_csv import _read
        cols, rows = _read(path)
        m = _columns(cols, LISTING_COLS)
        if not ({"datetime", "date"} & set(m) and "city" in m):
            raise ValueError("needs a date and a city column")
        flats = [_flat_csv(m, r) for r in rows[:MAX_ROWS]]
    out = []
    for f in flats:
        x = _normalize(f)
        x["city_key"], x["venue_key"] = city_key(x["city"]), _venue_key(x["venue"])
        out.append(x)
    return out


def listings(act, today: date):
    """The newest saved Bandsintown listings, and RSVPs from the newest file that has any. None if no file."""
    from .sources.fan_pages import export_day
    files = _newest(act, _files(folder(act) / LISTINGS, {".json", ".csv"}), today)
    if not files:
        return None

    def meta(p, items):
        return {"file": p.name, "as_of": export_day(act, p, today).isoformat(), "items": items,
                "source": "Bandsintown API" if p.name.startswith("api-") else "Bandsintown export"}

    try:
        newest = meta(files[-1], read_listings(files[-1]))
    except (ValueError, OSError) as exc:
        raise ValueError(f"Check tour/{LISTINGS}/{files[-1].name}: {exc}") from None
    newest["rsvp_from"] = None
    for p in reversed(files):
        try:
            got = newest if p == files[-1] else meta(p, read_listings(p))
        except (ValueError, OSError):
            continue
        if any(x["rsvps"] is not None for x in got["items"]):
            newest["rsvp_from"] = got
            break
    return newest


def _match(up: list, items: list, pins: dict) -> tuple:
    """Each upcoming show's listings (by pinned ID, then city and date, then city and a day off), and the rest."""
    by_show, loose = {s["id"]: [] for s in up}, []
    for x in items:
        hit = next((s for s in up if x["id"] and pins.get(s["id"]) == x["id"]), None)
        if hit is None and x["city_key"] and x["date"]:
            same = [s for s in up if city_key(s["city"]) == x["city_key"]]
            pool = ([s for s in same if s["date"] == x["date"]]
                    or [s for s in same if abs((date.fromisoformat(s["date"]) - date.fromisoformat(x["date"])).days) == 1])
            if len(pool) > 1 and x["venue_key"]:
                pool = [s for s in pool if _venue_key(s.get("venue")) == x["venue_key"]] or pool
            hit = pool[0] if pool else None
        (by_show[hit["id"]] if hit else loose).append(x)
    return by_show, loose


def link_problem(url: str) -> str:
    """Why a ticket link looks like it won't go straight to the purchase page, or ''. Never fetched."""
    try:
        p = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return "not a link"
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if p.scheme not in ("http", "https") or not host:
        return "not a link"
    if p.scheme != "https":
        return "not https"
    if any(host == d or host.endswith("." + d) for d in SHORTENERS):
        return f"a short link ({host})"
    if any(host == d or host.endswith("." + d) for d in LINK_PAGES):
        return f"a link page ({host}), not a ticket page"
    segs = [s.lower() for s in p.path.split("/") if s]
    if re.match(r"livenation\.", host) and "event" not in segs:
        return "a Live Nation landing or artist page"
    if PAGE_SEGMENTS & set(segs):
        return "an artist or venue page"
    if "search" in segs or re.search(r"(^|&)(q|query|keyword|search)=", p.query):
        return "a search page"
    if not segs or segs[-1] in LANDING_LAST:
        return "a home or tour page"
    return ""


def _same_link(a: str, b: str) -> bool:
    def norm(u):
        p = urllib.parse.urlsplit(u.strip())
        return re.sub(r"^www\.", "", (p.hostname or "").lower()), p.path.rstrip("/"), p.query
    try:
        return norm(a) == norm(b)
    except ValueError:
        return False


def _hm(t: str) -> str:
    return f"{t} ({datetime.strptime(t, '%H:%M').strftime('%I:%M %p').lstrip('0')})"


def _show_dt(at: str) -> str:
    return at.replace("T", " ")


def _wall(at, zone):
    """A listing's time on the venue's clock: an offset time is converted, a plain one is as written."""
    if at is None:
        return ""
    if at.tzinfo is not None and zone is not None:
        at = at.astimezone(zone)
    return at.strftime("%Y-%m-%dT%H:%M")


def _read_seen(act) -> dict:
    p = folder(act) / SEEN
    if p.is_symlink():
        raise ValueError(f"Linked {p.name} files are not allowed")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, UnicodeDecodeError):
        raise ValueError(f"Check tour/{SEEN}. It could not be read and was kept.") from None
    if not isinstance(data, dict):
        raise ValueError(f"Check tour/{SEEN}. It could not be read and was kept.")
    return {k: [x for x in v if isinstance(x, dict)] for k, v in data.items() if isinstance(v, list)}


def remember(act, result: dict, today: date) -> None:
    """Note each event ID seen for a show, so a deleted-and-recreated listing shows up next time."""
    from .exports import write_private
    seen = _read_seen(act)
    changed = False
    for sh in result["shows"]:
        known = seen.setdefault(sh["id"], [])
        for eid in sh["event_ids"]:
            if eid and not any(isinstance(k, dict) and k.get("id") == eid for k in known):
                known.append({"id": eid, "first_seen": today.isoformat()})
                changed = True
    if changed:
        write_private(folder(act) / SEEN, json.dumps(seen, indent=1, ensure_ascii=False))


def _merge(items: list) -> list:
    """The same item from duplicate listings becomes one line that names the events."""
    out = []
    for it in items:
        hit = next((m for m in out if (m["level"], m["where"], m["text"]) == (it["level"], it["where"], it["text"])), None)
        if hit:
            hit["events"] += [e for e in it["events"] if e not in hit["events"]]
        else:
            out.append(dict(it, events=list(it["events"])))
    for m in out:
        if m["events"]:
            m["text"] = ("Events " if len(m["events"]) > 1 else "Event ") + ", ".join(m["events"]) + ": " + m["text"]
    return out


def _tour_rows(act, today):
    from .records import read
    from .ticket_review import reviewed_tour
    return reviewed_tour(read(act), today)


def check(act, today: date | None = None, *, tour=None, data=False) -> dict:
    """Every upcoming show against its Bandsintown listing. Items are {"level": "fix"|"check", "where", "text"}."""
    from .desks import shows
    from .records import local_day
    today = today or local_day(act)
    rows = {t["id"]: t for t in (tour if tour is not None else _tour_rows(act, today))}
    data = listings(act, today) if data is False else data
    seen = _read_seen(act)
    up = sorted((s for s in shows(act) if s["date"] >= today.isoformat()), key=lambda s: (s["date"], s["city"]))
    info = {s["id"]: details(s) for s in up}
    pins = {sid: d.get("bandsintown_id") for sid, (d, _) in info.items() if d.get("bandsintown_id")}
    by_show, loose = _match(up, data["items"], pins) if data else ({s["id"]: [] for s in up}, [])
    out = {"listings": {k: data[k] for k in ("file", "as_of", "source")} if data else None,
           "shows": [], "loose": [], "notes": []}
    if data is None and up:
        out["notes"].append(f"No Bandsintown listings saved yet. Save an export in {FOLDER}/{LISTINGS}/ or run tour fetch.")
    elif data and (today - date.fromisoformat(data["as_of"])).days > STALE_DAYS:
        out["notes"].append(f"The newest Bandsintown listings are from {data['as_of']}. Save a fresh export or run tour fetch.")
    for s in up:
        d, bad = info[s["id"]]
        items, ctx = [], {"event": ""}

        def add(level, where, text):
            items.append({"level": level, "where": where, "text": text, "events": [ctx["event"]] if ctx["event"] else []})

        for key in bad:
            add("check", "show record", f"The {LABELS[key]} on this show can't be read. Set it again with tour set.")
        zone = ZoneInfo(d["tz"]) if d.get("tz") else None
        b = d.get("brief_presale")
        if b and d.get("presale"):
            if zone is None:
                add("check", "show record", "Set the venue's time zone (tour set --tz Area/City) to compare the brief's presale.")
            else:
                local = datetime.fromisoformat(b["at"]).replace(tzinfo=ZoneInfo(b["tz"])).astimezone(zone)
                if local.strftime("%Y-%m-%dT%H:%M") != d["presale"]:
                    add("fix", "brief", f"Presale: the brief says {_show_dt(b['at'])} {b['tz']}, which is "
                        f"{local.strftime('%Y-%m-%d %H:%M')} in {_text(s['city'], 40)}. The show record says presale opens "
                        f"{_show_dt(d['presale'])} local. Correct the brief or the record before it goes out.")
        matched = by_show[s["id"]]
        ids = [x["id"] for x in matched if x["id"]]
        if data:
            if not matched:
                add("fix", "Bandsintown", "No Bandsintown listing for this show. Add it."
                    + (f" Pinned event {d['bandsintown_id']} isn't in the listings." if d.get("bandsintown_id") else ""))
            if len(matched) > 1:
                add("fix", "Bandsintown", f"{len(matched)} listings for this one show (events {', '.join(ids) or 'without IDs'}). "
                    "Keep one and delete the rest, so RSVPs and links aren't split.")
            earlier = ([d["bandsintown_id"]] if d.get("bandsintown_id") else
                       [k.get("id") for k in seen.get(s["id"], []) if isinstance(k, dict) and k.get("id") not in ids])
            if ids and earlier and not set(earlier) & set(ids):
                add("fix", "Bandsintown", f"The event ID changed from {_text(earlier[-1], 40)} to {', '.join(ids)}. The listing "
                    "was likely deleted and recreated: its RSVPs started over, and links, ads and posts to the old event "
                    f"are dead. Update them, then pin the new ID: tour set {s['id']} --bit-id {ids[0]}")
        why = _sold_out(s, rows.get(s["id"]))
        opens = _sale_opens(d)
        for x in matched:
            ctx["event"] = (x["id"] or "without an ID") if len(matched) > 1 else ""
            start = d.get("start")
            if x["aware"] is not None and zone is not None:
                conv = x["aware"].astimezone(zone)
                as_written = (x["date"], x["time"])
                l_day, l_time = conv.date().isoformat(), conv.strftime("%H:%M")
                if (l_day, l_time) != (s["date"], start or l_time) and as_written == (s["date"], start or x["time"]):
                    add("fix", "Bandsintown", f"The time zone is off. Bandsintown has {x['time']} at UTC"
                        f"{x['aware'].strftime('%z')[:3]}:{x['aware'].strftime('%z')[3:]}, which is {l_time} at the venue "
                        f"({d['tz']}). Set the event's time zone to the venue's.")
                    l_day, l_time = as_written
            else:
                l_day, l_time = x["date"], x["time"]
                if x["tz"] and d.get("tz") and x["tz"] != d["tz"]:
                    add("fix", "Bandsintown", f"Bandsintown's time zone is {x['tz']}. The venue is in {d['tz']}.")
            if l_day and l_day != s["date"]:
                add("fix", "Bandsintown", f"Bandsintown lists {l_day}. The show is on {s['date']}. "
                    "A time zone or a typo can move the date.")
            if start and l_time and l_time != start:
                add("fix", "Bandsintown", f"Bandsintown lists {_hm(l_time)}. The show record says {_hm(start)}. "
                    "Correct whichever is wrong.")
            elif not start and l_time:
                add("check", "show record", f"Bandsintown lists {_hm(l_time)}. Add the start time to the show "
                    f"record (tour set {s['id']} --start HH:MM) to check it.")
            if x["city_key"] and x["city_key"] != city_key(s["city"]):
                add("fix", "Bandsintown", f"Bandsintown lists the city as {x['city']}. The show is in {_text(s['city'], 40)}.")
            if s.get("venue") and x["venue_key"] and _venue_key(s["venue"]) not in x["venue_key"] \
                    and x["venue_key"] not in _venue_key(s["venue"]):
                add("fix", "Bandsintown", f"Bandsintown lists the venue as {x['venue']}. The show record says "
                    f"{_text(s['venue'], 60)}.")
            for key, label in (("onsale", "on-sale"), ("presale", "presale")):
                theirs = _wall(x[key], zone)
                if theirs and d.get(key) and theirs != d[key]:
                    add("fix", "Bandsintown", f"Bandsintown's {label} is {_show_dt(theirs)}. The show record says "
                        f"{_show_dt(d[key])} local.")
            sale = min([v for v in (opens, _wall(x["presale"], zone), _wall(x["onsale"], zone)) if v], default="")
            if not x["tickets"]:
                hint = ""
                if s.get("tickets"):
                    p = link_problem(s["tickets"])
                    hint = (f" The show record's link is {p}, so find the purchase page first." if p
                            else " The show record has one.")
                if sale and sale[:10] <= today.isoformat():
                    add("fix", "Bandsintown", f"No ticket link, and tickets have been on sale since {_show_dt(sale)}. "
                        "Add the link to the purchase page." + hint)
                elif sale and (date.fromisoformat(sale[:10]) - today).days <= SOON_DAYS:
                    add("fix", "Bandsintown", f"Tickets go on sale {_show_dt(sale)}. Add the link to the purchase "
                        "page by then." + hint)
                elif not sale:
                    add("check", "show record", f"No ticket link and no on-sale time on record. "
                        f"Set one with tour set {s['id']} --onsale.")
            else:
                p = link_problem(x["tickets"])
                if p:
                    add("fix", "Bandsintown", f"The ticket link is {p}. Bandsintown takes only a link that goes "
                        "straight to the purchase page.")
                if s.get("tickets") and not _same_link(x["tickets"], s["tickets"]):
                    add("check", "Bandsintown", f"Bandsintown's ticket link differs from the show record's. "
                        "Check which one is the purchase page.")
            if why and x["sold_out"] is not True:
                add("fix", "Bandsintown", f"The show record says sold out ({why}), but the listing isn't marked "
                    "sold out. Mark it sold out in Bandsintown.")
            elif not why and x["sold_out"] is True:
                add("check", "show record", f"Bandsintown marks this sold out, but the show record doesn't. Check "
                    f"with the promoter, then tour set {s['id']} --sold-out 'where it says so'.")
        out["shows"].append({"id": s["id"], "city": _text(s["city"], 40), "date": s["date"],
                             "venue": _text(s.get("venue"), 60), "sale_opens": opens, "event_ids": ids,
                             "items": _merge(items)})
    for x in loose:
        if x["date"] and x["date"] >= today.isoformat():
            out["loose"].append({"level": "check", "where": "Bandsintown",
                                 "text": f"Bandsintown lists {x['city'] or 'a show'} on {x['date']}"
                                         + (f" at {x['venue']}" if x["venue"] else "")
                                         + (f" (event {x['id']})" if x["id"] else "")
                                         + " with no show on the books. Add it with show add, or delete the listing."})
        elif not x["date"]:
            out["loose"].append({"level": "check", "where": "Bandsintown",
                                 "text": f"A listing{' (event ' + x['id'] + ')' if x['id'] else ''} has no readable date."})
    return out


# ---------------- demand by city ----------------

SIGNUP_COLS = {"city": r"^(fan |home )?(city|town|metro)\b|^location$|^market$", "country": r"country",
               "count": r"^(count|total|sign.?ups?|fans|subscribers|members|people|contacts)$"}


def signups_by_city(act, today: date | None = None, notes: list | None = None) -> list:
    """Fan sign-ups per city, one entry per source: [{"key", "city", "value", "source", "as_of", "file"}].

    Reads the newest CSV per source in tour/signups/ (the source is the file name without its date).
    A count column is summed; otherwise each row is one sign-up. Only city, country and count are read:
    emails, phone numbers and names in the export are never kept."""
    from .records import local_day
    from .sources.artist_csv import _read, _scoped_rows
    from .sources.base import num
    from .sources.fan_pages import export_day
    today = today or local_day(act)
    notes = notes if notes is not None else []
    groups = {}
    for p in _files(folder(act) / SIGNUPS, {".csv"}):
        label = re.sub(r"[-_ ]*20\d\d-\d\d-\d\d[-_ ]*", " ", p.stem).strip(" -_") or "sign-ups"
        groups.setdefault(_text(label, 40), []).append(p)
    out = []
    for label, paths in sorted(groups.items()):
        p = _newest(act, paths, today)[-1]
        try:
            if p.stat().st_size > MAX_FILE:
                raise ValueError("larger than 10 MB")
            cols, rows = _read(p)
            rows, _ = _scoped_rows(act, cols, rows)
        except (ValueError, OSError) as exc:
            notes.append(f"{FOLDER}/{SIGNUPS}/{p.name}: could not read ({exc})")
            continue
        m = _columns(cols, SIGNUP_COLS)
        if "city" not in m:
            notes.append(f"{FOLDER}/{SIGNUPS}/{p.name}: no city column, skipped")
            continue
        cities, blank = {}, 0
        for r in rows:
            name = (r.get(m["city"]) or "").split(",")[0]
            key = city_key(name)
            n = num(r.get(m["count"])) if "count" in m else 1
            if not key or n is None or n < 0:
                blank += 1
                continue
            hit = cities.setdefault(key, {"key": key, "city": _text(name, 40), "value": 0})
            hit["value"] += int(n)
        if blank:
            notes.append(f"{FOLDER}/{SIGNUPS}/{p.name}: {blank} rows without a city or count, left out")
        as_of = export_day(act, p, today).isoformat()
        out.extend({**c, "source": label, "as_of": as_of, "file": p.name} for c in cities.values())
    out.extend(_fan_list_by_city(act, today, notes))
    return out


def _fan_list_by_city(act, today, notes) -> list:
    """Opted-in fans per city from the in-house fan list (the fans desk), as its own source.

    Counts only. It is kept apart from the sign-up exports, since one fan can be on both."""
    try:
        from . import fans
        counts = fans.by_city(act)
    except (ImportError, OSError, ValueError) as exc:
        if not isinstance(exc, ImportError):
            notes.append(f"fan list: could not read ({exc})")
        return []
    cities = {}
    for name, n in (counts or {}).items():
        key = city_key(str(name))
        if not key or not isinstance(n, int) or n <= 0:
            continue
        hit = cities.setdefault(key, {"key": key, "city": _text(str(name), 40), "value": 0})
        hit["value"] += n
    return [{**c, "source": "fan list", "as_of": today.isoformat(), "file": "fans/"} for c in cities.values()]


def listeners_by_city(act) -> dict:
    """Spotify for Artists listeners by city, from the last pull: {key: {"city", "value", "rank", "as_of"}}."""
    from .records import local_day
    from .sources import load
    snap = load(act.home).get("spotify_for_artists") or {}
    t = (snap.get("tables") or {}).get("cities")
    if not snap.get("ok") or not t or not t.get("rows"):
        return {}
    cols = [str(c).lower() for c in t.get("columns") or []]
    vi = next((i for i, c in enumerate(cols) if re.search(r"listener|stream|play", c)), None)
    as_of = local_day(act, float(snap.get("pulled_at") or 0)).isoformat()
    out = {}
    for i, row in enumerate(t["rows"]):
        key = city_key(row[0] if row else "")
        if key and key not in out:
            v = row[vi] if vi is not None and vi < len(row) and isinstance(row[vi], (int, float)) else None
            out[key] = {"city": _text(row[0], 40), "value": v, "rank": i + 1, "as_of": as_of,
                        "source": "Spotify for Artists"}
    return out


def _figure(kind, value, source, as_of) -> str:
    return f"{value:,} {kind} ({source}, {as_of})"


def demand_map(act, today: date | None = None, *, tour=None, data=False) -> dict:
    """Interest per upcoming show against the room, and cities with demand but no show."""
    from .desks import shows
    from .records import local_day
    today = today or local_day(act)
    notes = []
    rows = {t["id"]: t for t in (tour if tour is not None else _tour_rows(act, today))}
    data = listings(act, today) if data is False else data
    signups = signups_by_city(act, today, notes)
    listen = listeners_by_city(act)
    up = sorted((s for s in shows(act) if s["date"] >= today.isoformat()), key=lambda s: (s["date"], s["city"]))
    rsvp = (data or {}).get("rsvp_from")
    if rsvp:
        pins = {s["id"]: details(s)[0].get("bandsintown_id") for s in up}
        by_show, _ = _match(up, rsvp["items"], {k: v for k, v in pins.items() if v})
    else:
        by_show = {}
    out = {"shows": [], "routes": [], "notes": notes}
    for s in up:
        key, cap = city_key(s["city"]), s.get("cap")
        days = (date.fromisoformat(s["date"]) - today).days
        got = [x["rsvps"] for x in by_show.get(s["id"], []) if x["rsvps"] is not None]
        rsvps = ({"value": sum(got), "source": rsvp["source"], "as_of": rsvp["as_of"], "listings": len(got)}
                 if got else None)
        mine = [x for x in signups if x["key"] == key]
        heard = listen.get(key)
        row = rows.get(s["id"]) or {}
        d, _ = details(s)
        sold_out = _sold_out(s, row)
        base = {"show": s["id"], "city": _text(s["city"], 40), "date": s["date"], "cap": cap, "days_out": days}
        figures = ([("rsvps", "RSVPs", rsvps)] if rsvps else []) + [("signups", "sign-ups", x) for x in mine]
        signals = []
        if cap and figures:
            fig, word, top = max(figures, key=lambda f: f[2]["value"])
            said = _figure(word, top["value"], top["source"], top["as_of"])
            if top["value"] >= cap:
                text = (f"Already sold out, with {said} for a {cap:,}-cap room. Consider a second date." if sold_out
                        else f"{said} for a {cap:,}-cap room. Could sell out in presale: consider a bigger room "
                             "or a second date.")
                signals.append({**base, "kind": "over_cap", "figure": fig, "value": top["value"],
                                "source": top["source"], "as_of": top["as_of"], "text": text})
            elif not sold_out and days <= LOW_DAYS and top["value"] < LOW_SHARE * cap:
                signals.append({**base, "kind": "low_interest", "figure": fig, "value": top["value"],
                                "source": top["source"], "as_of": top["as_of"],
                                "text": f"Only {said} for a {cap:,}-cap room, {days} days out. Check the local push."})
        out["shows"].append({**base, "venue": _text(s.get("venue"), 60), "sale_opens": _sale_opens(d),
                             "rsvps": rsvps, "signups": mine, "listeners": heard, "signals": signals,
                             "sold_out": sold_out,
                             "tickets": ({"sold": row["sold"], "cap": cap, "as_of": row.get("count_date")}
                                         if row.get("sold") is not None else None)})
    booked = {city_key(s["city"]) for s in up}
    routes = {}
    for x in signups:
        if x["key"] not in booked and x["value"] >= ROUTE_MIN_SIGNUPS:
            routes.setdefault(x["key"], {"city": x["city"], "signups": [], "listeners": None})["signups"].append(x)
    for key, heard in listen.items():
        if key not in booked and heard["rank"] <= ROUTE_LISTENER_RANK:
            routes.setdefault(key, {"city": heard["city"], "signups": [], "listeners": None})["listeners"] = heard
    ranked = sorted(routes.values(), key=lambda r: (-max([x["value"] for x in r["signups"]] or [0]),
                                                     (r["listeners"] or {}).get("rank", 99), r["city"]))
    for r in ranked[:ROUTE_LIMIT]:
        said = [_figure("sign-ups", x["value"], x["source"], x["as_of"]) for x in r["signups"]]
        if r["listeners"]:
            said.append(f"#{r['listeners']['rank']} city for Spotify listeners (imported {r['listeners']['as_of']})")
        out["routes"].append({"show": None, "city": r["city"], "date": None, "cap": None, "kind": "no_show_city",
                              "signups": r["signups"], "listeners": r["listeners"],
                              "text": f"{r['city']}: {' · '.join(said)}. No show booked. For routing the next run."})
    return out


def demand_signals(act, today: date | None = None, **kw) -> list:
    """Every demand flag as a plain dict, for other desks to act on. Kinds: over_cap, low_interest, no_show_city.
    Each has city, show (or None), date, cap, text, and its figures with their source and date."""
    m = demand_map(act, today, **kw)
    return [sig for s in m["shows"] for sig in s["signals"]] + m["routes"]


def desk(act, today: date | None = None, *, tour=None) -> dict:
    """The demand map and the Bandsintown check, from one read of the listings."""
    from .records import local_day
    today = today or local_day(act)
    tour = tour if tour is not None else _tour_rows(act, today)
    data = listings(act, today)
    return {"map": demand_map(act, today, tour=tour, data=data), "check": check(act, today, tour=tour, data=data)}


def contribute(s, act, today, add) -> None:
    """Brief items: demand signals, a Bandsintown fix count per show, routing cities, and stale listings."""
    view = desk(act, today, tour=s["tour"])
    s["tour_desk"] = view

    def when(x):
        opens = (x.get("sale_opens") or "")[:10]
        return opens if opens >= today.isoformat() else x["date"]

    for x in view["map"]["shows"]:
        for sig in x["signals"]:
            if sig["kind"] == "over_cap":
                add("Live", ("Consider a second date · " if x["sold_out"] else "Could sell out · ") + x["city"],
                    sig["text"], when(x), tab="tour", show=x["show"], rank=2, reason="Demand")
            else:
                add("Live", f"Low interest · {x['city']}", sig["text"], x["date"], tab="tour", show=x["show"],
                    rank=4, reason="Demand")
    for sh in view["check"]["shows"]:
        fixes = [i for i in sh["items"] if i["level"] == "fix"]
        if fixes:
            opens = (sh["sale_opens"] or "")[:10]
            due = today.isoformat() if opens and opens <= today.isoformat() else (opens or sh["date"])
            more = f" {len(fixes) - 1} more: mimh -a {act.slug} tour check." if len(fixes) > 1 else ""
            add("Live", f"Fix Bandsintown · {sh['city']}", fixes[0]["text"] + more, due, tab="tour", show=sh["id"],
                rank=3, reason="Bandsintown")
    if view["map"]["routes"]:
        add("Live", "Demand with no show", " ".join(r["text"] for r in view["map"]["routes"][:3]), tab="tour",
            rank=6, reason="Routing")
    stale = [n for n in view["check"]["notes"] if "newest Bandsintown" in n]
    if stale:
        add("Data", "Refresh Bandsintown listings", stale[0], tab="tour", rank=6, reason="Source check")


# ---------------- the optional read-only API fetch ----------------

def _artist_path(name: str) -> str:
    # Bandsintown's documented escapes for these characters in an artist name, then ordinary encoding.
    for ch, code in (("/", "%252F"), ("?", "%253F"), ("*", "%252A"), ('"', "%27C")):
        name = name.replace(ch, code)
    return urllib.parse.quote(name, safe="%")


def _get(url: str):
    from urllib import error as urlerror
    from urllib import request as urlrequest
    from .net import redirected, urlopen
    req = urlrequest.Request(url, headers={"Accept": "application/json", "User-Agent": "mimh-tour/1"})
    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read(MAX_FILE + 1)
    except urlerror.HTTPError as exc:   # the message never includes the address: it carries the app ID
        try:
            exc.close()
        except Exception:  # noqa: BLE001  an error with no body has nothing to close
            pass
        if redirected(exc):
            raise ValueError(f"Bandsintown redirected the request ({exc.code}). Nothing was followed.") from None
        raise ValueError(f"Bandsintown answered {exc.code}. Check the artist name and your app ID.") from None
    except (urlerror.URLError, OSError) as exc:
        raise ValueError(f"Can't reach Bandsintown ({type(getattr(exc, 'reason', exc)).__name__})") from None
    if len(raw) > MAX_FILE:
        raise ValueError("Bandsintown's answer is larger than 10 MB")
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Bandsintown's answer isn't readable JSON") from None


def _drop_app_id(value):
    """Bandsintown puts the caller's app_id on the event and ticket links it returns. Take it off every link
    before anything is checked or saved; the other parameters stay as they are."""
    if isinstance(value, dict):
        return {k: _drop_app_id(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_drop_app_id(v) for v in value]
    if isinstance(value, str) and "app_id" in value.lower() and "?" in value:
        u = urllib.parse.urlsplit(value)
        keep = [p for p in u.query.split("&") if p and p.split("=", 1)[0].lower() != "app_id"]
        return urllib.parse.urlunsplit(u._replace(query="&".join(keep)))
    return value


def fetch(act, today: date | None = None, *, get=None) -> Path:
    """Read the artist's upcoming events from the public API and save them as the newest listings file."""
    from .exports import write_private
    from .records import local_day
    today = today or local_day(act)
    cfg = (act.sources or {}).get("bandsintown")
    cfg = cfg if isinstance(cfg, dict) else {}
    if any(re.search(r"app.?id|key|token|secret", str(k), re.I) for k in cfg):
        raise ValueError("Keep the Bandsintown app ID out of act.json. Set BANDSINTOWN_APP_ID in the environment.")
    artist = str(cfg.get("artist") or "").strip()
    if not artist or len(artist) > 120:
        raise ValueError('Set sources.bandsintown.artist in act.json to the artist name as Bandsintown has it')
    app_id = os.environ.get("BANDSINTOWN_APP_ID", "").strip()
    if not app_id:
        raise ValueError("Set BANDSINTOWN_APP_ID in the environment to your own Bandsintown app ID")
    url = (f"{API}/artists/{_artist_path(artist)}/events?"
           + urllib.parse.urlencode({"app_id": app_id, "date": "upcoming"}))
    data = (get or _get)(url)
    if isinstance(data, dict):
        said = _text(data.get("errorMessage") or data.get("error") or data.get("message") or "", 120)
        raise ValueError("Bandsintown didn't return events" + (f": {said}" if said else ""))
    if not isinstance(data, list):
        raise ValueError("Bandsintown didn't return a list of events")
    keep = ("id", "datetime", "starts_at", "on_sale_datetime", "venue", "offers", "lineup", "title", "url",
            "sold_out", "presale", "timezone")
    events = [_drop_app_id({k: e[k] for k in keep if k in e}) for e in data[:MAX_ROWS] if isinstance(e, dict)]
    body = json.dumps({"source": "Bandsintown API", "fetched_at": int(time.time()), "events": events},
                      indent=1, ensure_ascii=False)
    if app_id in body:
        raise ValueError("Bandsintown's answer contains the app ID. Nothing was saved.")
    return write_private(folder(act) / LISTINGS / f"api-{today.isoformat()}.json", body)


# ---------------- the command line ----------------

def register(sub):
    t = sub.add_parser("tour", help="tour desk: map (demand by city against the room), check (Bandsintown against "
                                    "the show records), fetch (read-only Bandsintown API), or set <show> details")
    t.add_argument("action", nargs="?", choices=["map", "check", "fetch", "set"], default="map")
    t.add_argument("shows", nargs="*", help="show IDs, for set")
    t.add_argument("--start", help="show start time, HH:MM in the venue's local time")
    t.add_argument("--tz", help="the venue's time zone, like Europe/London")
    t.add_argument("--onsale", help="general on-sale, 'YYYY-MM-DD HH:MM' local")
    t.add_argument("--presale", help="presale opens, 'YYYY-MM-DD HH:MM' local")
    t.add_argument("--brief-presale", dest="brief_presale",
                   help="what the marketing brief says, 'YYYY-MM-DD HH:MM Europe/London'")
    t.add_argument("--sold-out", dest="sold_out", help="where it says sold out, like 'promoter email 3/4'")
    t.add_argument("--not-sold-out", dest="not_sold_out", action="store_true")
    t.add_argument("--bit-id", dest="bit_id", help="pin the show's Bandsintown event ID")


def _print_check(res: dict) -> int:
    lst = res["listings"]
    print(f"Bandsintown check · {lst['source']} {lst['as_of']} ({lst['file']})" if lst else "Bandsintown check")
    fixes = checks = 0
    for sh in res["shows"]:
        if not sh["items"]:
            continue
        print(f"\n{sh['city']} · {sh['date']}" + (f" · {sh['venue']}" if sh["venue"] else "") + f" ({sh['id']})")
        for i in sh["items"]:
            print(f"  {i['level']:<5} {i['where']:<11} {i['text']}")
            fixes += i["level"] == "fix"
            checks += i["level"] == "check"
    if res["loose"]:
        print("\nListings with no show")
        for i in res["loose"]:
            print(f"  check {i['where']:<11} {i['text']}")
            checks += 1
    for n in res["notes"]:
        print(f"\nnote: {n}")
    print(f"\n{fixes} to fix, {checks} to check. Apply fixes by hand in Bandsintown for Artists. "
          "Nothing was changed there.")
    return 0


def _print_map(act, m: dict) -> int:
    print(f"{act.act} demand map. Signals to check, not predictions.")
    for x in m["shows"]:
        print(f"\n{x['city']} · {x['date']}" + (f" · {x['venue']}" if x["venue"] else "")
              + (f" · cap {x['cap']:,}" if x["cap"] else " · cap unknown"))
        r = x["rsvps"]
        print("  RSVPs      " + (f"{r['value']:,} ({r['source']}, {r['as_of']})"
                                 + (f" across {r['listings']} listings" if r["listings"] > 1 else "") if r else "unknown"))
        print("  Sign-ups   " + (" · ".join(f"{s['value']:,} ({s['source']}, {s['as_of']})" for s in x["signups"])
                                 or "unknown"))
        h = x["listeners"]
        print("  Listeners  " + (f"{h['value']:,.0f} (#{h['rank']}, {h['source']}, imported {h['as_of']})"
                                 if h and h["value"] is not None else
                                 f"#{h['rank']} city ({h['source']}, imported {h['as_of']})" if h else "unknown"))
        for sig in x["signals"]:
            print(f"  ! {sig['text']}")
        t = x["tickets"]   # ticket sales go last
        print("  Tickets    " + (f"{t['sold']:,}/{t['cap'] or '-'} as of {t['as_of']}" if t else "no count yet"))
    if not m["shows"]:
        print(f"\nNo upcoming shows. Add one with mimh -a {act.slug} show add CITY YYYY-MM-DD --cap N")
    if m["routes"]:
        print("\nDemand with no show")
        for r in m["routes"]:
            print(f"  {r['text']}")
    for n in m["notes"]:
        print(f"note: {n}")
    return 0


def run(act, a) -> int:
    from .records import local_day
    today = local_day(act)
    if a.action == "set":
        hits = set_details(act, a.shows, start=a.start, tz=a.tz, onsale=a.onsale, presale=a.presale,
                           brief_presale=a.brief_presale, sold_out=a.sold_out, not_sold_out=a.not_sold_out,
                           bandsintown_id=a.bit_id)
        for h in hits:
            d, _ = details(h)
            print(f"{h['id']} · {h['city']} {h['date']} · " + (", ".join(
                f"{LABELS[k]} {v if not isinstance(v, dict) else v['at'].replace('T', ' ') + ' ' + v['tz']}"
                for k, v in d.items()) or "no tour details") + (" · marked sold out" if h.get("sold_out") else ""))
        return 0
    if a.action == "map":
        return _print_map(act, demand_map(act, today))
    if a.action == "fetch":
        path = fetch(act, today)
        print(f"Saved {FOLDER}/{LISTINGS}/{path.name}. Read only: nothing was changed on Bandsintown.")
    res = check(act, today)
    if res["listings"]:
        remember(act, res, today)
    return _print_check(res)
