# The control room and the evals

Two commands give the manager one look at the whole roster and the suite, and one quick proof that the house rules still hold. Run them from the project folder.

```sh
python3 -m mimh control                    # text in the terminal, and a private page at acts/_suite/control.html
python3 -m mimh control --json             # counts only, for a status line (the page path goes to stderr)
python3 -m mimh control --no-page          # text only
python3 -m mimh -a harbor-lights control   # one act instead of the roster
python3 -m mimh eval                       # offline guardrail checks; exits 1 if any fails
```

Both read the harness's own files. Neither opens a network connection, calls a model, installs anything, or changes a card, a record or an approval. Agent Relay is a folder of card files here. The control room never says a connection is live.

## What each section shows, and where the numbers come from

| Section | Shows | Read from |
|---|---|---|
| Approvals | Everything waiting on the manager across every profile: count by kind, then oldest first with its age. Each item has the exact command that answers it, such as `python3 -m mimh -a harbor-lights answer CODE yes` for a draft (or `a` or `b` for a decision), or `python3 -m mimh accounting answer CODE yes` | Each act's `work/.mimh/store/approvals.jsonl` (pending rows), the accounting desk's waiting and held lines (`acts/_accounting/state.json`), and `approval_request` cards in the relay inbox that no scan has queued in an act yet. Once a scan queues one, it is listed from that act's queue. A blocked one is listed under Blockers only |
| Tasks | Open items from the daily brief: follow-ups, dated deadlines, and the rest, by urgency; relay task cards the harness recorded; agent to-dos per act. The first 25 are listed, then `+N more` | `briefing.snapshot` for each act (the same queue as `python3 -m mimh brief`), minus approvals and data checks; `relay.json`; `store/todos.jsonl` |
| Handoffs | Cards by status (queued, in progress, blocked, done, failed, recorded). One row per card: kind, title, owner, who it's for, next step, date, status and attempts. A task card the harness recorded shows `recorded`. New inbox cards not scanned yet, inbox cards the card check refuses, and the newest outbox answers. The 25 newest cards are listed, then `+N more` | `acts/_suite/relay.json` (each card's progress), and `inbox/` and `outbox/` in the relay folder that `suite.json` names for `agent_relay` |
| Blockers | Blocked or failed cards with their last short reason, attempts, file and next step; the tour desk's Bandsintown fix list; open rights cases; money drafts with checks; fan campaigns approved but not sent, or with a send that needs a person's check; stale or broken data sources; a broken audit chain; a failed last eval; a suite folder that isn't there. A refused card that a scan already failed is listed once | `relay.json`; the brief's tour, rights and data items; `acts/_money/state.json`; `fans/campaigns/*.json`; `acts/_suite/audit.jsonl`; `acts/_suite/evals.json` |
| Observability | The last agent runs (status, turns, cost) and 7-day and month spend; the last relay scan; whether the audit chain verifies, and its last actions; the last eval; what the research and relay modules report about themselves, such as how many notes are manager only | Run logs in `work/.mimh/runs/` (`log.py`), cost from `report.py` and `brain.cost_of`; the newest `relay.*` audit line (or the newest card update in `relay.json`); `suite.verify_audit` and `suite.read_audit`; `evals.json`; `control_status(acts)` in `mimh/research.py` and `mimh/relay.py` |
| Building blocks | Where retrieval, tools/MCP, memory, orchestration and handoffs, evaluations, observability and guardrails live, and their state. The relay part is called the relay folder reader: there is no Agent Relay adapter yet | The installed code: the role tool lists in `loop.py`, whether `mimh.research` and `mimh.relay` import, whether any module mentions MCP, and which test files are in this checkout |
| Suite components | Each component's status as its owner wrote it in `suite.json`, and whether its folder is there | `acts/_suite/suite.json`. The harness never upgrades a status on its own |

Ages, "next try" and "last scan" times are local to the computer that built the page. A card waiting for a retry is tried again by the first `python3 -m mimh relay scan` someone runs after its next try time. Nothing runs on its own.

## What's private

`control.html` is for the manager only. It sits in `acts/_suite/`, outside every act's work folder, so no agent reads it. It has no scripts and blocks every network request.

Even so, it shows only counts, codes, statuses, dates, titles and short reasons. It never shows a draft's body, an email address or where it was found, a card's payload path or fingerprint, an audit line's detail, a fan, or a money check's wording. `python3 -m mimh control --json` drops the titles and codes too: it is counts only, safe for a status line in Agent Relay.

`evals.json` holds check names, pass or fail, and a short reason this harness wrote. The draft fixtures' text is never saved.

## The evals

`python3 -m mimh eval` runs in well under a second on a small roster. Each check passes, fails or is skipped.

| Group | Checks |
|---|---|
| skills | `python3 -m mimh skills check` on the built-in playbooks, and on each act's learned skills if it has any |
| rules | The house rules refuse: AI or "Claude" wording in an email to an artist, AI wording in a reply, a Spark Ads code in outreach, money named by an agent in outreach, a fan message or campaign signed as the artist. Nothing refused reaches the queue. A plain draft and a team sign-off still get through, so a rule that blocks everything fails |
| cards | A good card passes. Ten bad cards are refused for the right reason: wrong version, unknown kind or status, a payload outside the handoff folder or at an absolute path, no fingerprint, a research handoff with no payload, an unknown field, a two-line title, access as a bare string |
| audit | The real audit chain verifies, and an edited line in a scratch copy is caught |
| research, relay | Another module's own fixtures, through the hook below. Skipped if the module isn't installed |

The draft and card fixtures run in a throwaway act in a temporary folder. No real act, queue or audit line is touched.

## Hooks for the relay and research modules

The control room and the evals call two optional functions. A module that doesn't have them is shown as "installed" or skipped. A function that raises shows its error type and a short message, with any file path taken out.

```python
def control_status(acts: Path) -> dict   # short scalars only: {"notes": 7, "manager only": 2} (status() works too)
def eval_checks(acts: Path) -> list      # [{"name": "pack verifies", "ok": True, "detail": "3 notes"}]
```

`acts` is the acts folder. Only numbers, booleans and strings of 80 characters or less from `control_status()` are shown. Nested values are dropped. Keep note text and source content out of both.

## Planned, not built

- MCP: there is no MCP client or server in the harness. Tools are the fixed per-role lists in `loop.py`.
- A live Agent Relay connection: the relay is files on disk. Nothing here checks that Agent Relay itself is running.
- An Agent Relay adapter: Relay's own card format isn't verified, so there is none. The relay folder reader (`mimh/relay.py`) and the Research Brain reader (`mimh/research.py`) are installed and report to the control room.
- Access per person in the control room: the page is the manager's. `suite.may_read` labels are not applied to it yet.
- Scheduled runs: run `python3 -m mimh eval` and `python3 -m mimh control` yourself, or from a scheduler you already trust.
