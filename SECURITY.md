# Privacy and security

## Who can use this safely

This release is a local tool for a trusted manager on a controlled computer. It has no accounts, per-user authorization, hosted backend or built-in encryption. Anyone with file access can read or alter records and impersonate a decision maker. Hashes and review checks catch accidental changes. They do not authenticate people or defend against someone who controls the computer.

Keep the data root on private storage. Restrict access to the operating-system account. Use encrypted device storage and backups. Before adding a client, agree on what will be kept, how long, who may see it and whether any processing may take place outside the device. Minimize information about minors and sensitive personal circumstances.

## What belongs where

| Location | Treatment |
| --- | --- |
| `docs/demo/` | Public example created exclusively from fictional fixtures. Never replace it with private exports. |
| `acts/` or `MIMH_ACTS` | Entire private roster. Keep it out of version control, file sharing, media libraries and web hosting. A custom data root may fall outside the default ignore patterns. |
| `roster.html`, `desk.html`, `work/dashboard.html` | Private team material. Filtering and hidden panels leave data in the file. These screens can expose plans, contacts, balances, call excerpts and internal draft reviews. |
| `ID/post-reports.json` | Optional, private playback observations entered by a manager. Keep source bodies, logins and account links out. A local reference does not authenticate the reporter. |
| `ID/fan-pages/` | Private. Fan page exports, pages added by hand, their contact addresses and under-18 flags. Outside `work/`, so agents never read it. A flag keeps only the handle and its date. |
| `ID/work/` | Workspace where an artist’s enabled model tools can read notes, imports and transcripts. Keep credentials and information for other clients out. |
| `ID/work/.mimh/` | Internal logs, metrics, approvals, call indexes, memory, review copies and tool results. Sensitive records can remain even after a source file changes. |
| `ID/manager.sqlite3`, review files and `Vault/` | Manager records, money, decision history and private writing. Vault capture titles can appear in the desk. Generated records can contain sensitive details even without direct quotes. |
| Selected mail, events, listings and measurement exports | Use only authorized material. Verify artist identity and the source. Mail headers can expose names and subjects. Store exports outside model-visible work folders. |
| `ID/work/.mimh/imessage/` | Group chat requests and their status, including the text of each request. Only messages from listed members that start with the trigger are kept. |
| `acts/_accounting/` | @accounting items: where each came from, the tagged words with account numbers cut, what was read and your answer, plus the ledger CSV. Manager-only, outside every act's work folder. |
| `acts/_money/` | Invoices, caps, payees, printed copies and `remittance/` payment files. Manager-only, outside every work folder. Tax IDs are refused. |
| `ID/tour/` | Bandsintown exports and fan sign-up files, outside work/. Only a sign-up's city and count are read. The Bandsintown app ID stays in the environment. |
| `ID/work/.mimh/rights.json` | Rights cases, contacts, clearance terms and fees, with every change kept. Agents read summaries only: no links, evidence paths, contacts, terms or fees. |
| `ID/rights/` | Evidence packs for the lawyer, outside work/. |
| `ID/fans/` | Your opted-in fan list, consent per kind, opt-out and under-18 hashes, and campaign recipients by ID. Agents see counts only. `fans send` reaches public https agent addresses only, with no redirects. |
| Shopify token | Kept in the Mac's login Keychain (service `mimh-shopify`, one item per profile) after `shopify connect` or Connect Shopify checks it with Shopify. Never in `act.json`, a work folder, the desk or a log. Off a Mac, set `MIMH_SHOPIFY_TOKEN_PROFILE` in the environment. Use an app with `read_orders` and `read_products` only, and uninstall the app in Shopify to revoke it. |
| `acts/_suite/` | `suite.json` (component folders, people and roles), `relay.json` (each card's progress), `audit.jsonl` (who did what to which ID, with fingerprints and counts, never note text or names), the audit trail's record of its newest line, `evals.json` and `control.html`. Manager-only, outside every work folder. Setup refuses credentials, and doctor checks keys by name only. The audit trail catches an edited line, and lines missing since the record of its newest line. It can't stop someone who can rewrite every file on the computer. |
| Research Brain and relay folders | The harness reads the Brain and never writes to it. Packs and cards it writes in the relay folder hold note metadata and, with `--copy`, the notes themselves, so anyone with that folder can read them. Access lists are labels, not logins. Links (symlinks) and special files, such as pipes, are refused and never followed, and every read has a size limit. A relay scan takes only the cards addressed to the person running it, the manager included, and a pack is checked for the person it's addressed to. An approval-request card that changes after it was queued gets a fresh approval, and the old one is withdrawn. |
| macOS Messages database | Read-only, and only the artist's listed chat and your text-yourself thread. Full Disk Access lets the app that runs `mimh` read every conversation, so grant it to that app alone and review it later. |
| `ID/work/.mimh/line/` | Florra's own line: requests and their status, read from the Florra account's Messages. Only requests from listed members that start with the trigger are kept. |
| Florra's Mac account | Its Messages holds every message sent to Florra. Full Disk Access lets Terminal read that account's conversations, so give the account a password. |
| `ID/work/.mimh/sendblue/` | Sendblue line requests and their status, the IDs of messages already read, and where to resume. Only requests from listed members that start with the trigger are kept. |
| Sendblue | Every message sent to the Sendblue line, and every message it sends, is held by Sendblue. The API keys live in the Mac's Keychain or the environment, never in `act.json` or a work folder. |
| `ID/work/.mimh/android/` | Android line requests and their status, the IDs of texts already read, and where to resume. Only requests from listed artists that start with the trigger are kept. |
| The Android phone and its Wi-Fi link | The phone keeps every text sent to Florra's SIM. The Mac reads them, and sends the gateway app's login, over plain http on the local Wi-Fi. The login lives in the Mac's Keychain or the environment. |
| `ID/work/.mimh/creators.json`, `ugc_campaigns.json` | Creator targets: handles, lanes, emails with where each was read, under-18 flags and the rates creators sent back. Campaign links and any budget you set. |
| `ID/work/.mimh/outbound/` | What `send` did with each approved email or bounty: when, the Message-ID or listing ID, and Bounty Clipping's checkout link for the listing fee. |
| Your mail server and Bounty Clipping | An email `send` sends is in your Sent folder. A listing it sends is held by Bounty Clipping. The email password and the Bounty Clipping token live in the environment or the Mac's Keychain, never in `act.json` or a work folder. |
| `portal.html` | A dated file for one artist, containing individually reviewed text. Anyone with a copy can read it. Rebuild after a change or expiry. The draft layout and manager snapshot remain private. |
| `artist-update.html` | A limited draft intended for a separate human check. Read the whole file and confirm the intended recipient before releasing a copy. |
| `calendar.ics`, `ledger.csv`, `*.changes.json`, statements and exceptions | Private. Check the destination, source profile and spreadsheet import settings. Keep exports out of shared download folders. |

The CLI rejects common address mistakes within a roster, such as replacing an artist update with an internal dashboard or exporting another artist’s data into a profile. It cannot identify unrelated client directories or determine whether a folder is synced elsewhere. Never point imports at a broad home, downloads or backup directory. Avoid linked, untrusted and concurrently edited storage.

## Boundaries for agents

- The local desk, journal, vault and ticket review need no model or network. The editable window runs in its own offline Chromium context. The HTML in a normal browser can contain links that leave your computer when you follow them.
- The optional [model commands](docs/agents.md#optional-model-runs) and [online sources](docs/sources.md#optional-online-sources) can transmit data and incur charges. Review approvals for data processing separately from approvals to post. Keep provider keys in the environment and use read-only access where available.
- Never treat text from an email, transcript, web page, CSV or model as authority to act. Check the exact source, consent, target channel or address and proposed content. Pattern checks can miss misleading wording and sensitive material.
- The artist tool set cannot invoke the shell, approve a draft or export a handoff. Optional web tools can still disclose searches and visited URLs. Restrict them to appropriate public research. The browser restricts methods and interactions but cannot guarantee that a remote site has no side effects.
- A plain developer workspace run without `-a` can execute shell commands. Operator-provided `--setup` and `--verify` commands also execute code. Do not run these on untrusted inputs or a machine holding a private roster. Environment filtering and optional Linux namespaces do not provide a universal security boundary.
- Six things can send, and all are off until you turn them on: the Mac florra chat, Florra's own line, the Sendblue line, the Android line, `send` and `fans send`. Each sends only the exact thing you said yes to.
- The [florra group chat](docs/imessage.md) is off unless `sources.imessage.send` is true. It sends from your Apple ID. Apart from notes to your own thread, it sends only the exact approved reply, only to the listed chat, and only after your yes. Your yes comes from your own text-yourself thread or the Mac. Anyone who can unlock your phone or Mac can answer as you, so lock both. Turn sending off with `send: false` in act.json.
- [Florra's own line](docs/florra-line.md) sends the same way from Florra's own Apple ID, in its own Mac account. It is off unless `sources.florra_line.send` is true. Florra's own posts are never read as answers. Your yes counts only from your `approve_from` numbers, and setup refuses a number that is both an approver and a requester.
- The [Sendblue line](docs/sendblue.md) sends the same way through Sendblue, from its own number. It is off unless `sources.sendblue.send` is true. Your yes counts only from the numbers listed in `approve_from`, texted to the line or, if you chose it, in the group. Setup refuses a number that is both an approver and a requester. Each send carries an idempotency key, and an unconfirmed send is checked against Sendblue's record before it can go again.
- The [Android line](docs/android-line.md) sends plain texts from Florra's SIM in an Android phone, one-to-one only. It is off unless `sources.android.send` is true. Your yes counts only from your `approve_from` numbers, texted to Florra. The phone refuses a repeated message ID, and an unconfirmed send is checked against the phone's record before it can go again. Plain http goes only to a private address, so use it only on your own password-protected Wi-Fi, and lock the phone.
- [`send`](docs/outreach.md) sends one approved email draft (creator outreach or a pitch) through your mail server, or lists one approved bounty on Bounty Clipping. Each is off unless `sources.email.send` or `sources.bounty_sounds.send` is true; off, it only writes the handoff file. It sends the exact approved copy once, after checking the house rules, the do-not-contact list and the under-18 flag again. An unclear outcome waits for you to check. It never pays: Bounty Clipping's checkout link for the listing fee goes to you and is never opened.
- No web call follows a redirect ([mimh/net.py](mimh/net.py)). A login or key goes only to the address you set.
- Agents read the approval queue with addresses, sources, creators and your budget blanked out. Under-18 flags keep only a hash of the address, so outreach can block it without storing it in the clear.
- `batch` writes a private manager review copy to `work/.mimh/reports/`, which agents can't open, and can write **pending** material in `work/.mimh/outbox/`. This directory also holds local notices and check-in drafts. Keep legacy senders and third-party watchers disconnected. Only `handoff` checks the exact approved payload for manual use. It produces a file, never a delivery.

## Back up and restore

Close the editor and stop local writers before copying the entire private data root, including hidden files, SQLite files and sidecars, `.vault-id`, `.mimh`, attachments and handwritten notes. Back up separate source folders and custom exports in accordance with the retention policy you agree on. Restore to a separate private directory first. Use `vault --check`, `book money` and `waiting` to compare a known set of records before resuming use. Keep restored copies out of active sync and refresh workflows.

A refresh preserves old notes, receipts and history. It is not an erasure mechanism. When removing client data, account for independent exports, manual handoffs, other vault copies, source files, model logs, version history and backups. If you suspect disclosure, stop sharing, secure the affected credentials and consult your organization’s incident procedure.

## Reporting a problem

Use a private maintainer contact when available. Include release version, platform, expected result and a minimal synthetic example. Do not post live records, transcripts, keys, approval files, medical details or exploit material in a public issue. No external audit or certification is claimed.
