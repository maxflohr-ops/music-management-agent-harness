"""Spotify for Artists and Apple Music for Artists: neither offers an analytics API, so we import
the CSV files they let you download.

  Spotify for Artists: Music > Songs (or Audience timeline, or a song's stats) > Download (.csv)
  Apple Music for Artists: Music > See All > set the date range > Download CSV

Drop the files in the act's work/imports/spotify/ and work/imports/apple/ folders and run
`mimh -a <act> pull`. Column names change from time to time, so nothing here depends on
an exact header: a file with a date column becomes timelines, a file with a name column
becomes a table, and a city column becomes the "where they listen" table.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date
from pathlib import Path

from .base import num, snapshot

DATE_COL = re.compile(r"^(date|day|week|month|period)\b|\bdate$", re.I)
NAME_COL = re.compile(r"^(song|track|title|name|release|playlist|album)\b", re.I)
CITY_COL = re.compile(r"^(city|town|metro)\b", re.I)
COUNTRY_COL = re.compile(r"^(country|territory|market)\b", re.I)
LISTEN_COL = re.compile(r"stream|listener|play|spin", re.I)


def _read(path: Path) -> tuple[list[str], list[dict]]:
    raw = path.read_bytes().decode("utf-8-sig", errors="replace")
    sample = raw[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rd = csv.DictReader(io.StringIO(raw), dialect=dialect)
    rows = []
    for row in rd:
        if None in row:
            raise ValueError("more cells than header columns")
        if any((v or "").strip() for v in row.values()):
            rows.append({k.strip():v for k,v in row.items()})
    return [h.strip() for h in (rd.fieldnames or [])], rows


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _scoped_rows(act, cols, rows):
    """Match explicit artist columns before computing totals, inferring types or ranking."""
    scope = [c for c in cols if _slug(c) in ("artist-slug", "artist", "artist-name")]
    if not scope:
        return rows, False  # Ordinary exports are already per artist.
    if act is None or len(set(map(_slug, cols))) != len(cols):
        raise ValueError("ambiguous artist scope")
    def matches(row):
        for c in scope:
            value = (row.get(c) or "").strip()
            if _slug(c) == "artist-slug":
                if value != act.slug:
                    return False
            elif value.casefold() != act.act.strip().casefold():
                return False
        return True
    return [r for r in rows if matches(r)], True


def import_dir(source: str, label: str, folder: Path, *, act=None) -> dict:
    snap = snapshot(source, label)
    files = sorted(p for p in Path(folder).glob("*.csv") if p.is_file() and not p.is_symlink()) if Path(folder).exists() else []
    if not files:
        snap.update(ok=False, error=f"no CSV files in the configured folder for {label}")
        return snap
    for f in files:
        try:
            cols, rows = _read(f)
            rows, scoped = _scoped_rows(act, cols, rows)
        except Exception as e:  # noqa: BLE001
            snap["notes"].append(f"{f.name}: could not read ({e})")
            continue
        if not rows:
            snap["notes"].append(f"{f.name}: " + ("no rows for this profile" if scoped else "empty"))
            continue
        # Keep an empty comparison as null. Never turn a numeric release ID into a float.
        numeric = [c for c in cols if _slug(c) not in {"artist", "artist-slug", "artist-name", "release-id"}
                   and ((scoped and _slug(c) == "previous-streams")
                        or sum(num(r.get(c)) is not None for r in rows) >= max(1, len(rows) // 2))]
        date_c = next((c for c in cols if DATE_COL.search(c)), None)
        city_c = next((c for c in cols if CITY_COL.search(c)), None)
        country_c = next((c for c in cols if COUNTRY_COL.search(c)), None)
        name_c = next((c for c in cols if NAME_COL.search(c)), None)
        stem = _slug(f.stem)
        if date_c:
            rows = sorted(rows, key=lambda r: r.get(date_c) or "")
            for c in numeric:
                if c == date_c:
                    continue
                pts = [[r.get(date_c), num(r.get(c))] for r in rows]
                key = f"{stem}:{_slug(c)}"
                snap["series"][key] = {"label": f"{c} ({f.name})", "points": pts}
                last = next(((d, v) for d, v in reversed(pts) if v is not None), None)
                if last:
                    k = _slug(c)
                    if LISTEN_COL.search(c) and "stream" in c.lower() and len(pts) >= 28:
                        window = pts[-28:]
                        try:
                            dates = [date.fromisoformat(d) for d, v in window if v is not None]
                        except (ValueError, TypeError):
                            dates = []
                        if len(dates) == 28 and all((b-a).days == 1 for a,b in zip(dates, dates[1:])):
                            tot = sum(v for _,v in window)
                            snap["kpis"][f"{k}_28d"] = {"label": f"{c}, last 28 days", "value": tot, "as_of": last[0],
                                                        "note": f"28 consecutive days in {f.name}"}
                        else:
                            snap["notes"].append(f"{f.name}: no complete 28-day window for {c}")
                    snap["kpis"].setdefault(k, {"label": c, "value": last[1], "as_of": last[0],
                                                "note": f"latest row in {f.name}"})
        elif city_c or country_c or name_c:
            key_c = city_c or name_c or country_c
            show = [c for c in ([key_c] + ([country_c] if country_c and country_c != key_c else []) +
                                [c for c in numeric if c not in (key_c, country_c)])][:6]
            sort_c = next((c for c in show if LISTEN_COL.search(c) and c in numeric),
                          next((c for c in show if c in numeric), None))
            if sort_c:
                rows = sorted(rows, key=lambda r: -(num(r.get(sort_c)) or 0))
            table = {"label": f"{label}: {f.stem}", "columns": show,
                     "rows": [[num(r.get(c)) if c in numeric else (r.get(c) or "") for c in show] for r in rows[:50]],
                     "file": f.name}
            if scoped:
                table["artist_slug"] = act.slug
            snap["tables"]["cities" if city_c and "cities" not in snap["tables"] else stem] = table
        else:
            snap["notes"].append(f"{f.name}: no date, name or city column, skipped")
    snap["files"] = [f.name for f in files]
    if not (snap["kpis"] or snap["tables"]):
        snap.update(ok=False, error="CSV files found but none could be used; see notes")
    return snap


def pull_spotify(act, cfg: dict, **_) -> dict:
    return import_dir("spotify_for_artists", "Spotify for Artists", act.work / cfg.get("csv_dir", "imports/spotify"), act=act)


def pull_apple(act, cfg: dict, **_) -> dict:
    return import_dir("apple_music_for_artists", "Apple Music for Artists",
                      act.work / cfg.get("csv_dir", "imports/apple"), act=act)
