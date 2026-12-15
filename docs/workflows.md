# Work a case from the first question to the artist update

Use **Open Manager.command** on macOS or run `python3 -m mimh desk --edit` with the browser dependencies. Select one artist under **Roster**. Each change requires a source, a review and a local save. The desk is private even with a single profile selected. Keep the roster folder out of any public site or repository.

For an offline tour, [open the fictional roster](demo/roster.html), choose Harbor Lights and look at **Campaign lab**. The two cuts have different view totals. Which generated more saves per 1,000 views? In **Artist portal**, compare the manager’s draft layout with the [limited export](demo/harbor-lights/portal.html). A private draft is absent from the export.

To practice editing, use an unused folder in the project. No provider credentials are needed.

```sh
python3 examples/workflows.py --out build/practice --edit
MIMH_ACTS=build/practice python3 -m mimh -a harbor-lights book workflows
```

## Follow-through

Track a commitment in **Follow-through** or use **Track commitment** from a deal or an assigned call action. Give related commitments the same case name to review their dependencies together. An original call action or deal keeps its own history and status. The next check is the manager’s reminder. Use the **Waiting** filter when another person has the next move. A reply or conflict brings the item forward. Check the underlying result and record proof before marking it verified.

Choose **Import file** for a single exported email or a structured event feed. For repeat imports keep the same thread and use a new reference per event. Inspect the preview, including skipped items, and save locally. See [source formats and failure handling](followup.md). A missing export cannot establish that the work finished. These tools only learn about new events when you supply them.

## Opportunities

Use **Import file** for a known prospect list or a selected inquiry. For a local calendar of shows choose **Find matches**. Check the fit, contact restrictions, exclusive holds, availability and evidence before qualifying a lead. Link a commitment for additional work. Record the actual result and lesson on closing. The daily brief groups similar routine reminders. **All** and **Filter** restore individual rows.

See [show discovery](discovery.md) and [prospect CSV](followup.md). An opportunity may represent live support, a brand, sync, press, playlist or collaboration inquiry. The show matcher only considers local listings. No external account is monitored. No pitch is sent.

## Intelligence

Record an **Insight** with a topic, area, date, source and confidence. A hypothesis stays separate from confirmed artist direction. Set a review date when preferences or circumstances may change. Two different confirmed accounts of the same topic prompt a check. Resolve differences by archiving an account with evidence or using **New direction** to supersede it. Prior observations remain in History. Keep the topic and area consistent when correcting the same idea.

The artist view combines confirmed context, hypotheses, partner history, decisions from meeting threads and lessons from completed campaigns, experiments and opportunities. An opportunity can show matching current observations and confirmed boundaries. A term match is a prompt to read the sources. It grants no permission. Manager notes stay out of artist files and automatic model context.

```sh
MIMH_ACTS=build/practice python3 -m mimh -a harbor-lights intelligence --area creative
MIMH_ACTS=build/practice python3 -m mimh -a harbor-lights intelligence --search acoustic
```

## Campaign lab

Create an experiment with one primary outcome. **Import cuts or results** accepts a labelled Phone Lab queue or measured results CSV. A queue import starts in review. The lab compares rates only on suitable observations and reports gaps. Track-level streams cannot be allocated to individual cuts without supporting evidence. After review, close the experiment with a lesson. See the [lab guide](laboratory.md).

## Artist portal

Write the exact artist-facing text in **Add portal item**. **See draft layout** is a manager-only preview with a warning. Review wording and expiry before changing a saved draft to visible. **Review export** shows only cleared items. **Save artist file** writes one local `portal.html` in the artist’s own folder. Check that file before sharing. Expiry or withdrawal affects future builds. Anyone with a previous file can keep reading it. See [portal workflow](portal.md).

## Local boundaries

Source availability reflects the last supplied observation. Dates and stage changes depend on operator review. The offline editor never connects to a mailbox, booking service, phone, model or publishing account. There is no automatic refresh or delivery. Only run optional online commands with separate authorization. Back up the entire private roster before upgrading. Older versions cannot read journals with new record types.
