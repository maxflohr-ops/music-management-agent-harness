---
name: weekly-review
description: Use for the weekly management read (what moved, what waits on the decider, what slipped, the one next move).
roles: chief
---
# Weekly review

Verdict first, then at most three points.

1. What moved: `read_metrics` `all`. Each number with its source and pull date. A number you didn't read
   doesn't go in.
2. What waits on the decider: `read_records` `queue`, oldest first. Anything older than a week is a point.
   `read_records` `priorities` gives the desk's open items by urgency and area.
3. What slipped: `read_records` `releases` and `shows`, overdue steps only.
4. Open threads: `read_records` `actions` for call actions past due, and `todos`.
5. The one next move: the single thing that unblocks the most, with who does it.

Shape:

    Verdict: <one line>
    1. <point, with source>
    2. ...
    Next move: <one thing, who>

Parked ideas and follow-ups go to `add_todo`, not into the review.
