# Implementation decisions

The harness continues the Python 3.9+ project and keeps its command-line interface, pytest and optional Playwright. The core uses the standard library. The npm verification alias is only a convenience. The desk runs locally without remote resources, a hosted service or an external account.

Use fictional data for the demo, build reports from local records and keep the artist-facing report on an explicit allowlist. Keep the private roster outside agent workspaces. Never conflate estimates, submitted materials, signed deals, invoices and actual receipts. Require evidence references when someone records a decision. People check the underlying documents.

Research and prioritization are documented in docs/research.md.

Management entries are versioned snapshots in the Python standard library's SQLite, in each artist's root outside work/. A single immediate transaction validates each batch. The book also reads 0.1 money entries without rewriting them. Decimal amounts have explicit currency scales. No conversion, assumed commission, receivable created from a proposal, or recognition of payment without a reference. The default 30-day view is a dated due schedule. Any missing rate stays unknown.

The manager desk has a private snapshot and an optional editor. The editor uses Playwright's existing Python bindings and Chromium in an offline context. There is no web server. Static files cannot silently change the journal. A downloaded changes file is tied to the roster slug and expected revision and must be reviewed before a local commit. SQLite offers transactions for the new record types. Legacy file-based operations still require a single local operator. Users evaluate the evidence and permissions themselves.

Royalty statements are independent reports, never inferred per-stream payouts. The supplied CSV examples show a staged repeat and adjustment. A saved summary includes hashes, currency totals, rollups and a limited sample. Input files remain with the operator. The CLI retains web tools as an explicit option. Scheduled jobs are never installed. The scripts each run one pass and do not start a model without --with-agents. A global shop credential requires a matching shop hostname.

The request for Kepano’s structure follows the public template and the author's description. Keep the seven content folders and built-in settings, use plural category links, and keep cross-artist navigation in a single manager-only vault. Each private roster has an opaque identity to prevent accidental merges. The per-artist option is a separate private workspace. Never treat editing a note as a financial entry or approval. Source excerpts require a specific opt-in and revalidation.

The chief of staff can file one ticket decision using the same evidence selector as the local show brief. A queued review ends that agent run. The manager's explicit choice can prepare one draft. It cannot approve the draft. A second human answer applies to that exact text, channel or address. The optional handoff writes a separate local file. No transport is included. The operator must control filesystem access. General decisions now wait for explicit model resumption.

Show estimates use the last two dates, a maximum seven-day count age and a maximum fourteen-day interval. These are conservative defaults for this project. Missing sources, conflicting amendments and unexplained returns stop the recommendation from using the forecast. The original raw calculation remains available for analyst scenarios.

Ticket confirmations are immutable events in the existing journal. Each is bound to the artist, show, date and exact set of promoter reports. Managers can select one sourced value without overwriting any original. A new report reopens that day. Report references in the decision card use local IDs. The text of the private proof stays out of the card and the manual handoff.

The editor starts new profiles with only local imports enabled. Internal exports cannot reuse reserved artist update paths or be placed inside another profile within the roster. Package only the reviewed source and fictional demo. Use Unix ZIP metadata throughout so macOS tools retain the Unicode names used by linked notes. The standalone starter includes empty content folders and the core plugin settings.
