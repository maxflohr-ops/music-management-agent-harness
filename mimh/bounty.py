"""Bounty Sounds: a clipping bounty for an act's sound, listed only after the manager's yes.

  draft   `mimh -a <act> bounty draft "<song>" --per-1k 1 --purse 500 --sound <TikTok sound link>`
          The manager sets the rate per 1K verified views and the purse. The listing, exactly as it would be
          sent, waits in the approvals queue with a code. Agents can't draft one: they can only ask the manager.
  yes     `mimh -a <act> answer CODE yes`, after reading the whole listing.
  list    `mimh -a <act> send CODE`. With listing on (sources.bounty_sounds.send) and a token, the approved
          listing goes to Bounty Sounds' public listings API, POST {url}/api/public/occ/listings, and nothing
          else. Otherwise it's written out as a handoff for a person to list at bountysounds.com/list-sound.

Bounty Sounds answers with a Stripe checkout link for the listing fee. The harness records it for a person and
never opens it. The purse is posted on the site by a person too. Money never moves here, and the listing never
asks for featured placement. The site is now called Bounty Clipping; its address is unchanged.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date
from urllib.parse import urlsplit

DEFAULT_URL = "https://bountysounds.com"
LISTINGS = "/api/public/occ/listings"
RULES = "Official sound only. #ad on every clip. Real, verified views only. No view farms or paid traffic."
FIELDS = {"listing_type", "artist_name", "song_title", "tiktok_sound_url", "spotify_url", "contact_email", "notes",
          "hashtags", "rules", "featured_tier", "campaign_access"}
LIMITS = {"artist_name": 120, "song_title": 200, "notes": 2000, "hashtags": 400, "rules": 2000}
EMAIL_RE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}", re.I)


def _https(url: str, host_end: str = "") -> bool:
    try:
        p = urlsplit(url)
    except ValueError:
        return False
    host = (p.hostname or "").lower()
    return (p.scheme == "https" and bool(host) and not p.username and not p.password
            and (not host_end or host == host_end or host.endswith("." + host_end)))


def contact_for(act, contact: str = "") -> str:
    cfg = (act.sources or {}).get("bounty_sounds") or {}
    return (contact or (cfg.get("contact_email") if isinstance(cfg, dict) else "") or act.decider_email or "").strip()


def listing_for(act, song: str, *, per_1k: float, purse: float, sound_url: str, spotify_url: str = "",
                platforms=("TikTok", "Reels"), deadline: str = "", contact: str = "") -> dict:
    """The listing as Bounty Sounds' API takes it. Featured placement is always none."""
    plats = " + ".join(platforms)
    notes = (f"{act.act}, \"{song}\". Planned rate ${per_1k:g} per 1K verified views, ${purse:,.0f} purse, "
             f"posted on Bounty Sounds once the listing is live. {plats}."
             + (f" Closes {deadline}." if deadline else "") + f" Listed by {act.decider}'s team.")
    body = {"listing_type": "sound", "artist_name": act.act, "song_title": song, "tiktok_sound_url": sound_url,
            "contact_email": contact_for(act, contact), "notes": notes, "hashtags": "#ad", "rules": RULES,
            "featured_tier": "none", "campaign_access": "public"}
    if spotify_url:
        body["spotify_url"] = spotify_url
    return body


def check_listing(act, row) -> list:
    """Every rule the listing must pass, at draft, at the yes and again right before it is sent."""
    listing = row.get("listing")
    if not isinstance(listing, dict) or set(listing) - FIELDS:
        raise ValueError("The listing has fields Bounty Sounds' API doesn't take")
    for k, v in listing.items():
        if not isinstance(v, str):
            raise ValueError(f"The listing's {k} must be text")
    if listing.get("listing_type") != "sound":
        raise ValueError("Only sound listings are drafted here")
    if listing.get("featured_tier") != "none":
        raise ValueError("The harness never buys featured placement")
    if listing.get("campaign_access") != "public":
        raise ValueError("Listings drafted here are public")
    for k in ("artist_name", "song_title", "contact_email"):
        if not listing.get(k, "").strip():
            raise ValueError(f"The listing needs {k.replace('_', ' ')}")
    for k, n in LIMITS.items():
        if len(listing.get(k, "")) > n:
            raise ValueError(f"The listing's {k} is longer than Bounty Sounds takes ({n})")
    if not _https(listing.get("tiktok_sound_url", ""), "tiktok.com"):
        raise ValueError("Bounty Sounds lists a sound by its TikTok sound link (https://www.tiktok.com/music/...)")
    if listing.get("spotify_url") and not _https(listing["spotify_url"]):
        raise ValueError("The Spotify link must be an https:// link")
    if not EMAIL_RE.fullmatch(listing["contact_email"]):
        raise ValueError("The contact email isn't one email address: set decider_email or "
                         "sources.bounty_sounds.contact_email in act.json")
    text = "\n".join([row.get("title", ""), row.get("body", ""), listing.get("notes", ""), listing.get("rules", "")])
    if re.search(r"[\r\n\x00]", row.get("title", "")):
        raise ValueError("Use a one-line title")
    problems = act.lint(text, kind="post")
    blocks = [p for p in problems if p.startswith("BLOCK")]
    if blocks:
        raise ValueError("Blocked by the house rules: " + "; ".join(blocks))
    return problems


def draft_bounty(act, song: str, *, per_1k: float, purse: float, sound_url: str, spotify_url: str = "",
                 platforms=("TikTok", "Reels"), deadline: str = "", contact: str = "", run_id: str = "bounty") -> tuple:
    """Queue one listing for the manager's yes. Returns (code, added)."""
    from .store import LocalStore
    song = " ".join(str(song or "").split())
    if not song:
        raise ValueError("Name the song")
    for name, v in (("rate per 1K views", per_1k), ("purse", purse)):
        if not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise ValueError(f"The {name} must be a number above 0")
    if deadline:
        try:
            date.fromisoformat(deadline)
        except ValueError:
            raise ValueError("Give the deadline as YYYY-MM-DD") from None
    plats = [p.strip() for p in platforms if p and p.strip()] or ["TikTok"]
    listing = listing_for(act, song, per_1k=per_1k, purse=purse, sound_url=sound_url.strip(),
                          spotify_url=spotify_url.strip(), platforms=plats, deadline=deadline, contact=contact)
    terms = (f"{song} · ${per_1k:g} per 1K verified views · ${purse:,.0f} purse · official sound only · "
             f"{' + '.join(plats)} · #ad on every clip" + (f" · closes {deadline}" if deadline else ""))
    body = "\n".join([terms, f"Sound: {listing['tiktok_sound_url']}",
                      *([f"Spotify: {listing['spotify_url']}"] if listing.get("spotify_url") else []),
                      f"Contact: {listing['contact_email']} · featured placement: none · public",
                      f"Notes for clippers: {listing['notes']}", f"Rules: {listing['rules']}"])
    row, added = LocalStore(act.home, act).queue_bounty(run_id=run_id, song=song, title=f"Bounty Sounds listing: {song}",
                                                         body=body, listing=listing, terms=terms)
    return row["id"], added


def board(act) -> list:
    from .send import state
    from .store import LocalStore
    sent = state(act)
    rows = []
    for r in LocalStore(act.home, act).approvals(None):
        if r["kind"] != "bounty":
            continue
        out = sent.get(r["id"]) or {}
        where = {"sent": "listed, to pay", "handoff": "handoff, to list", "sending": "unclear, check the site",
                 "send_failed": "list failed, safe to retry"}.get(out.get("status"), "")
        rows.append({"id": r["id"], "song": r.get("song", ""), "terms": r.get("terms", ""),
                     "state": where or ("approved, to list" if r["status"] == "approved" else r["status"]),
                     "checkout_url": out.get("checkout_url", "")})
    return rows


# ---------------- the API call ----------------

def post_listing(base: str, token: str, listing: dict, timeout: int = 30) -> dict:
    """One POST of the approved listing. Returns {"listing_id", "checkout_url"}.

    Raises send.SendFailed when Bounty Sounds turned it down or it never left (safe to try again), and
    imessage.OutcomeUnknown when it may have been created (never retried without a check)."""
    from urllib import error as urlerror
    from urllib import request as urlrequest
    from .imessage import OutcomeUnknown
    from .net import redirected, urlopen
    from .send import SendFailed
    from .sendblue import _never_left
    req = urlrequest.Request(base.rstrip("/") + LISTINGS, data=json.dumps(listing).encode(), method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", "mimh-bounty/1")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urlerror.HTTPError as exc:
        try:
            detail = json.loads(exc.read() or b"{}")
        except ValueError:
            detail = {}
        msg = str((detail or {}).get("error") or "")[:160] if isinstance(detail, dict) else ""
        if exc.code >= 500 or redirected(exc):   # a redirect is never followed with the token
            raise OutcomeUnknown(f"Bounty Sounds answered {exc.code}. A listing may have been started") from exc
        if exc.code == 401:
            raise SendFailed("Bounty Sounds turned the token down. It's a sign-in token and it expires: "
                             "sign in again and set a fresh BOUNTY_SOUNDS_TOKEN") from exc
        raise SendFailed(f"Bounty Sounds refused the listing ({exc.code}{': ' + msg if msg else ''})") from exc
    except (urlerror.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if _never_left(exc):
            raise SendFailed(f"Can't reach Bounty Sounds ({reason})") from exc
        raise OutcomeUnknown(f"no answer from Bounty Sounds ({reason})") from exc
    try:
        res = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        res = {}
    lid, url = str((res or {}).get("listing_id") or ""), str((res or {}).get("checkout_url") or "")
    if not (lid and _https(url)):
        raise OutcomeUnknown("Bounty Sounds accepted it without a listing and checkout link")
    return {"listing_id": lid, "checkout_url": url}


# ---------------- the command line ----------------

def register(sub):
    b = sub.add_parser("bounty", help="Bounty Sounds clipping bounties: draft <song> --per-1k --purse --sound, list")
    b.add_argument("action", choices=["draft", "list"])
    b.add_argument("song", nargs="?", default="")
    b.add_argument("--per-1k", type=float, help="your rate per 1K verified views, in USD")
    b.add_argument("--purse", type=float, help="the purse you'll post on the site, in USD")
    b.add_argument("--sound", default="", help="the TikTok sound link")
    b.add_argument("--spotify", default="")
    b.add_argument("--platforms", nargs="+", default=["TikTok", "Reels"])
    b.add_argument("--deadline", default="", help="YYYY-MM-DD")
    b.add_argument("--contact", default="", help="contact email for Bounty Sounds (default: decider_email)")


def run(act, a) -> int:
    if a.action == "draft":
        if a.per_1k is None or a.purse is None:
            raise ValueError("Set your rate and purse: --per-1k 1 --purse 500")
        sound = a.sound
        if not sound:
            from .outreach import campaigns
            sound = (campaigns(act).get(a.song) or {}).get("sound_url", "")
        spotify = a.spotify
        if not spotify:
            from .outreach import campaigns
            spotify = (campaigns(act).get(a.song) or {}).get("spotify_url", "")
        code, added = draft_bounty(act, a.song, per_1k=a.per_1k, purse=a.purse, sound_url=sound, spotify_url=spotify,
                                   platforms=a.platforms, deadline=a.deadline, contact=a.contact)
        print(f"{code}  bounty for {a.song}, " + ("waiting on " + act.decider if added else "already recorded")
              + f". Nothing listed or paid. Read it with `mimh -a {act.slug} batch`, then answer {code}.")
        return 0
    rows = board(act)
    for r in rows:
        print(f"{r['id']}  {r['state']:<26} {r['terms']}" + (f"\n          pay at: {r['checkout_url']}"
                                                              if r["checkout_url"] else ""))
    if not rows:
        print("No bounties yet.")
    return 0
