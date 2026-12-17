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
| `ID/work/` | Workspace where an artist’s enabled model tools can read notes, imports and transcripts. Keep credentials and information for other clients out. |
| `ID/work/.mimh/` | Internal logs, metrics, approvals, call indexes, memory, review copies and tool results. Sensitive records can remain even after a source file changes. |
| `ID/manager.sqlite3`, review files and `Vault/` | Manager records, money, decision history and private writing. Vault capture titles can appear in the desk. Generated records can contain sensitive details even without direct quotes. |
| Selected mail, events, listings and measurement exports | Use only authorized material. Verify artist identity and the source. Mail headers can expose names and subjects. Store exports outside model-visible work folders. |
| `ID/work/.mimh/imessage/` | Group chat requests and their status, including the text of each request. Only messages from listed members that start with the trigger are kept. |
| `acts/_accounting/` | @accounting items: where each came from, the tagged words with account numbers cut, what was read and your answer, plus the ledger CSV. Manager-only, outside every act's work folder. |
| macOS Messages database | Read-only, and only the artist's listed chat and your text-yourself thread. Full Disk Access lets the app that runs `mimh` read every conversation, so grant it to that app alone and review it later. |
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
- The [florra group chat](docs/imessage.md) is the only part that can send. It is off unless `sources.imessage.send` is true. It sends from your Apple ID. Apart from notes to your own thread, it sends only the exact approved reply, only to the listed chat, and only after your yes. Your yes comes from your own text-yourself thread or the Mac. Anyone who can unlock your phone or Mac can answer as you, so lock both. Turn sending off with `send: false` in act.json.
- `batch` can write a private manager review copy containing **pending** material in `work/.mimh/outbox/`. This directory also holds local notices and check-in drafts. Keep legacy senders and third-party watchers disconnected. Only `handoff` checks the exact approved payload for manual use. It produces a file, never a delivery.

## Back up and restore

Close the editor and stop local writers before copying the entire private data root, including hidden files, SQLite files and sidecars, `.vault-id`, `.mimh`, attachments and handwritten notes. Back up separate source folders and custom exports in accordance with the retention policy you agree on. Restore to a separate private directory first. Use `vault --check`, `book money` and `waiting` to compare a known set of records before resuming use. Keep restored copies out of active sync and refresh workflows.

A refresh preserves old notes, receipts and history. It is not an erasure mechanism. When removing client data, account for independent exports, manual handoffs, other vault copies, source files, model logs, version history and backups. If you suspect disclosure, stop sharing, secure the affected credentials and consult your organization’s incident procedure.

## Reporting a problem

Use a private maintainer contact when available. Include release version, platform, expected result and a minimal synthetic example. Do not post live records, transcripts, keys, approval files, medical details or exploit material in a public issue. No external audit or certification is claimed.
