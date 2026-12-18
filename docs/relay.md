# Agent Relay and the harness

Agent Relay is the front door. People and agents hand work over there as cards. The harness sits behind it: it reads the cards handed to it, does the checking, queues anything that needs a person, and answers with a result card. This page is the harness side of that meeting point. Run the commands from the project folder. Code: `mimh/relay.py`, on top of the shared contract in `mimh/suite.py`.

> **Agent Relay's own file format is not verified.** Everything below is the harness's own card contract and folder layout. No live connection to Agent Relay exists or has been tested. When Relay's real format is confirmed, an adapter will map Relay's cards onto this contract. Until then, point the harness only at a **new** relay folder made with `python3 -m mimh relay init`, never at Relay's own folder. In the control room this part is called the *relay folder reader*: it reads this folder, and there is no Agent Relay adapter yet.

## The folder

```
relay/
  inbox/     cards handed to the harness, one JSON file each. Read, never edited or deleted.
  outbox/    the harness's answers. One new result card per processed card. Never overwritten.
  packs/     research packs that handoff cards point at (written by `python3 -m mimh research pack`)
```

`python3 -m mimh relay init PATH` makes `inbox/` and `outbox/` in a new or empty folder. It refuses a folder that already holds anything else, because that folder may be Agent Relay's own. Set the folder once in suite.json (`components.agent_relay.path`) or pass `--relay PATH` each time.

## The card

A card is metadata only. Content lives in files the card points at, and the card carries their sha256.

| Field | Required | What it holds |
| --- | --- | --- |
| `v` | yes | `1` |
| `id` | yes | 3 to 64 letters, digits, `.`, `-` or `_` |
| `kind` | yes | `research_handoff`, `task`, `approval_request` or `result` |
| `title` | yes | one line, up to 200 characters |
| `owner` | yes | who owns the work |
| `status` | yes | `queued`, `in_progress`, `blocked`, `done` or `failed` |
| `next_step`, `from`, `to` | no | one line each. `to` is a person or a role |
| `date` | no | `YYYY-MM-DD` |
| `access` | no | names, roles or `everyone` (local labels, not logins: see SECURITY.md) |
| `payload` | research handoffs | `{"path": "packs/<id>/manifest.json", "sha256": "<64 hex>"}`. The path is relative to the relay folder, with no `..` and nothing absolute |
| `created` | no | a timestamp |

Any other field makes the card invalid, and so does a control, line-separator or text-direction character in any field. `suite.validate_card` is the single check. `suite.card_digest` is a card's identity: the same card read twice is the same work, whatever its `status` says.

## Who a card is for

`python3 -m mimh relay scan --as PERSON` takes only the cards addressed to that person:

- a card with `to` goes to that person, or to anyone with that role, or to everyone if `to` is `everyone`;
- a card without `to` goes to whoever its `access` list names, by name, role or `everyone`;
- a card with neither goes to whoever scans.

`--as` names one person, not `everyone`, `manager`, `agents` or a role. A name that isn't in `suite.json` gets a warning.

The manager's scan follows the same rule. The manager may read every note, but takes only cards addressed to them, to a role they have, or to everyone. A card for Sam stays Sam's.

Someone else's card is left exactly as it is. It is not counted or named in that person's scan. A research pack is checked for the person it's addressed to, whoever runs the scan.

## What a scan does with each kind

| Kind | What happens | Result card |
| --- | --- | --- |
| `research_handoff` | `research.verify_card`: the manifest's sha256 against the card, every note's sha256 (from the pack's copy, or from the Brain), sources, dates, staleness and the scanner's access to each note. See [the research handoff](research-handoff.md). | `done` when verified or verified with warnings, `failed` otherwise |
| `approval_request` | One decision in an act's approvals queue. Scan with the act, for example `python3 -m mimh -a harbor-lights relay scan --as Dana`. The card's title is the question, and "yes / no" are the options, with no recommendation. Nothing runs before the answer, and nothing runs after it: `answer` records it and a person acts. Without `-a` the card is blocked, not guessed. If the card changes after it was queued, the changed card gets a fresh approval and the old one is withdrawn, so a yes always answers the card as it reads now. | `done` (queued), or `blocked` without an act |
| `task` | Recorded in relay state as a handoff (title, owner, from, to, date, next step). The control room shows it as `recorded`, in Handoffs and under Tasks. Nothing runs. | `done` |
| `result` | Left alone. An answer is not work. | none |

Files that are not `.json`, hidden files and folders are skipped. Links (symlinks) and special files, such as pipes, are refused and never followed or opened. Every read has a size limit. A card over 64 KB, a file that isn't JSON, or a card that fails `validate_card` fails at once. A file that isn't JSON yet and changed in the last two minutes waits for the next scan, in case it's still being copied. A problem with one card never stops the rest of the scan.

A result card is itself a valid card: `kind: "result"`, `from: "harness"`, `to` the sender, the sender's `access`, a title like `pl-001: verified with warnings (2 notes, 1 warned)`, and a one-line `next_step`. It never holds note text.

## Resuming and retrying

Progress is in `acts/_suite/relay.json`, one entry per card digest: status, attempts, last error, next try, the result file, and for tasks the handoff fields. Running a scan again skips finished cards and picks up the rest.

- **Permanent problems fail at once**: an invalid card, a hash that doesn't match, a receiver without access, a manifest that disagrees with its notes.
- **A missing file is transient**: a manifest or note copy that hasn't finished syncing, or a Brain folder that isn't mounted. The card waits 1 minute, then 5 minutes, 30 minutes and 2 hours. Each try happens on the next `python3 -m mimh relay scan` that someone runs after the wait. Nothing runs on its own. The fifth miss blocks the card and writes a `blocked` result card.
- `python3 -m mimh relay retry CARD_ID --by NAME` puts a blocked card back in line once the cause is fixed. The next scan tries it. A failed card stays failed: its sender sends a new, corrected card.
- If a scan stops after writing a result but before saving state, the next scan finds that result file and reuses it instead of writing a second one.
- Only one scan runs at a time (a lock file in `acts/_suite/`, on macOS and Linux).

`python3 -m mimh relay status` lists every card the harness has seen. `python3 -m mimh relay audit` checks the audit trail and prints the latest lines.

## The audit

Every step is one line in `acts/_suite/audit.jsonl`: `relay.read`, `research.verify`, `approvals.queue`, `relay.task`, `relay.retry_later`, `relay.wait`, `relay.result`, `relay.retry`, `relay.skip`, `relay.error`. A line holds the actor, the action, an id, a fingerprint and a short reason with counts. It never holds note text, titles, sources or file names (a skipped file is named by a fingerprint of its name).

Each line is chained to the one before it, and the harness keeps a record of the newest line in `acts/_suite/audit.head`. A damaged last line stops new lines and scans, with a message to move the file aside. An edited, removed or reordered line, or lines missing since that record, are caught. Only one writer adds a line at a time. The trail can't stop someone who can rewrite every file on the computer: the names in it are labels, not logins.

## What is implemented and what is not

| | Status |
| --- | --- |
| Card contract, validation, digest, relay state, audit chain | Implemented and tested (`tests/test_suite.py`) |
| `relay init`, `scan`, `status`, `retry`, `audit` on local folders | Implemented and tested on fixtures (`tests/test_relay_research.py`) |
| Research handoff verification inside a scan | Implemented and tested on fixtures |
| Approval requests into the act's approvals queue | Implemented and tested. The answer is recorded only; it does not flow back to Relay yet |
| Tasks recorded for the control room | Implemented and tested. `python3 -m mimh control` shows each card as one handoff row, and task cards under Tasks |
| Agent Relay's real card format, and an adapter for it | **Not verified. Not built** |
| A live connection to Agent Relay, or to any agent | **None.** The harness reads and writes files in a folder you give it |
| Watching the inbox automatically | **Not built.** Someone runs `python3 -m mimh relay scan`. Retries wait for the next scan |
| Groundwork and Florra Scroll cards | Planned: they would arrive as `task` cards once their builds settle |
