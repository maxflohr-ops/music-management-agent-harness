# Changes

## 0.3.3rc2 · review candidate

- **Connect Shopify by entering your info.** `python3 -m mimh -a PROFILE shopify connect` asks for the store address and the Admin API access token (typing hidden). The local editor's Money page has a Connect Shopify form with the same two fields. The token is checked with Shopify, then kept in the Mac's Keychain, one item per profile. It is never written to a file or shown again. Off a Mac, the harness names the variable to set. `shopify status` and `shopify disconnect` say where the token is and remove it. Doctor, interactive setup, pulls, the desk and the artist file all point to this step instead of asking for environment variables.
- The made-up Shopify token is gone from the tests.
- No journal migration.

## 0.3.3rc1 · review candidate

- **Fans desk.** Your own opted-in fan list, imported from your capture pages. A texting export counts only for fans who also gave an email. Consent is per kind, email needs a confirmed double opt-in, an opt-out is permanent and under-18s are refused. A new show, presale, merch drop or tour demand signal drafts one campaign. You approve its exact copy and recipient list once. Each fan's own AI agent gets it over A2A, with email as the fallback. Off unless `sources.fans.send` is true. Agents see counts only. [Fans](docs/fans.md).
- **Tour desk.** RSVPs, sign-ups and the fan list by city against the room's capacity, with flags for a room that could sell out, low interest close to the date, and cities with demand but no show. A Bandsintown check compares each listing with your show record and writes a fix list. Nothing writes to Bandsintown. [Tour](docs/tour.md).
- **Money desk.** Invoice drafts for your commission, fronted costs and agency statements, with one number sequence per issuer. Bank details stay in a manager-only file. The getback float tracks fronted spend against what each payer approved, and shared vendor bills split into each artist's lines. A year-end 1099 list for your CPA, by payment method, with tax IDs refused. [Money](docs/money.md).
- **Rights desk.** Brands using a song without a license, sample clearances in and out, and mis-tagged audio on TikTok, Instagram and YouTube grouped by sound ID with the views at stake. Code drafts the note to your lawyer and one batch request to your label's rights admin. Both wait for your yes. [Rights](docs/rights.md).
- **Reviewed before release.** Three independent reviewers checked the four desks, and their findings are fixed. Among them: a fan who later says no or unsubscribes is no longer messaged, unreadable ages are skipped, fan emails respect your do-not-contact list, fans' agents are reached only at the public address that was checked, rights notes and bank details stay out of agents' view, and private folders stay out of release files.
- **Coworker onboarding.** `python3 -m mimh doctor` checks Python, the package, each chosen module and each suite folder, by name only for keys, and verifies the audit chain. `python3 -m mimh setup` records modules, folders, statuses, people and roles. `--plan` changes nothing, `--answers FILE` runs with no questions, and credentials are refused. `python3 -m mimh demo` builds a made-up roster and suite in a new folder. Nothing installs, signs in, connects or sends. [Setup](docs/setup.md).
- **Research handoff through Agent Relay.** `python3 -m mimh research index`, `ask`, `pack` and `verify` read a Research Brain folder and never write to it. Answers come only from sourced notes the person may read. A pack goes to the relay inbox as one card. `python3 -m mimh relay scan` verifies it and writes one answer to `outbox/`. A missing file is tried again by the next scan someone runs after 1 minute, 5 minutes, 30 minutes and 2 hours, then the card is blocked until `relay retry`. Nothing runs on its own. Approval-request cards join the approvals queue and nothing runs from them. The audit trail is hash-chained and holds IDs and fingerprints, never note text. Agent Relay's own card format and the real Brain's notes are not verified. [Research handoff](docs/research-handoff.md) · [Relay](docs/relay.md).
- **Control room and evals.** `python3 -m mimh control` shows approvals, tasks, handoffs, blockers, runs and where each AI building block lives, in the terminal and on a private page with no scripts. `python3 -m mimh eval` checks skills, house rules, cards, the audit chain and the research and relay paths on made-up data in a throwaway folder. [Control room](docs/control.md).
- **Access labels tightened.** Someone with the manager role sees every note. Anyone not named in `suite.json` sees only notes marked `everyone`, even if their name matches a role.
- **Clean-install test.** The wheel is built, unpacked into a fresh environment and walked through doctor, setup, a research handoff, the control room and the evals, on made-up data.
- **Reviewed before release: the suite.** Independent reviewers checked setup, the research handoff, the relay folder and the control room, and their findings are fixed. Linked files and special files in the Brain or the relay folder are refused, and every read has a size limit. Someone who may not read a note gets the same answer whether it exists or not. The manager's scan takes only cards addressed to the manager, and a pack is checked for the person it's addressed to. One writer at a time adds to the audit trail, and it keeps a record of its newest line, so missing lines are caught as well as edited ones. Setup makes a new person a coworker unless you say otherwise, keeps a component's saved status, refuses a key anywhere in a value, and prints only JSON with `--json`. The control room shows one row per relay card, with its title, owner, next step and attempts, and the command that answers each approval. The docs write every command as `python3 -m mimh`, which works from the project folder.
- Qwen is out of the model routes for now.
- No journal migration.

## 0.3.2rc1 · review candidate

- `mimh models` lists a model route for each desk job with an estimated monthly cost. The jobs are watchers, call transcripts, phone and meeting voice, the research sweep, the weekly ideas pass, stream chat, clip picks and comment replies. It calls no model. Override a route with `--use JOB=MODEL` or `"models"` in `act.json`. [Model routes](docs/models.md).
- `mimh.routing.OpenAICompatible` runs a text-only job on any OpenAI-compatible endpoint and returns a draft with its token use and cost. Hyperbolic is the default and needs `HYPERBOLIC_API_KEY`. Agent runs stay on Claude because they use tools.
- Live jobs refuse a model that reasons on every turn. Comment and stream jobs are limited to accounts and shows you run.

- **@accounting.** Tag a text, an email or a call with `@accounting` and the accounting desk picks it up. That covers the florra chat, your own text thread, Apple Mail on the Mac, a drop folder of `.eml` files, imported call transcripts ("at accounting") and `mimh accounting add`. It reads in or out, amount and currency, who and the due date, then texts you a code. `yes CODE` logs it to `acts/_accounting/ledger.csv` in the Money Radar columns. `no CODE` drops it. See [the guide](docs/accounting.md).
- The desk tracks money only. It never pays, sends or invoices, and never marks a line paid. Account, card, routing and IBAN numbers are cut before anything is stored. A payee change is held until you confirm it by phone (`answer CODE yes --called`). A line that matches one already logged needs its own yes. `imessage watch` runs the desk on each pass.
- No journal migration. 28 checks in tests/test_accounting.py.

- **The florra group chat.** An artist texts a request starting with “florra”, in a shared iMessage group or their one-to-one thread with the manager. A link request stages a change to the profile's links. The manager gets the request, the change and the exact reply in their own text-yourself thread, and answers `yes CODE` or `no CODE`. On yes the harness applies the change and sends the approved reply, signed “— Florra”. With `--approve-in-chat` the request and your yes or no stay in the artist's chat instead. See [the guide](docs/imessage.md).
- Reads the macOS Messages database read-only, and only the listed group chats and the manager's own thread. Only listed members with the trigger word count. Replies go through the normal approvals queue and house rules. A stale link change is refused, and an interrupted send is never repeated without a check.
- Sending is off by default. Without it, an approved reply becomes a manual handoff. No model, network or background job is involved. Needs Full Disk Access for the app that runs `mimh`, and Automation permission for Messages on the first send.
- No journal migration. 24 new checks in tests/test_imessage.py use a fixture Messages database.

- **Florra's own line.** `mimh line` runs the florra chat in a separate Mac account signed in to Florra's own Apple ID, so Florra is its own member of the group and replies from its own number or address. It's free. Your yes comes from your `approve_from` numbers, texted to Florra or, with `--approve-in-chat`, in the group. Florra's own posts never count as requests or answers. It keeps its own settings (`sources.florra_line`) and codes, so your own Mac chat keeps running. See [the guide](docs/florra-line.md). 8 new checks in tests/test_florra_line.py.
- **The Sendblue line.** The florra group chat can also run on a hosted iMessage number through Sendblue. Florra sits in the group with you and the artist, or in the artist's one-to-one thread with the line. Requests, your yes, link updates and replies work as on the Mac, with replies from Florra's number. Your yes comes only from your `approve_from` numbers, texted to the line or, with `--approve-in-chat`, in the group. See [the guide](docs/sendblue.md).
- It listens by polling Sendblue's message list. It needs no webhook, web server, Messages database or Full Disk Access. Setup confirms the artist is in the group and treats everything already on the line as read, even when Sendblue's clock runs ahead.
- Every card and reply carries an idempotency key. A send with no clear outcome stays open. The next pass or `sendblue check CODE` settles it from Sendblue's record, so a reply is never sent twice. `sendblue login` keeps the keys in the Mac's Keychain.
- The Mac version now shares its request, answer and delivery path with the line, and leaves an unclear send open instead of retrying it. No journal migration. 22 new checks in tests/test_sendblue.py use a fake Sendblue and no network.

- **Soundcharts.** `sources.soundcharts` reads followers per platform and Spotify monthly listeners from one artist UUID, with `SOUNDCHARTS_APP_ID` and `SOUNDCHARTS_API_KEY`. Each number keeps its date. A missing count stays unknown, and likes or views never stand in for followers. [Setup](docs/sources.md#optional-online-sources).
- **The fan page tracker.** Put Chartex's Fan Pages CSV in the profile's `fan-pages/` folder, outside `work/`. `mimh -a ID fanpages` ranks fan-run pages by median views and last post. The Fans tab shows them with fan-page videos per day and the Soundcharts audience. A page gaining fast raises an alert to investigate. [Guide](docs/sources.md#track-fan-pages).
- An email needs the place it was read. `fanpages under18 @handle` takes the page off every list, deletes its contact and rebuilds the snapshot. Agents read only the snapshot, which carries no addresses. Old exports go stale and never fill blanks in newer ones.
- No journal migration. New CLI profiles list both sources in `act.json` and report them as not read until set up, like the other blank sources. 10 new checks in tests/test_fan_pages_soundcharts.py use a fake Soundcharts and fictional exports.

- **The Android line.** `mimh android` runs the florra chat by plain text from Florra's own SIM in an Android phone, through the free, open-source SMS Gateway for Android app in Local Server mode. Artists text Florra one-to-one. Your yes comes only from your `approve_from` number, texted to Florra. Replies are signed "— Florra". See [the guide](docs/android-line.md).
- One-to-one only. A text to several numbers goes out as separate texts, so setup and `act.json` refuse groups and in-chat approval. Picture and group messages (MMS) are skipped.
- It polls the phone's inbox over the home Wi-Fi. No webhook, no server on the Mac, no certificate and no cloud relay. Plain http goes only to a private address. `android login` keeps the phone's address and login in the Mac's Keychain.
- Each reply carries an ID the phone refuses to repeat. A send with no clear outcome stays open until the phone's own record settles it, on the next pass or with `android check CODE`. A reported failure texts you, and `android send CODE` retries under a new ID. It shares the request, answer and delivery path with the other lines. No journal migration. 27 new checks in tests/test_android.py use a fake phone, one of them over a loopback socket, and no outside network. Behaviour on a real phone is not yet verified.

- **UGC creator outreach.** Nova adds creators already posting in a song's lane (`add_creator_target`). `mimh -a <act> ugc draft "<song>"` writes one email each in the manager's format: why them, the paid ask and window, organic with no ads, their rate for 1, 3 and 5, an 18+ check and the links. Code writes it, never a model. `ugc campaign`, `add`, `import`, `rate` and `list` cover the rest. See [the guide](docs/outreach.md).
- An email address needs a recorded source. Creators name their own rate; the only money in an email is a budget the manager set on the campaign, bound to that exact copy. Under-18 creators get no email, and a flag added after the yes holds it. Outreach that mentions Spark Ads or a Spark code is refused.
- **Bounty Sounds bounties.** `mimh -a <act> bounty draft "<song>" --per-1k 1 --purse 500` queues the listing for a yes, exactly as Bounty Sounds' public listings API takes it, with featured placement always none. Agents can't draft one.
- **`send` after a yes.** `mimh -a <act> send CODE` sends one approved email draft (creator outreach or a pitch) through your mail server, or lists one approved bounty, using the same exact-copy handoff as `handoff`. Both are off by default (`sources.email.send`, `sources.bounty_sounds.send`); off, the handoff file goes to a person. Passwords and tokens come from the environment or the Mac's Keychain, never act.json. A send is recorded before and after, and an unclear one waits for `send settle CODE sent|not-sent`. The checkout link for the listing fee goes to a person and is never opened.
- **Built-in skills.** Eleven role-scoped playbooks ship in `mimh/skills/`: call-actions, catalog-gap-audit, curator-press-outreach, fan-page-bounty, focus-guard, opportunities, release-rollout, release-war-room, tour-close-out, ugc-creator-outreach and weekly-review. Each agent's index lists only its role's skills; `load_skill` reads the steps and their reference files on demand. `mimh skills list|show|check` checks names, roles, tools, files and the `mimh` commands each skill gives. A learned skill never replaces a built-in one.
- No journal migration. 23 new checks in tests/test_outreach.py and tests/test_skills.py use a fake mail server, a fake Bounty Sounds and a loopback server, with no network.

- **Reviewed before release.** Three independent reviewers checked safety, code and the manager's read. Fixed from their findings:
  - A second florra request from the same artist no longer disappears into the first. Each request is its own item on every line.
  - An under-18 flag now covers the creator's address as well as the handle, from outreach and the fan page tracker. A later import or a different handle can't get an email through.
  - A Messages send that times out stays open for a check instead of inviting a second send. A Sendblue retry gets a fresh key, so a lost send can't come back marked sent.
  - No web call follows a redirect, so a login or key never reaches another address.
  - Agents no longer see creator emails, sources or your budget in the queue. Outreach drafts can't name money in any currency or percent, and drafts an artist or creator sees can't carry AI wording.
  - @accounting cuts bank numbers from every field, subjects included, holds more payee-change wordings, flags amounts it can't read for sure, makes codes random, ignores its own notes and keeps formulas out of the ledger. A typo answer changes nothing.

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
