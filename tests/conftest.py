import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from mimh.act import Act, new_act  # noqa: E402


@pytest.fixture
def acts(tmp_path, monkeypatch):
    """A demo act with house rules, two releases and every source configured. All names are fictional."""
    base = tmp_path / "acts"
    monkeypatch.setenv("MIMH_ACTS", str(base))
    a = new_act("harbor-lights", "Harbor Lights", "Dana Reyes", "dana@harbormgmt.example")
    d = json.loads((a.root / "act.json").read_text())
    d.update(genre="indie pop", audience="18-30, coastal cities", channels=["TikTok", "Instagram", "Email list"],
             offers=["Tour tee", "Vinyl"], focus=["Night Swim single", "Grow the email list"], team="Harbor Management",
             releases=[{"title": "Night Swim", "date": "2027-01-23", "type": "single"}],
             rules={"banned_phrases": ["industry plant"], "never_claim": ["platinum"], "avoid_words": ["vibes"],
                    "hashtags": [3, 5], "no_contact": ["oldlabel.example"], "no_tour_copy": "", "notes": [],
                    "personal_notes": ["congrats on the new apartment"]},
             agents={"marketing": "Juno", "chief": "Reid", "royalty": "Penny", "approvals": "Ava"},
             sources={"chartex": {"spotify_artist_id": "ART1", "songs": [{"title": "Night Swim", "spotify_track_id": "TRK1"}],
                                  "tiktok_sounds": [{"title": "Night Swim (sped up)", "id": "777"}]},
                      "spotify_for_artists": {"csv_dir": "imports/spotify"},
                      "apple_music_for_artists": {"csv_dir": "imports/apple"},
                      "shopify": {"shop": "harbor-lights-merch.myshopify.com", "days": 30}},
             budget={"per_run": 1.0, "per_month": 20.0})
    (a.root / "act.json").write_text(json.dumps(d))
    return base


@pytest.fixture
def act(acts):
    return Act.load("harbor-lights", acts)
