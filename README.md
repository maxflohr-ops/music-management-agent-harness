# Music Management Agent Harness

The Florra manager desk · 0.3.3rc2 · MIT

This release candidate keeps the original Python package name `music-industry-management-harness` and the `mimh` command. The earlier 0.2.0 release is still available separately.

**Start the day with the one decision that matters most across your roster.**

Florra gives artist and creator managers a private desk, a linked Obsidian vault and an optional agent team. Follow a deadline back to the call, deal, ticket count or payment that put it on your list. Keep the decision and the evidence together when the week changes.

[Try the fictional roster](docs/demo/roster.html) · [Manager guide](docs/manager-guide.md) · [Vault guide](docs/vault.md) · [Agent evals](docs/agents.md) · [Model routes](docs/models.md) · [Research](docs/research.md)

![Florra daily brief with a footwear deal conflict, open tasks and a cash outlook for three fictional profiles](docs/desk.png)

## New in 0.3.3rc2

- **Your fans, in house.** Keep your own opted-in fan list. A show in their city, a presale, a merch drop or a tour signal drafts one campaign. You approve it once. Each fan's own AI agent gets it, or email if they have none. [Fans](docs/fans.md).
- **Will this room sell out?** The [tour desk](docs/tour.md) puts RSVPs and sign-ups next to capacity, and checks Bandsintown against your show records.
- **What do I bill?** The [money desk](docs/money.md) drafts invoices, tracks what you fronted against what the payer approved, and lists 1099 payees for your CPA.
- **Who's using the song?** The [rights desk](docs/rights.md) logs unlicensed use, tracks sample clearances, and batches mis-tagged sounds for your label's rights admin.
- **New coworker?** From the project folder, `python3 -m mimh doctor` checks the computer. `python3 -m mimh setup --plan` shows every change, `python3 -m mimh setup` makes them, and `python3 -m mimh demo` builds a made-up roster to try. [Setup](docs/setup.md).
- **Hand research over, and prove it arrived intact.** `python3 -m mimh research pack` writes a pack of Research Brain notes, with their sources, dates and access, and one card into a relay folder that you share yourself. Nothing is sent. The receiver checks every note's fingerprint. [Research handoff](docs/research-handoff.md).
- **What's waiting?** `python3 -m mimh control` shows approvals with the command that answers each, tasks, relay handoffs and blockers across the roster. `python3 -m mimh eval` checks the house rules offline in about a second. [Control room](docs/control.md) · [How the suite fits](docs/suite.md).
- **Merch sales from Shopify.** `python3 -m mimh -a PROFILE shopify connect`, or Connect Shopify on the Money page of the local editor, asks for your store and its Admin API token, checks them with Shopify and keeps the token in the Mac's Keychain. [Connect Shopify](docs/sources.md#connect-shopify).

## Earlier: 0.3.2rc1

**Artists text Florra. You text back yes.** Florra makes the change and replies. [Pick a line](docs/imessage.md#pick-a-line): your own Mac, Florra's own Apple ID, Sendblue, or an Android phone with Florra's SIM.

- **Tag `@accounting`** in a text, an email or a call, and your yes puts it on the [ledger](docs/accounting.md).
- **Get the song into clips.** [UGC outreach](docs/outreach.md) drafts one email per creator, and Bounty Clipping bounties list with your rate and purse.
- **Watch the fans.** [Soundcharts and the fan page tracker](docs/sources.md) are back.
- **11 built-in skills** for the agents, checked with `mimh skills check`. [Model routes](docs/models.md) price each job.

Nothing sends until you say yes. Every sender is off until you turn it on. Earlier work: [follow a case through the desk](docs/workflows.md).

## Try it in two minutes

Download and unpack the project. Open **docs/demo/roster.html** in your browser. The bundled demo works offline with no account, model or credentials. On macOS you can also double-click **Open Demo.command**. Code hosting sites may show the HTML source until you open the downloaded file.

1. **Compare deals.** June Park has competing footwear offers. Check exactly when and where they might overlap.
2. **Open Live shows → Review pace.** Harbor Lights has sold 104 tickets in Chicago. Inspect the reports behind the estimate and change the ticket scenario without changing a sale. In the editor you can also reconcile conflicting reports and keep the original evidence.
3. **Open Rights.** Find the USD 74.39 statement variance and its two matching lines. EUR reconciles separately.
4. **Open Vault → Open review.** Follow Harbor Lights to its release meeting and a decision with a transcript line reference.

All names, terms, amounts and contact details in the demo are fictional. The downloaded HTML is a dated snapshot. The editor saves changes after review.

## One vault for the team

Use **Open folder as vault** in Obsidian and select [docs/demo/Vault](docs/demo/Vault). Start at [Readme](docs/demo/Vault/Readme.md) and follow **Manager review**. The seven content folders, settings and linked categories follow [Kepano’s public vault](https://github.com/kepano/kepano-obsidian). The templates and 29 Bases cover artists, creators, people, agreements, shows, rights, meetings and money.

Your own writing stays in Markdown. The desk can index the titles of notes you explicitly capture there. It excludes those note bodies and your annotations from the generated HTML. A change to a note cannot mark an invoice paid or approve a post.

## Start a private roster

The core runs on Python 3.9+ on macOS and Linux with the system time zone database. Run the commands below in the unpacked project folder. The core uses the Python standard library. To try a working copy of the fictional data, run `python3 examples/demo.py` and open the printed roster path.

For the **local editor**, install the optional browser dependency once. The install downloads software. Using the editor needs no account, server or model key. The second line updates pip inside the new environment, because the pip 21.2 that ships with macOS cannot do an editable install from `pyproject.toml` and asks for `setup.py`.

```sh
python3 -m venv .venv
.venv/bin/python3 -m pip install --upgrade pip
.venv/bin/python3 -m pip install -e ".[browser]"
.venv/bin/python3 -m playwright install chromium
.venv/bin/python3 -m mimh desk --edit
```

Choose **Add profile** and enter the name and decision maker. New profiles made in this form start with external pulls disabled. Add your first task, then open **Vault**. Next time, use **Open Manager.command** on macOS or repeat the final command. To practice in a separate fictional roster, run `.venv/bin/python3 examples/demo.py --edit`.

For a **command-line workflow**, use the following from the project root. Substitute your own name and profile ID. This creates the configurable CLI template. Source pulls and model runs require separate actions.

```sh
python3 -m mimh act new riverside --name "Riverside" --decider "Alex" --type artist
python3 -m mimh -a riverside record task --name "Confirm mix delivery" --owner Alex --evidence "Production meeting 12"
python3 -m mimh desk
python3 -m mimh vault --check
```

Open `acts/roster.html` in a browser and `acts/Vault` in Obsidian. The data root is `acts/` under the current directory unless you set `MIMH_ACTS`. Keep it private and backed up. Never publish a real roster, vault, work folder or team dashboard.

## What the desk covers

| Manager question | Where to work |
| --- | --- |
| What needs me today? | Daily brief ranks conflicts, overdue work and deadlines. Filter by person, profile or area. |
| Can we take this deal? | Compare dates, category, territory, exclusivity, paid usage, AI and likeness requests, disclosure and deliverables. Flag terms for qualified review. |
| What is actually due? | Track invoices, partial payments, corrections, expenses and estimated commissions. Keep each currency separate. |
| Should we change the show plan? | Check advance tasks, count quality, sales pace, break-even and settlement. Get a single recommendation with dated evidence. |
| Is that post still muted? | Check [reported playback](docs/sources.md#review-a-reported-mute) against the exact post and release. A distributor’s strike check alone leaves playback unresolved. |
| Which campaigns are working? | Compare a measured outcome to the target, spend and deadline. Record what to repeat or stop. |
| Which fan pages post the music? | The [fan page tracker](docs/sources.md#track-fan-pages) ranks fan-run pages by median views and last post. Pages flagged under 18 stay off every list. |
| Where might money be missing? | Review splits, ISRCs, works, master rights and statement exceptions. Preserve adjustments and possible repeats for investigation. |
| What did we decide? | Search calls by line, assign follow-ups, browse the weekly review and inspect journal history. |
| Can the artist just text me? | In the [florra group chat](docs/imessage.md), they start a message with “florra”. You approve by texting yourself, then the harness updates their link and replies. |
| Can Florra have its own number? | [Florra's own line](docs/florra-line.md) runs the chat in a Florra account on your Mac, with its own Apple ID and number. It's free, with the same flow and your yes. [Sendblue](docs/sendblue.md) is the hosted option. |
| Can Florra text from an Android phone? | The [Android line](docs/android-line.md) puts Florra's SIM in an Android phone with a free gateway app. Artists text Florra one-to-one, and your yes comes by text. Groups aren't supported. |
| Who should clip the new single? | [UGC outreach](docs/outreach.md) drafts one email per creator in your format and asks for their rate. A Bounty Clipping bounty lists with your rate and purse. Both wait for your yes, and you pay on the site. |
| Can I just tag accounting? | Write [`@accounting`](docs/accounting.md) in a text, an email or on a call. You get a text with what it read, then your yes puts it on the ledger. It never pays anything. |
| Will this room sell out? | The [tour desk](docs/tour.md) puts RSVPs and sign-ups next to capacity and checks Bandsintown against your show records. |
| What do I bill, and who owes me back? | The [money desk](docs/money.md) drafts invoices, tracks fronted costs against what the payer approved, and lists 1099 payees. |
| Who's using the song without asking? | The [rights desk](docs/rights.md) covers unlicensed use, sample clearance and mis-tagged audio. |
| How do I reach my fans directly? | The [fans desk](docs/fans.md) keeps your own opted-in list and sends one approved campaign to each fan's AI agent, or by email. |
| What can the artist see? | Generate a separate, limited [artist update](docs/demo/harbor-lights/artist-update.html) and read it before sharing. |

## The agent team

**Reid** handles decisions and meeting actions. **Nova** prepares marketing copy. **Penny** reviews the catalog. **Ava** is the local approval queue. Rename the roles in each profile.

Run `python3 -m mimh -a riverside show-brief` for the chief of staff’s local ticket decision. It separates reported facts, missing inputs, conflicts and an estimate. Adding `--queue` files it for review. A decision to prepare copy leaves a second, pending draft. Only a separately approved draft can produce a local manual handoff. The only senders are the opt-in [florra group chat](docs/imessage.md) on a Mac, [Florra's own line](docs/florra-line.md), the [Sendblue line](docs/sendblue.md) and the [Android line](docs/android-line.md), each sending an approved reply to one listed chat, [`send`](docs/outreach.md), which sends an approved email draft or lists an approved Bounty Clipping bounty, and [`fans send`](docs/fans.md), which sends one approved campaign to opted-in fans. Each is off until you turn it on.

Other agent runs are opt-in and can transmit artist context to a model provider and incur costs. Read [the agent guide](docs/agents.md), [source setup](docs/sources.md) and [privacy boundaries](SECURITY.md) first. No background jobs are installed.

## Project

[Current progress](PROGRESS.md) · [0.2.0 checks](CHECKPOINT.md) · [Contributing and tests](CONTRIBUTING.md) · [Changes and migration](CHANGELOG.md) · [Decisions](DECISIONS.md) · [MIT license](LICENSE)

Built by [Florra](https://florra.net/agents). The vault structure credits [Steph Ango](https://stephango.com/vault). The accompanying MIT notice is included in every generated vault.
