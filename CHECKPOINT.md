# Manager desk 0.2.0

**Local release checked on 14 December 2026.** The original 0.1.0 ZIP is unchanged. The code, [fictional demo](docs/demo/roster.html), [manager guide](docs/manager-guide.md), [agent evaluation](docs/agents.md), [vault setup](docs/vault.md) and [research](docs/research.md) are in this project.

## Try one decision

Open Live shows → Review pace. The Chicago reports went from 95 to 104 sold in seven days. Keeping that pace for the remaining 28 days from the last report would reach 140 against a target of 260. The next step is to review an unpaid reminder. The manager can hold or request a draft. Approving a draft requires another explicit answer. The optional handoff is a local file.

With 104 and 121 reported for the same date, the estimate is withheld. The manager can check both sources and confirm a figure. A third report invalidates the old choice. The journal retains the original decision and the show keeps all reports.

## Verification

- **243 passed, 0 failed, 0 skipped** in a clean extraction of the release candidate with Python 3.9.6 and Chromium. All 56 original tests are unchanged.
- The suite includes **50 agent cases** and **18 desk checks**. It covers missing, stale, conflicting and wrong-artist evidence, replay, interrupted tools, altered drafts, changed policy and separate approval. Phone checks ran at 390 × 844. The evidence wording stayed out of the ticket card and handoff.
- The installed wheel passed the 22-command manager walkthrough without browser or model dependencies. Synthetic calls, local CSV imports, starter adoption, task history, approval, manual handoff and replay also passed.
- Both macOS extraction methods preserved Unicode paths. The fictional vault has 167 notes, the blank starter 55 and each has 29 Bases. Local links, embedded views, YAML front matter and Base definitions were checked. The standalone example matches its source-package copy.

## What still needs validation

No blocker remains for the local demonstration. Before live use, validate source mappings and permissions against authorized, isolated exports. Inspect interactive views in the target Obsidian version. A real model’s tool choices, provider billing and live source APIs were outside these synthetic checks. Shared hosting requires authenticated access controls. No client data, sending, publication, scheduled jobs or paid calls were involved.
