"""Chartex (chartex.com): TikTok sounds, creates and views, Spotify followers and monthly listeners,
and the Shazam watcher: daily Shazams per song, with a spike alert. A Shazam spike can have several sources.
Check TikTok, Reels, airplay and release events independently.

Docs: https://chartex.com/apidocs/getting-started  Base: https://api.chartex.com/external/v1/
Auth: X-APP-ID and X-APP-TOKEN headers, from CHARTEX_APP_ID and CHARTEX_APP_TOKEN.

act.json:
  "chartex": {"spotify_artist_id": "...",
              "songs": [{"title": "Night Swim", "spotify_track_id": "..."}],
              "tiktok_sounds": [{"title": "Night Swim (sped up)", "id": "7301...", "target": 1200}],
              "days": 28}

Metric names are passed through as Chartex reports them (e.g. "tiktok-creates").
"""
from __future__ import annotations

import os
import urllib.parse
from datetime import date

from .base import http_json, num, snapshot, spikes

BASE = "https://api.chartex.com/external/v1"
SHAZAM_CHECK = (" · Check TikToks and Reels alongside radio, syncs and DJ sets. "
                "Shazams alone cannot identify the source or predict a viral hit.")


def _rows(payload: dict) -> list[dict]:
    rows = (payload.get("data") or {}).get("statistics") or []
    return sorted((row for row in rows if row.get("date")), key=lambda r: r["date"])


def _series(rows: list[dict], field: str) -> list:
    return [[r.get("date"), num(r.get(field))] for r in rows if r.get("date")]


def _weeks(points):
    """Return comparable weeks only when the source has full, consecutive days."""
    def total(n):
        if len(points)<n:
            return None
        period = points[-n:]
        try:
            days = [date.fromisoformat(d) for d,_ in period]
        except (ValueError, TypeError):
            return None
        if any((b-a).days != 1 for a,b in zip(days,days[1:])):
            return None
        if any(v is None or v < 0 or not float(v).is_integer() for _,v in period):
            return None
        return sum(int(v) for _,v in period[:7])
    return total(7), total(14)


def _combined(snap,rows,total_col,day_col,expected,key,label,source):
    dates = {r[day_col] for r in rows}
    if len(dates)!=1 or len(rows)!=expected or any(r[total_col] is None for r in rows):
        snap["notes"].append(f"{label} omitted. Check for missing values, gaps or different reporting dates.")
        return False
    snap["kpis"][key] = {"label":label,"value":sum(r[total_col] for r in rows),
                          "as_of":next(iter(dates)), "note":source}
    return True


def _change(now: float | None, prior: float | None) -> str:
    if now is None or prior is None:
        return "–"
    if not prior:
        return "new" if now else "0%"
    return f"{(now - prior) / prior:+.0%}"


def pull(act, cfg: dict, get=None) -> dict:
    snap = snapshot("chartex", "Chartex")
    app_id, token = os.environ.get("CHARTEX_APP_ID"), os.environ.get("CHARTEX_APP_TOKEN")
    if get is None:
        if not (app_id and token):
            snap.update(ok=False, error="CHARTEX_APP_ID / CHARTEX_APP_TOKEN not set")
            return snap
        hdr = {"X-APP-ID": app_id, "X-APP-TOKEN": token, "Accept": "application/json"}
        get = lambda path, **q: http_json("GET", f"{BASE}{path}?{urllib.parse.urlencode(q)}", hdr)  # noqa: E731
    days = int(cfg.get("days", 28))

    # artist: Spotify followers + monthly listeners, TikTok creates/views, Shazam
    aid = (cfg.get("spotify_artist_id") or "").strip()
    if aid:
        try:
            rows = _rows(get(f"/artists/{urllib.parse.quote(aid)}/stats/all/", mode="daily",
                             limit_by_latest_days=max(days, 90)))
            for f, label in (("spotify-monthly-listeners", "Spotify monthly listeners"),
                             ("spotify-followers", "Spotify followers"),
                             ("tiktok-creates", "TikTok creates (artist, daily)"),
                             ("tiktok-views", "TikTok views (artist, daily)"),
                             ("tiktok-followers", "TikTok followers"),
                             ("instagram-followers", "Instagram followers"),
                             ("shazam-counts", "Shazams (daily)")):
                pts = _series(rows, f)
                if any(v is not None for _, v in pts):
                    snap["series"][f] = {"label": label, "points": pts}
                    last = next(((d, v) for d, v in reversed(pts) if v is not None), None)
                    if last:
                        snap["kpis"][f] = {"label": label, "value": last[1], "as_of": last[0],
                                           "note": "Chartex artist stats"}
            a = spikes(snap["series"].get("shazam-counts", {}).get("points", []), kind="shazam_spike",
                       title=f"{act.act} Shazams are spiking", floor=int(cfg.get("shazam_floor", 20)))
            if a:
                a["detail"] += SHAZAM_CHECK
                snap["alerts"].append(a)
        except Exception as e:  # noqa: BLE001  one failed call never sinks the snapshot
            snap["notes"].append(f"artist {aid}: {e}")

    # songs: per-song TikTok creates and Spotify streams as Chartex reports them, plus Shazams
    table, shz = [], []
    tracked_tracks = set()
    for s in cfg.get("songs", []):
        tid, title = s.get("spotify_track_id"), s.get("title") or s.get("spotify_track_id")
        if not tid or tid in tracked_tracks:
            snap["notes"].append(f"Skipped missing or repeated song ID for {title}")
            continue
        tracked_tracks.add(tid)
        try:
            rows = _rows(get(f"/songs/{urllib.parse.quote(tid)}/spotify/stats/all/", mode="daily",
                             limit_by_latest_days=days))
            creates = _series(rows, "tiktok-creates")
            c7,p7 = _weeks(creates)
            if c7 is None:
                snap["notes"].append(f"{title} lacks a complete week of TikTok creates.")
            last_streams = next((v for _, v in reversed(_series(rows, "spotify-streams")) if v is not None), None)
            table.append([title, c7, _change(c7, p7), last_streams, rows[-1]["date"] if rows else ""])
            snap["series"][f"song:{tid}:tiktok-creates"] = {"label": f"{title}: TikTok creates", "points": creates}
            a = spikes(creates, title=f"{title} is spiking on TikTok")
            if a:
                snap["alerts"].append(a)
            sz = _series(rows, "shazam-counts")
            if any(v is not None for _, v in sz):
                s7,sp7 = _weeks(sz)
                last = next(((d, v) for d, v in reversed(sz) if v is not None), ("", None))
                shz.append([title, s7, _change(s7, sp7), last[1], last[0]])
                snap["series"][f"song:{tid}:shazam"] = {"label": f"{title}: Shazams", "points": sz}
                a = spikes(sz, title=f"{title} is being Shazamed", floor=int(cfg.get("shazam_floor", 20)),
                           kind="shazam_spike")
                if a:
                    a["detail"] += SHAZAM_CHECK
                    snap["alerts"].append(a)
        except Exception as e:  # noqa: BLE001
            snap["notes"].append(f"song {title}: {e}")
    if shz:
        shz.sort(key=lambda r: -(r[1] or 0))
        snap["tables"]["shazam"] = {"label": "Shazam watcher", "columns":
                                    ["Song", "Shazams, last 7 days", "vs prior week", "Latest day", "As of"], "rows": shz}
        _combined(snap,shz,1,4,len(tracked_tracks),"shazams_7d","Shazams, 7 days","Chartex song stats")
    if table:
        table.sort(key=lambda r: -(r[1] or 0))
        snap["tables"]["songs"] = {"label": "Songs (Chartex)", "columns":
                                   ["Song", "TikTok creates, last 7 days", "vs prior week", "Spotify streams (latest day)", "As of"],
                                   "rows": table}

    # TikTok sounds: creates per day, and where they come from
    sounds, countries, tracked_sounds = [], {}, set()
    for s in cfg.get("tiktok_sounds", []):
        sid = str((s.get("id") if isinstance(s, dict) else s) or "").strip()
        if not sid or sid in tracked_sounds:
            snap["notes"].append("Skipped missing or repeated sound ID")
            continue
        tracked_sounds.add(sid)
        title = (s.get("title") if isinstance(s, dict) else None) or f"sound {sid}"
        try:
            data = get(f"/tiktok-sounds/{urllib.parse.quote(sid)}/stats/", mode="daily",
                       limit_by_latest_days=days, country_metrics="true")
            rows = _rows(data)
            total = num(((data.get("data") or {}).get("totals") or {}).get("tiktok_total_video_count"))
            creates = _series(rows, "tiktok-creates")
            c7,p7 = _weeks(creates)
            target = int(s.get("target") or 0) if isinstance(s, dict) else 0
            sounds.append([title, total, c7, _change(c7, p7),
                           f"{min(1, total / target):.0%} of {target:,}" if target > 0 and total is not None else "–",
                           rows[-1]["date"] if rows else ""])
            snap["series"][f"sound:{sid}"] = {"label": f"{title}: TikTok creates", "points": creates}
            for r in rows[-7:]:
                for c in r.get("countries") or []:
                    cc = c.get("country_code")
                    countries[cc] = countries.get(cc, 0) + (num(c.get("tiktok-creates")) or 0)
            a = spikes(creates, title=f"{title} is spiking on TikTok")
            if a:
                snap["alerts"].append(a)
        except Exception as e:  # noqa: BLE001
            snap["notes"].append(f"sound {title}: {e}")
    if sounds:
        sounds.sort(key=lambda r: -(r[2] or 0))
        snap["tables"]["sounds"] = {"label": "TikTok sounds (Chartex)", "columns":
                                    ["Sound", "Total videos", "Creates, last 7 days", "vs prior week", "Toward target", "As of"], "rows": sounds}
        if not _combined(snap,sounds,2,5,len(tracked_sounds),"sound_creates_7d",
                         "TikTok creates on tracked sounds, 7 days","Chartex sound stats"):
            countries.clear()
    if countries:
        top = sorted(countries.items(), key=lambda kv: -kv[1])[:15]
        snap["tables"]["sound_countries"] = {"label": "Where the sounds are being used (7 days)",
                                             "columns": ["Country", "TikTok creates"],
                                             "rows": [[k, int(v)] for k, v in top]}
    if not (aid or cfg.get("songs") or cfg.get("tiktok_sounds")):
        snap.update(ok=False, error="nothing to read: set spotify_artist_id, songs or tiktok_sounds")
    elif not (snap["kpis"] or snap["tables"]):
        snap.update(ok=False, error="every Chartex call failed; see notes")
    return snap
