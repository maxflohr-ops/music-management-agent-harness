# A verifiable research handoff

One person packs Research Brain notes for a coworker. The pack goes to the harness through an Agent Relay folder. The harness checks that every note arrived unchanged, still has its sources and dates, is fresh enough to rely on, and is one the receiver may read. Then it answers in the relay outbox. Nobody has to trust a summary. Anyone holding the pack can check it.

This walkthrough uses only the fictional demo: a seven-note Brain about a made-up Phone Lab study, and three made-up people. It runs offline and changes nothing outside the demo folder. Code: `mimh/research.py` and `mimh/relay.py`. Tests: `tests/test_relay_research.py`.

## What is implemented, what is planned, what stays manual

| Step | Status |
| --- | --- |
| Read a Brain folder read-only, index notes, flag missing sources, missing dates and stale reads | **Implemented and tested** on the fictional notes |
| Sourced answers scoped to what one person may read | **Implemented and tested** |
| Agents search only notes labelled `agents` or `everyone`, with citations | **Implemented and tested** (`search_research`, offered only when a Brain is set in suite.json) |
| Build a pack (a manifest, optional copies of the notes) and one handoff card | **Implemented and tested** |
| Verify a pack by hand, or inside `relay scan` with retries and a result card | **Implemented and tested** |
| Audit trail with ids and fingerprints only | **Implemented and tested** |
| Your own Research Brain | **Not verified.** Its front matter may differ from the keys below. An adapter would map it. The harness has not read it |
| Agent Relay's real card format, a live connection to it | **Not verified, not built.** See [Agent Relay and the harness](relay.md) |
| Getting the pack to the coworker | **Manual.** Share the relay folder however you already share files. The harness sends nothing |
| Running scans | **Manual.** Someone runs `python3 -m mimh relay scan`. Nothing runs on its own |
| Telling the sender the result | **Manual.** The result card is in `outbox/`. Nothing notifies anyone |

## The note format the harness reads

```yaml
---
title: Posting windows for test accounts
sources:
  - https://example.com/reports/posting-windows
source_date: 2026-11-20      # when the source was published (YYYY, YYYY-MM or YYYY-MM-DD)
retrieved: 2026-12-12        # when someone read it (YYYY-MM-DD)
access: [research, agents]   # people, roles, agents or everyone. None means the manager only
tags: [phone-lab, timing]
---
```

Obsidian-style `[[links]]` in the body are counted, and links to missing notes are flagged. Hidden folders (`.obsidian`, `.trash`) and files over 1 MB are skipped. Linked files and folders (symlinks) and special files, such as pipes, are refused and never followed. The harness never writes to the Brain.

## Walkthrough on the demo

Open Terminal in the project folder and run each command from there. Copy them as they are.

**1. Build the demo and use it.** The demo makes a fictional roster, a Research Brain and a new relay folder, and names three people: Dana is the manager and sees every note, including manager-only ones. Sam does research. Lee is a coworker. Pick a folder that doesn't exist yet. `export` points the next commands at the demo, in this Terminal window only.

```sh
python3 -m mimh demo --out /tmp/florra-demo
export MIMH_ACTS=/tmp/florra-demo/roster
python3 -m mimh doctor
```

Doctor's suite section should say `ok` for Agent Relay (`inbox/ and outbox/ found`) and the Research Brain (`7 Markdown notes`). The demo's settings already point at both folders, so the commands below need no paths.

**2. Look at the Brain.** `--today` makes the staleness check repeatable. Leave it out to check against today.

```sh
python3 -m mimh research index --today 2026-12-17
```

The last line reads `7 notes, 3 flagged`. The flags are deliberate: `audio-hooks.md` was read 199 days ago, `open-questions.md` has no source link or source date, and `test-budget.md` has no source date.

**3. Ask, as Sam, then as Lee.** Only notes the person may read are ranked, and only notes with a source link answer. With no match, the answer is `no sourced note`.

```sh
python3 -m mimh research ask "when should we post" --as Sam --today 2026-12-17
python3 -m mimh research ask "when should we post" --as Lee --today 2026-12-17
```

Sam's first answer is the research note:

```text
[1] Posting windows for test accounts (phone-lab/posting-windows.md)
    sources: https://example.com/reports/posting-windows, https://example.net/data/test-account-log
    source date: 2026-11-20 · retrieved: 2026-12-12
```

Lee's answers never include it. It isn't counted or named for Lee.

**4. Dana packs two notes for Sam.** `--copy` puts copies of the notes in the pack, so Sam can verify without the Brain. Without it, verification reads the Brain.

```sh
python3 -m mimh research pack pl-001 --notes phone-lab/posting-windows.md,phone-lab/audio-hooks.md --to Sam --by Dana --copy
```

This writes `packs/pl-001/manifest.json`, copies of the two notes and one card, `inbox/pl-001.json`, in the demo's relay folder. The card holds the manifest's path and fingerprint (its SHA-256). The card is written last, so it never points at a half-written pack. Nothing is overwritten: the same name again is refused.

A note the receiver may not read is refused too. Try it:

```sh
python3 -m mimh research pack pl-002 --notes phone-lab/posting-windows.md --to Lee --by Dana
```

It answers `Lee may not read phone-lab/posting-windows.md`, and nothing is written.

**5. Sam scans the inbox.**

```sh
python3 -m mimh relay scan --as Sam --today 2026-12-17
```

It answers `done pl-001: verified with warnings (2 notes, 1 warned)` and writes a new result card in `outbox/`. Run the same scan again and it reports the card as already handled.

A scan takes only the cards addressed to the person running it: by name, by a role they have, or to everyone. That holds for the manager too: Dana's scan would leave this card for Sam. The pack is checked for the person it's addressed to: every note must be one Sam may read, whoever runs the scan.

**6. Sam checks the details by hand.**

```sh
python3 -m mimh research verify /tmp/florra-demo/suite/relay/inbox/pl-001.json --as Sam --today 2026-12-17
```

```text
VERIFIED WITH WARNINGS · pack pl-001 · checked as Sam
  ok      phone-lab/posting-windows.md
  warning phone-lab/audio-hooks.md: retrieved 2026-06-01, 199 days ago (over 90)
```

**7. See a change caught.** Add a line to one copied note, then verify again.

```sh
echo "changed" >> /tmp/florra-demo/suite/relay/packs/pl-001/notes/phone-lab/posting-windows.md
python3 -m mimh research verify /tmp/florra-demo/suite/relay/inbox/pl-001.json --as Sam --today 2026-12-17
```

It answers `FAILED` and names the note: `changed since it was packed`.

**8. The record.** `python3 -m mimh relay status` shows where each card stands. `python3 -m mimh relay audit` checks the audit trail and prints its latest lines: ids, fingerprints and counts, never note text. `python3 -m mimh control` shows the card as one handoff row: kind, title, owner, who it's for, next step, date, status and attempts.

When you're done, run `unset MIMH_ACTS` or open a new Terminal window. Your own data was never touched.

## What verification checks

| Check | Outcome when it fails |
| --- | --- |
| The manifest's fingerprint matches the card | failed |
| The manifest is well formed, and its note paths are relative, with no `..` | failed |
| Each note's fingerprint matches, from the pack's copy or else from the Brain | failed: "changed since it was packed" |
| The note's front matter matches what the manifest says about it | failed |
| The person the pack is for may read the note | failed. The note's path and title are not shown |
| The note has a source link and a source date | warning |
| The note was retrieved within the window (90 days by default, `--days N`) | warning |
| The pack is addressed to someone other than the person checking it | warning |
| A file is a link or a special file | failed. It is never followed or opened |
| A file is not there yet (the manifest, a copy, or no Brain to check against) | failed for now. In a relay scan it is tried again on the next scan someone runs after 1 minute, then after 5 minutes, 30 minutes and 2 hours. After that the card is blocked |

The result is `verified`, `verified with warnings` or `failed`, with reasons for each note.

## The audit trail

Each pack, scan and check adds a line to `acts/_suite/audit.jsonl`. Every line is chained to the one before it, and the harness keeps a record of the newest line. So an edited line, or lines missing since that record, are caught by `relay audit`, `doctor` and the control room. It can't stop someone who can rewrite every file on the computer. People and roles are labels, not logins. See [privacy and security](../SECURITY.md).

## Agents

An act's role agents get `search_research` when suite.json sets `components.research_brain.path` to a real folder. The tool searches only notes whose access includes `agents` or `everyone` and that have a source link. It returns citations: title, note path, source links, source date, retrieved date, any staleness flag and a short snippet. The audit records each cited note's id (a fingerprint of its path) and its SHA-256. The run's own log keeps what the agent saw, as it does for every tool, because a resumed run replays from it.

## Trying it on your own Brain

Point `--brain` at a copy of your notes folder first, not the live one:

```sh
python3 -m mimh research index --brain ~/Desktop/brain-copy
```

It shows which notes the harness understands and what it flags. If your front matter uses other keys, the notes will show up as having no sources or dates. That is the cue for an adapter, not for editing your notes to suit the harness.
