"""The weekly artist check-in, as a text you would actually send.

Not a report email. The harness reads the act's real numbers and asks the decider four
multiple-choice questions: what to celebrate, what to ask, the tone, and a personal touch.
The decider picks letters (and can add a line of their own); the harness writes a short text
in their voice. It is saved as a draft for a person to send; nothing here sends anything.

  mimh -a <act> checkin                      the questions, built from this week's data
  mimh -a <act> checkin --pick b,a,c,d       the text, from those picks
  mimh -a <act> checkin --pick b,a,c,d --add "proud of you for Tuesday"
"""
from __future__ import annotations

import time

from .sources import STALE_DAYS, age_days, current_alert, load, merch_by_city
from .records import local_day

LETTERS = "abcd"


def _fmt(v) -> str:
    if isinstance(v, (int, float)):
        return f"{v:,.0f}" if abs(v) >= 100 else f"{v:g}"
    return str(v)


def wins(act) -> list[str]:
    """Plain-language wins from the snapshots, best first. Every one is a number someone can check."""
    snaps = {k: s for k, s in load(act.home).items()
             if s.get("ok") and 0 <= age_days(s) <= (2 / 24 if k == "youtube" else STALE_DAYS)}
    out = []
    today,stamp = local_day(act),time.time()
    for s in snaps.values():
        for a in s.get("alerts", []):
            if not current_alert(a,today,stamp):
                if a.get("as_of"):
                    label=a["title"].replace(" is spiking"," spiked").replace(" is being Shazamed"," was Shazamed")
                    out.append(f"the {a['as_of']} report showed {label}")
                continue
            if a["kind"] == "sound_spike":
                out.append(f"{a['title']} ({a['detail'].split(' vs')[0]})")
            elif a["kind"] == "youtube_green":
                out.append(f"{a['title']} ({a['detail'].split(' (')[0]})")
            else:
                out.append(f"{a['title']} ({a['as_of']})")
    def fresh(name):
        return {k:v for k,v in snaps.get(name,{}).get("kpis",{}).items() if current_alert(v,today,stamp)}
    cx = fresh("chartex")
    if "spotify-monthly-listeners" in cx:
        out.append(f"{_fmt(cx['spotify-monthly-listeners']['value'])} monthly listeners on Spotify")
    if "sound_creates_7d" in cx:
        out.append(f"{_fmt(cx['sound_creates_7d']['value'])} TikTok videos made with your sounds this week")
    for src, label in (("spotify_for_artists", "Spotify"), ("apple_music_for_artists", "Apple Music")):
        k = fresh(src)
        streams = next((v for key, v in k.items() if key.endswith("_28d")), None)
        if streams:
            out.append(f"{_fmt(streams['value'])} {label} streams in the last four weeks")
    sh = fresh("shopify")
    if sh.get("orders", {}).get("value"):
        out.append(f"{_fmt(sh['orders']['value'])} merch orders this month")
    mbc = merch_by_city(snaps)
    if sh and mbc and mbc["rows"] and mbc["rows"][0][1]:
        out.append(f"{mbc['rows'][0][0]} is buying the most merch")
    return out


def questions(act) -> list[dict]:
    from .desks import release_board
    w = wins(act)[:3] or ["the work you put in this week"]
    w += ["just checking in, no numbers"]
    asks = []
    for rel in release_board(act):
        if rel.get("days_to_go") is not None and 0 <= rel["days_to_go"] <= 45:
            asks.append(f"how you're feeling about {rel['title']} ({rel['days_to_go']} days out)")
            nxt = next((s for s in rel["steps"] if s["status"] in ("overdue", "due soon")), None)
            if nxt:
                asks.append(f"what you need from me for: {nxt['label'].split(' (')[0].lower()}")
    asks += ["one thing you want more of from me", "nothing: this one's just a high five"]
    personal = (act.rules or {}).get("personal_notes", []) or []
    touch = [*personal[:2], "ask how they're doing outside music", "no extra touch"]
    return [
        {"key": "win", "q": f"What should this text celebrate for {act.act}?", "options": w[:4]},
        {"key": "ask", "q": "What do you want to ask?", "options": asks[:4]},
        {"key": "tone", "q": "Tone?", "options": ["hype", "warm and proud", "calm and steady", "short and dry"]},
        {"key": "touch", "q": "Personal touch?", "options": touch[:4]},
    ]


def ask_text(act) -> str:
    lines = [f"Check-in text for {act.act}: pick one letter per question, like `--pick b,a,c,d`.", ""]
    for i, q in enumerate(questions(act), 1):
        lines.append(f"{i}. {q['q']}")
        lines += [f"   {LETTERS[j]}) {o}" for j, o in enumerate(q["options"])]
        lines.append("")
    return "\n".join(lines)


OPEN = {"hype": "{first}!! ", "warm and proud": "Hey {first}, ", "calm and steady": "Hey {first}. ",
        "short and dry": "{first}: "}
BRIDGE = {"hype": "Had to tell you: {win}. That's you. 🔥", "warm and proud": "Wanted you to know: {win}. Proud of you.",
          "calm and steady": "Quick note: {win}. Good steady week.", "short and dry": "{win}. Nice."}
ASKLINE = {"hype": "Real quick, {ask}?", "warm and proud": "When you get a sec, {ask}?",
           "calm and steady": "No rush, but {ask}?", "short and dry": "Also: {ask}?"}


def compose(act, picks: str, add: str = "", sign: str = "") -> dict:
    qs = questions(act)
    letters = [p.strip().lower() for p in picks.replace(" ", ",").split(",") if p.strip()]
    if len(letters) != len(qs) or any(l not in LETTERS[:len(q["options"])] for l, q in zip(letters, qs)):
        raise ValueError(f"pick one letter for each of the {len(qs)} questions, like b,a,c,d")
    ch = {q["key"]: q["options"][LETTERS.index(l)] for l, q in zip(letters, qs)}
    tone = ch["tone"]
    first = act.act.split()[0] if not (act.rules or {}).get("artist_first_name") else act.rules["artist_first_name"]
    parts = [OPEN[tone].format(first=first)]
    if ch["win"] == "just checking in, no numbers":
        parts.append({"hype": "Thinking about you, big week energy.", "short and dry": "Checking in."}.get(
            tone, "Just checking in on you."))
    else:
        win = ch["win"][0].lower() + ch["win"][1:] if not ch["win"][:2].isupper() else ch["win"]
        parts.append(BRIDGE[tone].format(win=win))
    if not ch["ask"].startswith("nothing"):
        parts.append(" " + ASKLINE[tone].format(ask=ch["ask"]))
    if ch["touch"] == "ask how they're doing outside music":
        parts.append(" And how are you doing, really?")
    elif ch["touch"] != "no extra touch":
        parts.append(f" {ch['touch'].rstrip('.')}.")
    if add.strip():
        parts.append(" " + add.strip().rstrip(".") + ".")
    if sign:
        parts.append(f" {sign}")
    text = "".join(parts).replace("  ", " ").strip()
    problems = act.lint(text, kind="post")
    blocked = [p for p in problems if p.startswith("BLOCK")]
    if blocked:
        raise ValueError("the text breaks a house rule: " + "; ".join(blocked))
    from .store import LocalStore
    name = LocalStore(act.home,act).outbox("text_draft",run_id="checkin",persona=None,to=act.act,
        text=text,picks=ch,note="A person sends this from their own phone. The agents never send.")
    path = act.home / "outbox" / name
    return {"text": text, "chars": len(text), "file": str(path), "picks": ch}
