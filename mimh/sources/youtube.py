"""YouTube views per hour on the songs you're pushing.

Every pull reads each target video's public view count (YouTube Data API v3, videos.list,
statistics) and keeps the reading. Views per hour is the difference between this reading and
the last one at least 30 minutes older, divided by the hours between them, so run it hourly
(bin/hourly, cron or launchd) for a true per-hour number.

  green    at or over the team target (default 100 views an hour), a cue to investigate
  warming  at or over a quarter of the target
  quiet    under that

YouTube updates public counts in batches, so one reading can lag; the 24-hour average beside it
smooths that out. A key from YOUTUBE_API_KEY (Google Cloud, YouTube Data API v3 enabled).

act.json:  "youtube": {"videos": [{"title": "Night Swim (official video)", "id": "dQw4w9WgXcQ"}],
                       "green_per_hour": 100}
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.parse

from .base import http_json, snapshot

API = "https://www.googleapis.com/youtube/v3/videos"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
MIN_GAP_H = 0.5


def video_id(v: str) -> str | None:
    """An 11-character id, or one pulled out of a youtube.com / youtu.be link."""
    v = (v or "").strip()
    if ID_RE.match(v):
        return v
    parsed = urllib.parse.urlsplit(v if "://" in v else "https://" + v)
    host = parsed.hostname or ""
    parts = parsed.path.strip("/").split("/")
    vid = None
    if host in {"youtu.be", "www.youtu.be"}:
        vid = parts[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if parts[0] in {"embed", "live", "shorts"} and len(parts) == 2:
            vid = parts[1]
        elif parts[0] == "watch":
            vid = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
    return vid if vid and ID_RE.fullmatch(vid) else None


def _history_path(act):
    return act.home / "metrics" / "youtube_history.jsonl"


def _history(act) -> list[dict]:
    p = _history_path(act)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _rate(samples: list[dict], now_t: float, now_v: int, window_h: float | None) -> float | None:
    """Require a real comparison interval. A correction is not zero audience activity."""
    window = window_h or 1
    lo, hi = (window * .9, window * 1.1) if window_h else (MIN_GAP_H, 2)
    pool = [(s, (now_t - s["t"]) / 3600) for s in samples if lo <= (now_t - s["t"]) / 3600 <= hi]
    if not pool:
        return None
    base, hours = min(pool, key=lambda pair: abs(pair[1] - window))
    return (now_v - base["views"]) / hours if now_v >= base["views"] else None


def status_for(rate: float | None, green: float) -> str:
    if rate is None:
        return "measuring"
    return "green" if rate >= green else "warming" if rate >= green / 4 else "quiet"


def pull(act, cfg: dict, get=None, now: float | None = None) -> dict:
    snap = snapshot("youtube", "YouTube")
    now = time.time() if now is None else now
    snap["pulled_at"] = now
    videos = {}
    for entry in cfg.get("videos", []):
        if isinstance(entry, str):
            entry = {"id": entry}
        raw = str(entry.get("id") or entry.get("url") or "")
        vid = video_id(raw)
        if not vid:
            snap["notes"].append(f"not a YouTube video id or link: {entry.get('title') or raw}")
        elif vid not in videos:
            videos[vid] = str(entry.get("title") or vid)
    if not videos:
        snap.update(ok=False, error="no target videos: add sources.youtube.videos with ids or links")
        return snap
    if get is None:
        key = os.environ.get("YOUTUBE_API_KEY")
        if not key:
            snap.update(ok=False, error="YOUTUBE_API_KEY not set (YouTube Data API v3)")
            return snap
        get = lambda ids: http_json("GET", f"{API}?{urllib.parse.urlencode({'part': 'statistics', 'id': ','.join(ids), 'key': key})}", {})  # noqa: E731
    green = float(cfg.get("green_per_hour", 100))
    if not math.isfinite(green) or green <= 0:
        raise ValueError("green_per_hour must be positive and finite")
    ids, views = list(videos), {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i+50]
        try:
            res = get(batch)
            for item in res.get("items", []):
                count = str((item.get("statistics") or {}).get("viewCount", ""))
                if item.get("id") in batch and count.isascii() and count.isdigit():
                    views[item["id"]] = int(count)
        except Exception as err:
            # Request errors may contain the authenticated URL. Never persist it.
            snap["notes"].append(f"batch {1 + i // 50} unavailable ({type(err).__name__})")
    by_video = {}
    for h in _history(act):
        if h["id"] in videos and now - h["t"] <= 14 * 86400:
            by_video.setdefault(h["id"], {})[h["t"]] = h
    rows = []
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    for vid, title in videos.items():
        if vid not in views:
            snap["notes"].append(f"{title}: no public view count in response")
            continue
        value = views[vid]
        history = by_video.setdefault(vid, {})
        if history and now < max(history):
            snap["notes"].append(f"{title}: ignored out-of-order reading")
            continue
        mine = sorted((r for t, r in history.items() if t < now), key=lambda h: h["t"])
        r1 = _rate(mine, now, value, None)
        r24 = _rate(mine, now, value, 24)
        st = status_for(r1, green)
        if mine and value < mine[-1]["views"]:
            snap["notes"].append(f"{title}: public count was revised down. Measuring again.")
            st, r1 = "measuring", None
        flag = {"green": "● green", "warming": "◐ warming", "quiet": "○ quiet", "measuring": "… measuring"}[st]
        rows.append([title, value, round(r1, 2) if r1 is not None else None, flag,
                     round(r24, 2) if r24 is not None else None, stamp, vid])
        prev = history.get(now) or (mine[-1] if mine else {})
        # Short duplicate polls should not re-arm a green alert.
        last_status = prev.get("status") if mine and now - mine[-1]["t"] <= 7200 else None
        history[now] = {"t": now, "id": vid, "views": value,
                        "status": last_status if st == "measuring" and last_status else st}
        pts = [[time.strftime("%m-%d %H:%M", time.localtime(b["t"])),
                round((b["views"] - a["views"]) / ((b["t"] - a["t"]) / 3600), 2)]
               for a, b in zip(mine, mine[1:] + [history[now]])
               if MIN_GAP_H <= (b["t"] - a["t"]) / 3600 <= 2 and b["views"] >= a["views"]]
        if pts:
            snap["series"][f"yt:{vid}"] = {"label": f"{title}: YouTube views per hour", "points": pts[-72:]}
        if st == "green" and last_status != "green":
            snap["alerts"].append({"kind": "youtube_green", "target_id": vid, "as_of": stamp, "observed_at":now,
                                   "title": f"{title} is in the green on YouTube",
                                   "detail": f"{r1:,.1f} views per hour (target {green:g}). "
                                             "Check retention and traffic sources before scaling."})
    p = _history_path(act)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(h) + "\n" for records in by_video.values() for h in records.values()))
    tmp.replace(p)
    if rows:
        rows.sort(key=lambda r: (r[2] is None, -(r[2] or 0), r[0]))
        snap["tables"]["watch"] = {"label": f"YouTube views per hour (green at {green:g})", "columns":
                                   ["Song", "Views", "Views / hour", "Status", "24h avg / hour", "Read", "Video ID"],
                                   "rows": rows}
        best = rows[0]
        snap["kpis"]["yt_per_hour"] = {"label": f"YouTube views / hour, best: {best[0]}", "value": best[2],
                                       "as_of": stamp, "observed_at":now, "note": f"green at {green:g}"}
    else:
        snap.update(ok=False, error="no target video could be read. See notes.")
    return snap
