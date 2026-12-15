"""What every data source returns: one snapshot, written to <act>/work/.mimh/metrics/<source>.json.

A snapshot is plain JSON the dashboard and the agents both read:

  {"source": "chartex", "label": "Chartex", "pulled_at": 1797000000.0, "ok": true, "error": null,
   "kpis":   {"key": {"label": "...", "value": 123, "unit": "", "as_of": "2026-12-13", "note": "..."}},
   "series": {"key": {"label": "...", "points": [["2026-12-01", 10], ...]}},
   "tables": {"key": {"label": "...", "columns": ["..."], "rows": [[...], ...]}},
   "alerts": [{"kind": "sound_spike", "title": "...", "detail": "...", "as_of": "..."}],
   "notes":  ["what could not be read, and why"]}

Sources read; they never write back. Keys live in environment variables, never in
act.json, and never reach the agents' tools.
"""
from __future__ import annotations

import json
import math
from datetime import date
import time
import urllib.error
import urllib.request
from pathlib import Path


def snapshot(source: str, label: str) -> dict:
    return {"source": source, "label": label, "pulled_at": time.time(), "ok": True, "error": None,
            "kpis": {}, "series": {}, "tables": {}, "alerts": [], "notes": []}


def num(v) -> float | None:
    """'1,234' / '12.5%' / '$3.40' / 12 -> a number, or None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    s = str(v).strip().replace(",", "").replace("$", "").replace("%", "")
    if not s or s in ("-", "—", "n/a", "N/A"):
        return None
    try:
        val = float(s)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


class _FixedOrigin(urllib.request.HTTPRedirectHandler):
    """Provider requests never follow redirects carrying private headers or query keys."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(method: str, url: str, headers: dict, body: dict | None = None, timeout: int = 30) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={**headers, **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.build_opener(_FixedOrigin()).open(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        e.close()
        raise RuntimeError(f"Provider request returned HTTP {e.code}. Check credentials and permissions.") from None
    except (OSError,ValueError) as exc:
        raise RuntimeError(f"Provider response unavailable ({type(exc).__name__})") from None


def spikes(points: list, *, title: str, ratio: float = 2.0, floor: float = 50, window: int = 7,
           kind: str = "sound_spike") -> dict | None:
    """The latest day against the mean of the `window` days before it. None unless it really jumped."""
    vals = points[-window - 1:]
    if any(v is None or v < 0 or not math.isfinite(v) for _, v in vals):
        return None
    if vals and len(str(vals[-1][0])) == 10:
        try:
            days = [date.fromisoformat(d) for d, _ in vals]
        except (ValueError, TypeError):
            return None
        if any((b - a).days != 1 for a, b in zip(days, days[1:])):
            return None
    if len(vals) < window + 1:
        return None
    day, last = vals[-1]
    base = [v for _, v in vals[-window - 1:-1]]
    mean = sum(base) / len(base)
    if last >= floor and last >= ratio * max(mean, 1):
        return {"kind": kind, "title": title, "as_of": day,
                "detail": f"{int(last):,} on {day} vs a {window}-day average of {mean:,.0f} ({last / max(mean, 1):.1f}x)"}
    return None


def save(home: Path, snap: dict) -> Path:
    d = Path(home) / "metrics"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{snap['source']}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(snap, ensure_ascii=False, indent=1, default=str))
    tmp.replace(p)
    return p
