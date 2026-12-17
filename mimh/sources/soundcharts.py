"""Soundcharts (soundcharts.com): followers per platform and Spotify monthly listeners, from one artist UUID.

Docs: https://developers.soundcharts.com  Base: https://customer.api.soundcharts.com
Auth: x-app-id and x-api-key headers, from SOUNDCHARTS_APP_ID and SOUNDCHARTS_API_KEY.

Two plots are read, each with startDate and endDate (YYYY-MM-DD) and at most 100 items:
  GET /api/v2/artist/{uuid}/audience/{platform}          items[].followerCount
  GET /api/v2/artist/{uuid}/streaming/spotify/listening  items[].value, monthly listeners over 28 days

Only those two fields are read. A missing follower count stays unknown. Likes or views never stand in for it.
Radio, playlists and charts depend on the Soundcharts plan and are not read here.

act.json:
  "soundcharts": {"artist_uuid": "11e81bcc-9c1c-ce38-b96b-a0369fe50396",
                  "platforms": ["spotify", "tiktok", "instagram", "youtube"], "days": 28}
Find the UUID with Soundcharts' "Get artist by platform ID" (the Spotify artist ID) or its name search.
"""
from __future__ import annotations

import os
import re
import urllib.parse
from datetime import date, timedelta

from .base import http_json, num, snapshot

BASE = "https://customer.api.soundcharts.com"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
CODE_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,30}")
PLATFORMS = ("spotify", "tiktok", "instagram", "youtube")
NAMES = {"tiktok": "TikTok", "youtube": "YouTube", "soundcloud": "SoundCloud", "twitter": "X"}
MAX_DAYS = 90   # a daily plot this long fits in one page of 100 items


def _name(code: str) -> str:
    return NAMES.get(code, code.title())


def _points(payload: dict, field: str) -> list:
    """One reading per day from a Soundcharts plot. The latest timestamp on a day wins."""
    items = [it for it in (payload or {}).get("items") or [] if isinstance(it, dict)]
    by_day = {}
    for it in sorted(items, key=lambda it: str(it.get("date") or "")):
        try:
            day = date.fromisoformat(str(it.get("date") or "")[:10]).isoformat()
        except ValueError:
            continue
        value = num(it.get(field))
        if value is not None and value >= 0:
            by_day[day] = value
    return [[d, v] for d, v in sorted(by_day.items())]


def _week_change(points: list) -> str:
    """Against the reading exactly seven days earlier. A gap leaves the change unknown."""
    if not points:
        return "–"
    day, now = points[-1]
    prior = dict((d, v) for d, v in points).get((date.fromisoformat(day) - timedelta(days=7)).isoformat())
    if prior is None:
        return "–"
    if not prior:
        return "new" if now else "0%"
    return f"{(now - prior) / prior:+.1%}"


def pull(act, cfg: dict, get=None, today: date | None = None) -> dict:
    snap = snapshot("soundcharts", "Soundcharts")
    uuid = str(cfg.get("artist_uuid") or "").strip()
    if not uuid:
        snap.update(ok=False, error="Set sources.soundcharts.artist_uuid in act.json")
        return snap
    if not UUID_RE.fullmatch(uuid):
        snap.update(ok=False, error="artist_uuid must be the artist's Soundcharts UUID")
        return snap
    wanted = cfg.get("platforms") or list(PLATFORMS)
    if not isinstance(wanted, list):
        raise ValueError("Soundcharts platforms must be a list of platform codes")
    platforms = []
    for p in wanted:
        code = str(p).strip().lower()
        if not CODE_RE.fullmatch(code):
            snap["notes"].append(f"Skipped platform code {str(p)[:30]!r}")
        elif code not in platforms:
            platforms.append(code)
    days = int(cfg.get("days", 28))
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"Soundcharts days must be between 1 and {MAX_DAYS}")
    if get is None:
        app_id, key = os.environ.get("SOUNDCHARTS_APP_ID"), os.environ.get("SOUNDCHARTS_API_KEY")
        if not (app_id and key):
            snap.update(ok=False, error="SOUNDCHARTS_APP_ID / SOUNDCHARTS_API_KEY not set")
            return snap
        hdr = {"x-app-id": app_id, "x-api-key": key, "Accept": "application/json"}
        get = lambda path, **q: http_json("GET", f"{BASE}{path}?{urllib.parse.urlencode(q)}", hdr)  # noqa: E731
    if today is None:
        from ..records import local_day
        today = local_day(act)
    span = {"startDate": (today - timedelta(days=days)).isoformat(), "endDate": today.isoformat(), "limit": 100}
    artist = f"/api/v2/artist/{urllib.parse.quote(uuid)}"
    rows = []

    def read(key, label, path, field, missing):
        try:
            pts = _points(get(path, **span), field)
        except Exception as e:  # noqa: BLE001  one failed call never sinks the snapshot
            snap["notes"].append(f"{label} not read: {e}"[:200])
            return
        if not pts:
            snap["notes"].append(missing)
            return
        snap["series"][key] = {"label": label, "points": pts}
        snap["kpis"][key] = {"label": f"{label} (Soundcharts)", "value": pts[-1][1], "as_of": pts[-1][0],
                             "note": "Soundcharts"}
        rows.append([label, pts[-1][1], _week_change(pts), pts[-1][0]])

    for code in platforms:
        read(f"audience_{code}", f"{_name(code)} followers",
             f"{artist}/audience/{urllib.parse.quote(code)}", "followerCount",
             f"No {_name(code)} follower counts in Soundcharts for these dates. It may not have the profile link.")
    read("spotify_listeners", "Spotify monthly listeners", f"{artist}/streaming/spotify/listening", "value",
         "No Spotify monthly listeners in Soundcharts for these dates.")
    if rows:
        snap["tables"]["audience"] = {"label": "Audience by platform (Soundcharts)",
                                      "columns": ["Platform", "Latest", "vs 7 days before", "As of"], "rows": rows}
    else:
        snap.update(ok=False, error="No Soundcharts audience was read. See notes.")
    return snap
