"""Build a fresh fictional roster with five day-to-day workflows.

    python3 examples/workflows.py --out build/workflows
    python3 examples/workflows.py --out build/practice --edit

Only use a new directory. The optional editor works with that copy.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.demo import TODAY, build_demo, entry, on  # noqa: E402
from mimh import desk, portal  # noqa: E402
from mimh.records import record  # noqa: E402


def build_workflows(target):
    base = Path(target).expanduser().absolute()
    if base.is_symlink() or base.exists():
        raise ValueError("Choose a new directory for the fictional roster")
    base.mkdir(parents=True, mode=0o700)
    with patch.dict(os.environ, {"MIMH_ACTS": str(base)}, clear=True):
        acts = build_demo(base)
        artist, creator, group = acts
        record(artist, [
            entry("commitment", "soundcheck", name="Confirm the Chicago soundcheck time",
                  owner=artist.decider, partner="Demo Venue", stage="waiting", date=on(-3), due=on(0),
                  availability="current", source="booking", thread="soundcheck-27"),
            entry("opportunity", "session", name="Indie radio session", channel="press", stage="qualified",
                  partner="Harbor Radio", owner=artist.decider, contact="studio@radio.example",
                  fit="An acoustic session matches the live chorus the band wants to feature.",
                  date=on(-1), due=on(1), deadline=on(4), availability="current"),
            entry("insight", "acoustic", name="Acoustic sessions", area="creative", stage="confirmed",
                  detail="The band prefers an intimate performance to a scripted interview.",
                  action="Ask about a live room before accepting a radio appearance.",
                  date=on(-5), due=on(14)),
            entry("experiment", "opening", name="Night Swim opening shot", owner=artist.decider,
                  hypothesis="Opening on the vocalist may produce more saves per view.",
                  metric="saves", minimum="500", stage="active", due=on(0)),
            entry("variant", "singer", name="Close-up", hook="Start on the vocalist", experiment="opening",
                  channel="Reels", stage="measured", start=on(-6), date=on(0), views="1200", saves="24"),
            entry("variant", "room", name="Wide shot", hook="Start on the room", experiment="opening",
                  channel="Reels", stage="measured", start=on(-6), date=on(0), views="3000", saves="30"),
            entry("bulletin", "cut", name="Pick the next opening shot", section="decision", due=on(2),
                  message="Would you like to try another close-up or a shot of the whole band?", expires=on(5)),
            entry("bulletin", "radio", name="Radio session", section="opportunity", expires=on(4),
                  message="A local station is considering an acoustic session. No booking yet."),
            entry("bulletin", "video", name="Video budget draft", message="Still under review."),
        ], by=artist.decider, today=TODAY)
        # Two already-reviewed, fictional items. The budget draft stays on the manager desk.
        record(artist, [
            {"kind": "bulletin", "id": key, "edit": True,
             "set": {"stage": "visible", "evidence": f"Fictional wording review {key}"}}
            for key in ("cut", "radio")
        ], by=artist.decider, today=TODAY)
        record(creator, [
            entry("commitment", "edits", name="Check revision terms", owner=creator.decider, partner="Field Post",
                  deal="stride", stage="replied", date=on(0), due=on(2), availability="current"),
        ], by=creator.decider, today=TODAY)
        record(group, [
            entry("opportunity", "matinee", name="Sunday support slot", partner="Glass Hall",
                  owner=group.decider, channel="live", stage="lead", date=on(-1), due=on(2),
                  disputed="yes", notes="The promoter and venue list different opening acts."),
        ], by=group.decider, today=TODAY)
        portal.write(artist)
        desk.write(acts, base / "roster.html", demo=True)
    return acts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for the fictional roster")
    parser.add_argument("--edit", action="store_true", help="open this copy in the optional offline editor")
    args = parser.parse_args()
    try:
        acts = build_workflows(args.out)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    roster = acts[0].root.parent / "roster.html"
    print(roster)
    print(acts[0].root / "portal.html")
    if args.edit:
        return desk.edit(acts, roster, by="Demo manager", demo=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
