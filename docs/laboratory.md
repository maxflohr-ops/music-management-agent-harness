# Compare creative cuts

The campaign lab asks which opening hook deserves another test. It keeps a private experiment, one row per cut and the history of each correction. Import a local Phone Lab review queue or enter the cuts yourself. The lab leaves the files and devices untouched. It cannot post, schedule, approve a draft or mark a campaign goal as achieved.

## Start with a question

In the local editor, add an **Experiment** with an owner, a review date, a hypothesis, a minimum view count and a primary outcome. You can link an existing campaign. Add **Variant** records for its cuts. Set the experiment to **Active** when its measurement plan is ready.

The commands below use a fictional Harbor Lights profile in a practice roster. Pick an unused experiment ID. Use `python3 -m mimh -a harbor-lights lab` to see the IDs in the selected profile.

```sh
python3 -m mimh -a harbor-lights record experiment --id opening \
  --name "Opening test" --owner Lee --due 2026-12-15 \
  --hypothesis "An immediate close-up may attract more listeners than a wide shot." \
  --minimum 100 --metric streams --evidence "Creative meeting 11"
```

## Bring in a review queue

Preview the queue first. Check the displayed cuts against the original queue and the intended artist. Repeat with `--commit` when the preview matches.

```sh
python3 -m mimh -a harbor-lights lab --experiment opening --queue queue.json
python3 -m mimh -a harbor-lights lab --experiment opening --queue queue.json --commit
python3 -m mimh -a harbor-lights record experiment --update opening --stage active --evidence "Test plan 12"
```

A minimal fictional `queue.json` for this exercise looks like this.

```json
{
  "artist": "Harbor Lights",
  "entries": [
    {"variant": "Blue", "hook": "Close-up", "exportSha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    {"variant": "Gold", "hook": "Wide shot", "exportSha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
  ]
}
```

Each entry needs a unique variant name and a 64-character media fingerprint in `exportSha256` or `sha256`. The lab records that fingerprint as supplied. It never opens a media path to verify the file. The optional hook stays private. Captions, accounts, file paths and schedule settings stay in the source. All imported cuts start in **Review**.

The queue artist must match the selected profile by name or slug. For a queue with no artist label, first verify ownership separately, then add `--confirm-artist harbor-lights` to both commands. A conflicting label blocks the whole import. Identical repeats preserve any measurements already logged. A changed hook or file under the same label needs human review.

## Measure outcomes

Use the editor or a local CSV containing one row per cut. Use the exact artist slug, experiment ID and cut name. Supply the inclusive dates, channel, positive views, primary outcome and a short source reference. Include any additional measured `streams`, `saves` or `follows` columns. Zero is an observation. Leave unknown optional counts blank.

```csv
artist,experiment,variant,channel,start,date,views,streams,saves,evidence
harbor-lights,opening,Blue,Reels,2026-12-08,2026-12-14,200,4,,Link report 04
harbor-lights,opening,Gold,Reels,2026-12-08,2026-12-14,1000,5,0,Link report 05
```

Use only counts that can be linked to the specific cut. Keep total track streams, playlist spikes and artist-wide metrics separate. If only the total is available, leave the cut in review until you have evidence.

```sh
python3 -m mimh -a harbor-lights lab --experiment opening --results results.csv
python3 -m mimh -a harbor-lights lab --experiment opening --results results.csv --commit
python3 -m mimh -a harbor-lights lab --experiment opening
```

An import is an atomic batch with a 5 MB and 2,000-row limit. A later report replaces the displayed counts for the entire window, starting on the same day and channel. Supply all known metrics each time. Journal history preserves earlier values. Use the editor for corrections to a past report. Exclude unused cuts with an evidence reference.

## Interpret a lead

Blue reports 20 streams per 1,000 views and Gold reports 5. Blue deserves another test if the windows are current and comparable. The lab withholds a lead until the experiment is active, at least two cuts remain, and every included cut has a measured result on the same channel and dates. Each cut must meet the chosen view floor. Windows ending more than seven days ago trigger a refresh. Rates equal to two decimal places count as a tie.

The view floor and freshness window are local review choices. They cannot establish statistical significance or causation. Consider audience, traffic source and paid promotion before deciding. Record what to repeat, change or stop when you close the experiment.
