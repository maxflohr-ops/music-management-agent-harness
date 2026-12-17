---
name: release-war-room
description: Use when checking a release's dated countdown (what is done with evidence, what is overdue, what blocks release day).
roles: chief, marketing
---
# Release war room

The war room is code: each release has dated steps, and a step is done only with evidence a person gave
(`mimh -a <act> release tick <title> <step> --evidence ...`). You read it and say what it means. You never
tick a step.

1. `read_records` `releases`. For each release: days to go, steps done (with their evidence), overdue, due
   within a week.
2. For each overdue step, say what it blocks. A late Spotify pitch can't be fixed by working harder: Spotify
   needs it at least 7 days before release.
3. If a date has to move, file it with `ask_owner`: options such as "Hold the date and cut X" and "Move release
   to <date>", your pick first, what each costs.
4. Every follow-up a person must do: the chief adds an `add_todo` with the step and its due date. Marketing
   lists them in its summary.

Lead times and where they come from: `references/lead-times.md`.
