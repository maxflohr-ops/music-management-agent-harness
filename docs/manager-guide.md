# A day at the manager desk

Use the [fictional desk](demo/roster.html) to explore. For a private workspace, follow the [setup instructions](../README.md#start-a-private-roster). The examples below use an isolated practice folder, local files and invented records. Run them in order from the project root, in one terminal. Choose a new empty practice folder if you have already run this exercise.

## Morning review

Start with the decision at the top of **Daily brief**. Read the reason, deadline and source. Open the row to see the underlying record. Use **Filter** to review work by owner or area. Choose **All** for undated work and future plans. On a phone, the menu at top left switches areas and people. Filtering a roster is a convenience. The entire team file still holds all its profiles.

```sh
export MIMH_ACTS="$PWD/private-roster/practice"
python3 -m mimh act new harbor-lights --name "Harbor Lights" --decider "Dana" --type group
python3 -m mimh -a harbor-lights record task --id mix --name "Confirm mix delivery" --owner Dana --due 2026-10-14 --priority high --evidence "Production meeting 12"
python3 -m mimh brief --days 7 --owner Dana
python3 -m mimh -a harbor-lights record task --update mix --stage done --evidence "Mix receipt 14" --by Dana
python3 -m mimh -a harbor-lights history mix
```

**In the editor** select Add record, choose the profile and type, then review the values and save. A source can be a document number, a dated call or a receipt reference. Keep bank details and personal identifiers out of these fields. The journal records the operator, previous values and evidence. A person still has to check the source.

**At the command line**, `record` writes immediately unless you add `--preview`. An explicit `--id` identifies a new entry. Use `--update ID` for an existing editable record. Omitted fields keep their old values. Use `record KIND --help` to see required fields.

**In a static HTML file**, Download change saves a private proposal when the form supports it. Review it with `python3 -m mimh -a harbor-lights apply path/to/file.changes.json`. Repeat with `--commit` only after checking the profile and changes. A changed revision or replay requires reloading the current desk. A file produced by the bundled sample belongs to the sample it came from. Use `python3 examples/demo.py --edit` in the browser environment for a writable practice run.

## Assess an offer

Enter the partner, category, geography, dates and the next decision before discussing economics. Use the same category for competing offers. Open **Deals** to compare the precise overlap. In the bundled sample June Park has two footwear opportunities that may conflict in the US. The dates and category are enough to surface a question. Read the actual agreements for carve-outs and scope.

```sh
python3 -m mimh -a harbor-lights record deal --id coast --name "Coast sessions" --partner "Example Footwear" --stage offered --owner Dana --next "Review usage with artist" --due 2026-10-15 --category Footwear --territory US,CA --start 2026-11-01 --end 2026-12-31 --exclusive yes --fee 5000 --currency USD --evidence "Offer 7, section 2"
python3 -m mimh -a harbor-lights record deal --update coast --ai requested --usage "Organic social and proposed paid cutdowns" --notice 2026-12-01 --evidence "Revised offer 9"
python3 -m mimh -a harbor-lights book deals
```

Record consent scope, likeness, voice, paid use, expiration, renewal, manager interests and any exceptions separately. Attach each deliverable to a deal, with its owner, due date, sponsor status and disclosure review. Closing a deadline requires evidence of the decision. The software cannot interpret contracts, confirm consent or determine compliance.

## Collect what is owed

An offer creates no receivable. Enter the actual obligation and log cleared payments separately. A USD 3,000 invoice less a USD 1,200 receipt leaves USD 1,800 open. The optional example rate and exclusion are illustrative. Match the terms of the signed arrangement.

```sh
python3 -m mimh -a harbor-lights record invoice --id hall --entry "Fall settlement" --counterparty "Demo Hall" --amount 3000 --currency USD --owner Dana --reference H-41 --rate 15 --excluded 200 --due 2026-10-10 --evidence "Settlement 41"
python3 -m mimh -a harbor-lights record receipt --id partial --invoice hall --amount 1200 --reference DEMO-17 --date 2026-10-12 --evidence "Receipt 17"
python3 -m mimh -a harbor-lights book money
python3 -m mimh -a harbor-lights book cash
python3 -m mimh -a harbor-lights record reversal --receipt partial --date 2026-10-13 --reason "Wrong payment reference" --evidence "Correction 18" --preview
```

Receipt and reversal history is retained. To fix a wrong receipt, review a reversal, record it and enter the corrected receipt with its own unique reference. The example only previews the reversal. The cash view separates late balances from future receipts and committed expenses. Review each currency separately. This is operational planning. Reconcile to statements with the business manager before settling commissions.

## Check the catalog and statement

The sample [catalog](../examples/catalog.csv) and [statement](../examples/royalties.csv) belong to Harbor Lights. Use UTF-8 files with consistent column headings. A supplied artist column must match the selected profile name or ID on every row. Without that column, you are responsible for verifying that the file belongs to one profile.

```sh
python3 -m mimh metacheck examples/catalog.csv
python3 -m mimh -a harbor-lights catalog examples/catalog.csv --checks splits,mlc,master --owner Dana --due 2026-11-10
python3 -m mimh -a harbor-lights catalog examples/catalog.csv --checks splits,mlc,master --owner Dana --due 2026-11-10 --commit
python3 -m mimh -a harbor-lights royalties examples/royalties.csv --catalog examples/catalog.csv --control USD=244.21 --control EUR=25
```

- Catalog import creates pending checks. Repeating the import skips existing recording and check pairs. Record the source, scope and date of the actual result in **Rights**.
- Use **Rights → Check file** in the editor or the royalties command. Compare the statement totals to independently supplied control totals. Keep original fractions and adjustments. Review matching lines 4 and 5 before considering a correction. The report totals USD 318.60 against USD 244.21. The EUR 25 total matches.
- `--save` stores a summary and up to 40 example exceptions. `--exceptions PATH.csv` writes all flagged rows to a private file even in preview mode. Saving a review does not file a claim, remove lines or change a cash balance.

## Run the week

**Live shows.** Add shows with `show add CITY YYYY-MM-DD --cap N`. Use the returned show ID for `show count ID SOLD --date YYYY-MM-DD --source "Report reference"`. Record the announcement step only when confirmed. Add a Show budget with a specific target, costs, net ticket price and payout terms. Move the slider to compare possible ticket scenarios. Review pace separates the latest reported sales from the forecast. If reports disagree, use **Compare reports** to check the original figures and record which one you confirmed. Unresolved figures stay out of the estimate. Follow the [agent guide](agents.md) for a worked example. After the date, record actual settlement and review invoice, merch and payment evidence separately.

**Campaigns.** Choose one measurable outcome and a baseline, target and date. Log cumulative results and spend. Review the cost per gain alongside the hypothesis and record what to repeat or stop. A change in one channel alone cannot establish attribution.

**Meetings and releases.** Review open actions, resolve ambiguous dates with the owner, and check the release and tour timelines in the profile’s Artist file. The [source guide](sources.md) covers local imports. Keep context and personal reflections in the [weekly review](vault.md#what-to-open-each-week).

## Review before sharing

```sh
python3 -m mimh -a harbor-lights ledger
python3 -m mimh calendar --days 90
python3 -m mimh -a harbor-lights artist-update --note "The mix has arrived."
python3 -m mimh dashboard
python3 -m mimh vault --check
unset MIMH_ACTS
```

The practice files remain under `private-roster/practice/` after this shell returns to the default roster. The calendar is an all-day snapshot. It can expose artist names and dates and creates no invitations. Treat `ledger.csv`, `roster.html`, `work/dashboard.html`, change files and the whole vault as internal. Look through the separate `harbor-lights/artist-update.html` before sharing it. It includes only a limited set of dated metrics and your explicit note. Add `--releases` only for cleared dates and titles.

See [privacy and backups](../SECURITY.md) before working with real data.
