# The suite: Agent Relay in front, the harness behind it

Florra's tools are separate apps. They work together through files on one computer, not through a live connection. This page says which app owns what, how they meet, and what works today. Each row is marked one of three ways:

- **Implemented and tested:** in this harness, with automated tests that run offline.
- **In progress** or **planned:** being built, or not started. Don't rely on it yet.
- **Manual:** a person does it.

To set the suite up on a computer, follow [setup](setup.md). Run every command on this page from the project folder.

## The shape

```text
 people and agents
        │  hand work over as task cards
        ▼
 ┌──────────────┐  inbox/*.json   ┌─────────────────────────────────────────┐
 │ Agent Relay  │ ──────────────▶ │ the harness (back office)               │
 │ front door   │ ◀────────────── │ desks, approvals, retrieval, guardrails,│
 └──────────────┘  outbox/*.json  │ evaluations, logs, audit trail          │
                                  └───────────────┬─────────────────────────┘
                                                  │ reads, never edits
                                       ┌──────────┴──────────┐
                                       │ Research Brain notes │
                                       └─────────────────────┘
 Groundwork, Florra Scroll and the Phone Lab stay separate. Each is planned to meet the
 harness through Agent Relay cards, never directly.
```

**Agent Relay is the front door.** It is where people and agents hand work over and see who has it. It stays thin: intake, task cards, owners, status.

**The harness is the back office.** Anything that needs rules, evidence or a person's yes lives here. One place enforces approvals and keeps the audit trail. Relay can change, or be replaced, without moving those rules.

The files the two share are set out in [`mimh/suite.py`](../mimh/suite.py):

| File | Where | What it holds |
| --- | --- | --- |
| Settings | `acts/_suite/suite.json` | Which components exist, their folders and statuses, the chosen modules, and people with roles |
| Cards in | `<relay>/inbox/*.json` | Work handed to the harness. Read, never edited |
| Cards out | `<relay>/outbox/*.json` | The harness's answers, one new file per answer |
| Progress | `acts/_suite/relay.json` | Where each card stands, so a stopped run picks up again |
| Audit trail | `acts/_suite/audit.jsonl` | Who did what to which item, hash-chained. Never content |

A card is metadata only: an ID, a kind, a title, an owner, a status, a next step, an optional date, an access list and, for a research handoff, the path and SHA-256 of the pack it points at. The content stays in files.

## Components

| Component | Who runs it | How it meets the harness | Implemented and tested | In progress or planned | Manual |
| --- | --- | --- | --- | --- | --- |
| **Agent Relay** | Its own build | A folder with `inbox/` and `outbox/` of card files | The harness's card contract and its side of the folder: `python3 -m mimh relay init`, `scan`, `status`, `retry` and `audit`. A scan reads inbox cards (never edits them), routes each by kind and writes one answer per card to `outbox/`. A file that isn't there yet waits 1 minute, 5 minutes, 30 minutes and 2 hours, and is tried again on the next scan someone runs after each wait; then the card is blocked until `relay retry`. Each person's scan takes only the cards addressed to them, the manager's too. Links and special files are refused. Progress survives a stop. Setup records the folder; doctor checks it | Planned: an adapter once Relay's own card format is confirmed. Until then the harness has a relay folder reader, not an Agent Relay adapter. Relay's real format is not verified yet, and approval answers are not sent back to Relay | Moving work in and out of Relay. There is no verified live agent connection |
| **Research Brain** | Its own build, in your Florra Vault | A folder of Markdown notes with front matter. Read only | `python3 -m mimh research index`, `ask`, `pack` and `verify`, read only. Each note keeps its source links, source date, retrieved date and access list. A pack goes to the relay inbox as one card; the receiver verifies every note against its SHA-256 fingerprint. A pack refuses a note the receiver may not read. Tested on the made-up notes in `examples/suite/brain` | Planned: an adapter if the real Brain's front matter differs. The real Brain is still being built and hasn't been read | Writing and linking the notes |
| **Groundwork** | Its own build | Planned: cards through Agent Relay | Setup records a folder and status; doctor checks the folder exists | Planned: any exchange. Groundwork is still being built | Everything, for now |
| **Florra Scroll** | Its own build | Planned: cards through Agent Relay. No real DMs | Setup records a folder and status | Planned: any exchange. Scroll is a local prototype with simulated DMs | Everything, for now |
| **Phone Lab** | Its own build | Paused: publishing is off | Setup records it as paused | Nothing until publishing resumes | Everything |

The status in `suite.json` is what the person who runs the component says about it. The harness never raises a status on its own, and setup refuses `set up` without a folder.

## Where each AI building block lives

Do these belong in Agent Relay, or behind it in the harness? Behind it: Relay hands work over and shows who has it, and the harness does the work under its rules.

| Building block | Lives in | Interface | Implemented and tested | In progress or planned | Manual |
| --- | --- | --- | --- | --- | --- |
| **Source-grounded retrieval** | Harness | Records with an `--evidence` reference; dated source pulls; call transcripts with line references; Research Brain packs | Every record and closed task carries its evidence. Source pulls keep the pull time. `python3 -m mimh -a PROFILE calls search` finds a call by line. Agents read only their own act's records and metrics, each with its source and date | Research Brain packs: `python3 -m mimh research ask` answers only from sourced notes the person may read, and the agents' `search_research` tool sees only notes marked `agents` or `everyone`. Not planned yet: vector search. Retrieval is by word match, file, record and line | Checking that a source says what the record claims |
| **Approved tools, and MCP** | Harness | A fixed tool list per agent role in [`mimh/loop.py`](../mimh/loop.py) | Each role gets only its own tools. Web tools are off unless a run passes `--web`. Skills carry procedure, never permission: a skill can't add a tool. `python3 -m mimh skills check` fails a skill that names a tool its role doesn't have | Planned: an MCP server that exposes read-only harness views behind the same approvals | Granting any new tool, by changing the code |
| **Scoped memory** | Harness | Each act's own folder; `MEMORY.md` per act workspace; access labels in `suite.json` | No act sees another's data. Each agent's prompt holds its act's house rules, notes and `MEMORY.md`. `python3 -m mimh dream` rewrites memory with each line citing its runs, keeps the old copy, and only lets a skill from a verified run go live. Others wait for a person. Access labels decide who should see a card or note | Planned: memory scoped to a person as well as an act | Promoting a proposed skill with `python3 -m mimh promote` |
| **Orchestration and handoffs** | Agent Relay in front; harness behind | Task cards; the approvals queue; `handoff` files | The approvals queue, decision cards and a separate approval of the exact draft. `waiting`, `batch`, `answer`, `sync` and `resume` pick work back up from the run logs. The duplicate-run guard. The card contract, `python3 -m mimh relay scan` with resumable progress and retries, and approval-request cards queued as approvals: nothing runs before or after the answer | Planned: Groundwork and Florra Scroll handing work over through Relay | Handing a card between people. Relay has no verified live agent connection |
| **Evaluations** | Harness | The test suite; `--verify` on agent runs | Offline agent decision checks in [`tests/test_agent_decisions.py`](../tests/test_agent_decisions.py) with fictional cases. A run is done only when its `--verify` command passes. A check that only proves a file exists is logged as partial, not verified. `python3 -m mimh skills check`. `python3 -m mimh eval` runs offline checks in about a second: skills, house rules, card checks, the audit chain, and research and relay checks on made-up notes in a throwaway folder. Results go to `acts/_suite/evals.json` | Planned: scored evaluations of live model runs | Reading a run's result before acting on it |
| **Observability** | Harness | Run logs; reports; the audit trail | Every run keeps an event log you can replay (`python3 -m mimh runs`, `python3 -m mimh resume`). `python3 -m mimh report` shows cost, with a cap per run and per month. `python3 -m mimh -a PROFILE history` shows the journal. The suite's audit trail is hash-chained, with a record of its newest line, and `python3 -m mimh doctor` verifies it. It catches an edited line and lines missing since that record, not someone who can rewrite every file. `python3 -m mimh control` shows approvals with the command that answers each, tasks, one row per relay card, blockers and runs across the roster, in the terminal and on a private page with no scripts | Planned: a control room that refreshes on its own | Backing up `acts/` |
| **Guardrails** | Harness | Code, not prompts | House rules in code: no fake streams, payola or guarantees, and no AI wording in emails, replies or invoices. Nothing sends without a yes to that exact copy, and every sender is off until you turn it on. No network in the agent sandbox unless asked. Credentials live only in the environment or the Keychain, and settings files refuse them. The fans desk refuses private networks and keeps under-18 fans out. Budget caps | Cards from Relay are checked before anything reads them. Unknown fields, absolute paths, wrong fingerprints and control or text-direction characters are refused | Turning a sender on; answering every approval |

**MCP, plainly.** The harness doesn't expose or consume MCP today. Its agents get tools only from the per-role list in the code. The fans desk speaks A2A, the Agent2Agent protocol, outbound to fans' own agents, after your yes. That's a different protocol, and only for fan messages. An MCP server is planned, not built.

**Labels, not logins.** People and roles in `suite.json` keep the right material in front of the right person. They don't stop a determined reader: anyone with the files can read them. See [privacy guidance](../SECURITY.md).

## What can be automated now, and what's missing

**Automated now, and tested:**

- `python3 -m mimh doctor` checks the computer, each chosen module and each suite folder, and verifies the audit chain. It reads only.
- `python3 -m mimh setup` records modules, folders, statuses, people and roles, and makes a first profile. `--plan` changes nothing. `--answers FILE` runs with no questions, so a team can hand every new coworker the same file.
- `python3 -m mimh demo` builds the fictional roster and a fictional suite in a new folder.
- `python3 -m mimh relay init` makes a new relay folder. `python3 -m mimh research pack` hands notes over as one card; `python3 -m mimh relay scan` checks it and answers in `outbox/`; `python3 -m mimh research verify` re-checks it.
- `python3 -m mimh control` shows what is waiting, blocked or running. `python3 -m mimh eval` checks the house rules offline.
- A clean-install test builds the wheel, puts it in a fresh environment and walks this whole path on made-up data.

**Manual by design.** Each is printed as a step with its exact command:

- Installing software: Python, Playwright, Chromium and the `agents` extra.
- macOS permissions: Full Disk Access and the Automation prompt.
- Accounts and logins: Sendblue, Florra's Apple ID, the model provider, Bandsintown, `sendblue login`, `android login` and the mail password in the Keychain.
- Turning on any sender.

**Missing:**

- Agent Relay's own card format isn't confirmed, so there is no adapter yet. The harness reads its own card contract.
- No watcher: someone runs `python3 -m mimh relay scan`, and a retry waits for the next one. Approval answers stay in the harness and are not written back to Relay.
- The Research Brain's note format isn't verified.
- Groundwork, Florra Scroll and the Phone Lab have no interface yet.
- There is no live agent connection between any of the apps.
- There is no MCP server, no one-click installer, no scheduled background job and no per-person login.
