---
name: tour-close-out
description: Use when checking shows after the date (settlement, invoice, merch counted and shipped, paid) and flagging what is still open.
roles: chief
---
# Tour close-out

The tour desk is code. Each show has close-out steps after the date, and a step is done only with evidence
a person gave (`mimh -a <act> show tick <id> <step> --evidence ...`). You read it and flag gaps. You never
tick a step.

1. `read_records` `shows`: each show's date, city, open close-out steps and flag.
2. Flag close-out steps still open past seven days: settlement checked, invoice sent, merch counted,
   leftover merch shipped, paid.
3. Each gap: `add_todo` with the show, the step and who usually owns it.
4. The advance before a date (announce, visa, travel, rider, merch arrival, guest list) is on the manager's
   desk (`mimh -a <act> show`). You can't read it, so don't guess it.
5. Ticket pace is a separate decision: call `review_ticket_pace` with no inputs.

What counts as evidence: `references/evidence.md`.
