# Changes

## Unreleased · next review candidate

- **@accounting.** Tag a text, an email or a call with `@accounting` and the accounting desk picks it up. That covers the florra chat, your own text thread, Apple Mail on the Mac, a drop folder of `.eml` files, imported call transcripts ("at accounting") and `mimh accounting add`. It reads in or out, amount and currency, who and the due date, then texts you a code. `yes CODE` logs it to `acts/_accounting/ledger.csv` in the Money Radar columns. `no CODE` drops it. See [the guide](docs/accounting.md).
- The desk tracks money only. It never pays, sends or invoices, and never marks a line paid. Account, card, routing and IBAN numbers are cut before anything is stored. A payee change is held until you confirm it by phone (`answer CODE yes --called`). The same line is never logged twice. `imessage watch` runs the desk on each pass.
- No journal migration. 18 new checks in tests/test_accounting.py.
- **The florra group chat.** An artist texts a request starting with “florra”, in a shared iMessage group or their one-to-one thread with the manager. A link request stages a change to the profile's links. The manager gets the request, the change and the exact reply in their own text-yourself thread, and answers `yes CODE` or `no CODE`. On yes the harness applies the change and sends the approved reply, signed “— Florra”. With `--approve-in-chat` the request and your yes or no stay in the artist's chat instead. See [the guide](docs/imessage.md).
- Reads the macOS Messages database read-only, and only the listed group chats and the manager's own thread. Only listed members with the trigger word count. Replies go through the normal approvals queue and house rules. A stale link change is refused, and an interrupted send is never repeated without a check.
- Sending is off by default. Without it, an approved reply becomes a manual handoff. No model, network or background job is involved. Needs Full Disk Access for the app that runs `mimh`, and Automation permission for Messages on the first send.
- No journal migration. 24 new checks in tests/test_imessage.py use a fixture Messages database.

## 0.3.1rc1 · review candidate

- Exclusivity checks now count a campaign's paid media and licensed usage, not only its posting dates. A competing post that ends before a hold but keeps running as paid ads or usage during the hold is flagged in both directions. Boundary days count, and an open-ended campaign is never shortened by a usage date.
- Brand and sync opportunities carry an optional product category and an exclusive hold check. A lead whose category and market fall inside another partner's active exclusive hold shows **exclusive hold**, and a blank category under an active hold shows **category unknown**. Either one blocks qualification, outreach and a win until the manager records a cleared hold check with new evidence. The holding partner's own leads and cancelled or passed holds are not flagged.
- A playback report that only changes the platform's capitalization now resolves the same muted-post case. Post IDs still match exactly. Replay creates no second case or draft, and a restore for another release leaves the case open.
- The README's editor setup updates pip inside the virtual environment first. macOS's bundled pip 21.2 could not do the editable install.
- No journal migration. Existing opportunities read the new fields as blank and unchecked. Review active brand leads after upgrading.

## 0.3.0rc1 · local workflow candidate

- Follow-through cases and opportunity tracking support selected email headers, event exports, prospect lists and local show discovery. Dated conflicts and replies trigger review.
- Per-artist intelligence retains source-backed observations, replacements, decisions and lessons. Unconfirmed or conflicting preferences stay out of show matching.
- Campaign experiments import creative variants and measured outcomes separately. Artist portals use an independent draft review and expiry.
- Back up the complete roster first. Existing journals load without migration. Once new record types are saved, use this version or later to read them. This release installs no background service.
- [Walkthrough](docs/workflows.md) and [fictional edition](docs/demo/harbor-lights/portal.html).

## 0.2.1rc1 · local review candidate

- Music Management Agent Harness is the public name. The Python distribution and `mimh` CLI keep their existing names.
- The private brief and desk can review one reported mute per platform post. Source references, missing evidence, conflicting IDs and a later playback confirmation follow the same case. `book mutes` includes resolved cases. This is a read-only workflow for manually structured reports.
- Audience CSVs with explicit artist columns are filtered before aggregation. Release IDs retain leading zeros. Missing comparisons stay unknown. Check existing imports again before relying on the new filters.
- Updating requires no journal migration. Keep private data outside the checkout. Review the [input format](docs/sources.md#review-a-reported-mute) and [privacy guidance](SECURITY.md).

## 0.2.0 · 14 December 2026

### Manager workflows

- Daily brief for the whole roster with owner, talent, urgency and area filters. Eight existing per-profile tabs remain available. The separate local editor supports first-run intake, mobile forms and review before save.
- A versioned journal per artist or creator for deals, exclusivity, usage periods, deliverables, consent references, partial payments, reversals, expenses, show budgets, rights, campaign goals, readings and follow-ups.
- Statement reconciliation by recording and currency with independent control totals, repeated-line references, negative adjustments and optional exception output.
- A one-show decision for the chief of staff, also available through `show-brief`. It combines reported evidence with a labeled estimate, missing facts, conflicts and one recommendation. A manager can resolve same-day disagreements without replacing the reports. The next new report on that date reopens the review.
- Separate approval of exact draft content and an optional manual-only export. Repeated submissions reuse existing decisions and drafts. The agent cannot issue a human answer, execute a shell in the artist workspace or produce an approved handoff.
- A private vault with Kepano’s public folder layout, linked records, weekly reviews, meeting clippings, templates and 29 Bases. A separate starter works before a roster exists.
- More careful call routing and quote checks, source freshness, reading intervals, Shopify quantities and per-store credentials. Alerts identify observations to investigate. They make no claim about virality.
- Limited printable artist update, internal CSV ledger and private calendar snapshot.

### Upgrade from 0.1

1. Stop any local writers. Back up the whole private data root, including all hidden files. Restore a working copy into a separate private directory for the first check. Never use a public example as an upgrade target.
2. The default data root remains `acts/` under the current working directory. Set `MIMH_ACTS` to your working copy, run `python3 -m mimh acts` and check names, roles, time zones and source settings. Use `-a ID book money` to compare old entries. The journal can read legacy money records without rewriting their files. A newer journal version of an entry takes precedence.
3. Run `python3 -m mimh vault --dry-run`. If a folder named Vault already has unrelated files, preserve it separately. Only a marked starter can be explicitly adopted. Run `python3 -m mimh dashboard` to generate the private team files and `python3 -m mimh vault --check` to check the notes.
4. Review pending approvals. Existing records remain readable. An old approval without a matching content digest does not qualify for manual handoff. Prepare and approve a fresh, revised draft as needed. Remove or disable any independent sender before using this project. The local outbox can contain pending material.
5. Install the optional `browser` extra for the editor and the `agents` extra only for model work. `answer` saves locally. Resuming a model is explicit. CLI web tools require `--web`. The Python Agent constructor retains its prior default, so pass `web=False` when embedding it without web tools.
6. Inspect `daily` for each profile. The editor starts with local CSV imports and refresh disabled. The CLI template retains `daily: true` for compatibility. The two shell scripts each run once and require `--with-agents` for model reactions. No jobs are installed. Confirm per-profile shop token mappings before API use.

See [the field guide](docs/manager-guide.md), [agent checks](docs/agents.md), [vault layout](docs/vault.md) and [privacy boundaries](SECURITY.md).

## 0.1.0

The original distribution included artist workspaces, model roles and run logs, checks and approvals, release and tour desks, call intake, source readers and a client dashboard.
