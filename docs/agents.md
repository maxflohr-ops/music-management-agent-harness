# The agent team

Use a decision card when a manager needs to choose one next move. Use the ordinary desk to log a fact or close a task. The ticket workflow below runs locally, including filing and answering a decision. It works without an SDK, an API key or an internet connection.

## Try a ticket decision

Open [Live shows](demo/roster.html#tour) and click **Review pace**. The bundled screen is read-only for approvals. To practice decisions, run the following in the project root. The first command creates a private, fictional copy and reuses it on subsequent runs.

```sh
python3 examples/demo.py
export MIMH_ACTS="$PWD/examples/demo-acts"
python3 -m mimh -a harbor-lights show-brief
python3 -m mimh -a harbor-lights show-brief --queue
python3 -m mimh -a harbor-lights waiting
```

Look for the ticket decision code beginning with `d`. The options depend on the evidence. In a fresh sample, the first option prepares a separate draft. In an incomplete case it records the need to check evidence. The second option holds the decision. Use the actual codes from your output in place of `DECISION_CODE` and `DRAFT_CODE` below.

```text
python3 -m mimh -a harbor-lights answer DECISION_CODE a --by Dana
python3 -m mimh -a harbor-lights waiting
python3 -m mimh -a harbor-lights answer DRAFT_CODE yes --by Dana
python3 -m mimh -a harbor-lights handoff DRAFT_CODE
unset MIMH_ACTS
```

Only answer yes after reading the entire proposed copy, channel and destination. Use `no` to reject or write a change request. `handoff` creates a local file under the profile’s `handoffs/` folder for a person to inspect. The harness never pays, schedules or signs. Six things can send, and all are off until you turn them on: the [Mac florra chat](imessage.md), [Florra's own line](florra-line.md), the [Sendblue line](sendblue.md), the [Android line](android-line.md), [`send`](outreach.md#sending-after-your-yes) and [`fans send`](fans.md). Each sends only the exact thing you said yes to. Clear `MIMH_ACTS` with `unset MIMH_ACTS` at the end of the exercise even if you hold or reject.

In the [local editor](../README.md#start-a-private-roster), the equivalent path is **Live shows → Review pace → Queue decision → Save locally**. Open **Review decision** to answer. Open **See decision → Review draft** to inspect any proposed copy. An answer to the first question can never approve the copy.

## What the card knows

| Section | Example from the dated demo |
| --- | --- |
| Reported facts | Chicago has 300 seats. Two dated reports show 95 then 104 sold. The show budget sets a 260 target. Each figure has a local record reference. |
| Missing evidence or conflicts | A later correction on the same reporting day that disagrees with the count would suspend the estimate. Check the original reports, then confirm the supported figure in Live shows. |
| Estimate | Nine tickets in seven days, multiplied by 28 days left at the latest report, adds 36. The straight-line estimate is 140 tickets, 120 below target. |
| Recommended move | Review one unpaid reminder with the artist. A budget that loses money even at capacity takes precedence over copy. |

The input references let a manager trace a number to a report. This verifies that the number is on file. It cannot establish that a promoter counted correctly. Personal notes and source wording stay out of the ticket card and manual handoff. The private show file still contains its underlying data.

The chief considers the selected profile’s future shows only. It prefers problems over shows that are on track, then shows in the next seven days. Within that window the order is conflicting reports, break-even problems, shortfalls, incomplete data and normal monitoring. Relative shortfall, date and show ID break ties.

The latest count must be at most seven days old. Two distinct, sourced dates must be no more than 14 days apart. The room and explicit target must be known. Future reports, contradictory same-day counts, falling counts and capacity conflicts suspend the forecast. These thresholds are house choices in [ticket_review.py](../mimh/ticket_review.py). A reminder also requires a recorded announcement, a public city, an eligible organic channel and permission under the artist rules.

## Resolve a disagreement

From the decision open **Compare reports**. Select the disputed date. After verifying the promoter’s evidence, choose one sourced count, enter a confirmation reference and review the change. No option is preselected. If all the figures are wrong, log the corrected report first.

The equivalent command is `python3 -m mimh -a harbor-lights show resolve SHOW_ID 104 --date YYYY-MM-DD --evidence "Promoter letter 12" --by Dana`. Use the actual show ID, verified number, report date and confirmation reference. Choosing an unsupported number, an unsourced report or a figure above capacity fails. A confirmation alone cannot authorize copy.

The journal preserves the manager’s decision independently of the original reports. The ticket card cites that journal entry. A new report for the same date reopens the check. Replaying an identical report leaves it intact. If another report arrives while the form is open, reload and compare the revised evidence. The vault’s show note retains the reference. The private proof stays in the journal.

## Approval and recovery

- **Scope.** The chief’s `review_ticket_pace` tool accepts zero arguments. It reads the bound artist’s records, files one current card, ends the turn and skips later tools from that response. Calling `show-brief` alone previews. Add `--json` for a structured result.
- **Retries.** The card key covers the day, profile, evidence and rules. Running the same review again returns the existing decision, including a hold. When evidence changes, refresh and queue a new decision. It replaces pending ticket items. A new count can require new consent even when the words stay the same. Rejected copy stays closed.
- **Exact review.** Drafts and decisions have different codes. Duplicate drafts are checked across runs within the profile. Before a handoff, code checks the exact payload, current policy, approval record and applicable ticket evidence. An existing identical local copy is reused. A different file is left untouched. Previously exported copies cannot be recalled. Verify that the evidence still holds before use.
- **Other questions.** A model’s `ask_owner` pauses its run. `answer` records the response locally. An explicit `answer … --resume`, `decide` or `sync` can continue a cloud run. The local ticket decision is terminal. It does not require `sync`. For an interrupted run inspect `runs` and `waiting` before `resume`. Keep the artist and role unchanged.
- **What agents read back.** `read_records` queue and approved show that a draft exists and where it stands. The recipient's address, the creator, where the address was found, the manager's budget words and a bounty's contact email are blank in that view. Email drafts and replies that use AI wording are refused, because they go out in the manager's name.
- **Limits.** This is a single trusted operator design. An operator label is an audit detail. It does not authenticate identity. Never attach a sender to an approval file, outbox or handoff folder. See [Security](../SECURITY.md).

## Optional model runs

| Default name | Role | Scope |
| --- | --- | --- |
| Reid | `chief` | Meeting actions, owner questions, ticket review, local follow-ups and email drafts |
| Nova | `marketing` | Signal review, creative hooks, local copy, email drafts and [UGC creator targets](outreach.md) |
| Penny | `royalty` | Read the catalog and metrics, flag gaps and record follow-ups |
| Ava | Approvals | Local code records the decision maker’s answer and prepares a private review batch |

The CLI checks the role again when dispatching model tool calls. Artist runs have no model-accessible command shell, approval function or manual handoff tool. Roles can read sensitive material in the selected work folder. The normal model context can contain recent meeting details, memory and artist rules. General-purpose model outputs need human review.

### Skills

Each role gets its own playbooks, built in under `mimh/skills/`. The prompt lists one line per skill. The agent loads the full steps with `load_skill` when a task fits, and a skill's reference files only when the steps point at them. A skill carries procedure, never permission: it can't give an agent a tool its role lacks.

| Role | Built-in skills |
| --- | --- |
| Reid · `chief` | call-actions, curator-press-outreach, focus-guard, opportunities, release-war-room, tour-close-out, weekly-review |
| Nova · `marketing` | curator-press-outreach, fan-page-bounty, release-rollout, release-war-room, ugc-creator-outreach |
| Penny · `royalty` | catalog-gap-audit |

`python3 -m mimh skills list --as marketing` shows what one role sees. `skills show NAME [FILE]` prints one. `skills check` checks every skill: its name and description, its roles, that each tool it names belongs to one of those roles, that each file it points at exists and that each `mimh` command it gives is real. `dream` can write learned skills from verified runs. A learned skill never replaces a built-in one, and one proposed under a built-in name waits in `skills/_proposed/`.

For cloud use install the `agents` extra, configure `ANTHROPIC_API_KEY` privately and review your provider’s retention and billing settings first. One example is `python3 -m mimh -a riverside run "Review open items for this week" --as chief --budget 1`. Web tools require `--web` in the CLI. When embedding the Python Agent class, set `web=False` explicitly. See [the provider’s models](https://platform.claude.com/docs/en/models/overview) and [pricing](https://platform.claude.com/docs/en/about-claude/pricing).

A model request can cost money without web tools. `run`, `resume`, `decide`, `sync`, `answer --resume`, `thread`, `calls scan --thread`, `pull --react`, `refresh --with-agents` and `dream` can transmit context. Even `dream --dry-run` can call the provider while suppressing local memory writes. A separate memory pass can update stored context and skills. Review it before reuse.

Run and monthly estimates are checked between model calls. One response, concurrent work, model overrides and provider charges can exceed them. Unknown models use the default estimate. The separate memory pass is outside the normal loop. Set provider-side spending limits. Do not rely on these estimates as a hard billing cap.

## Repeat the evaluation

Install the [development dependencies](../CONTRIBUTING.md), then run the following.

```sh
python3 -m pytest -q tests/test_agent_decisions.py
python3 -m pytest -q tests/test_desk.py
```

The first suite uses synthetic records, a fake model, local CLI calls, concurrent submissions and simulated interruptions. It checks clean evidence, missing facts, incorrect dates, conflict handling, wrong artist and role, refusal, duplicate runs, a corrected count after approval, tampering and absence of private evidence in the card or handoff. The desk suite checks phone and desktop interaction, changed evidence during review, stale form submissions and privacy. These tests cannot measure a live model’s likelihood of choosing the right tool. Use the local command for a predictable decision.
