# Follow up on promises and opportunities

Use one artist’s authorized exports at a time. The manager’s journal stores reviewed work, including contact details and notes. Keep the exports outside `work/`, public demos and shared folders. The commands below read local files. They never connect to an account, approve copy, submit an application or send mail.

## Review selected mail and opportunities

For a fictional profile named Harbor Lights, run these commands from the project root.

```sh
python3 -m mimh -a harbor-lights scout inquiry.eml --opportunity
python3 -m mimh -a harbor-lights scout leads.csv
```

A new email normally opens a commitment. Use `--opportunity` for a pitch. Check the subject, sender and source date in the original mail. The subject must identify exactly this artist within the roster. The importer uses message headers and hashed message IDs. A reply needs a matching original thread. If a subject is ambiguous, references are missing or the thread has changed, review it manually. A matched name cannot authenticate the sender.

A local opportunity list can look like this. Use real observation dates when adapting the fictional example. Keep a stable thread ID for each prospect.

```csv
artist,ref,thread,at,name,partner,channel,fit,contact,deadline,signal,notes
harbor-lights,listing1,show19,2026-12-12T14:00:00Z,Opening slot,Echo Room,live,Local audience,Venue booker,2026-12-20,opportunity,
harbor-lights,update2,show19,2026-12-13T14:00:00Z,,,,,,,conflict,Another opener announced
```

Review the exact proposed changes and warnings before saving. Repeat the command with `--commit` and the full digest printed in the preview. A changed file, journal revision or local day needs a fresh preview. Identical references collapse. Conflicting copies require review. The importer flags repeat opportunities by normalized partner and name, so distinguish annual editions or separate dates in their names.

```sh
python3 -m mimh -a harbor-lights scout leads.csv --commit DIGEST
python3 -m mimh -a harbor-lights brief
```

A conflicting report brings the record forward even when the source is available. Check the listing and contact before clearing the conflict. A qualified lead needs a contact route and a reason it fits the artist. Record a pitch as contacted only after an actual outreach event. Record the outcome for a won, passed or lost lead. Winning a lead creates no deal, invoice or payment. A brand or sync lead is compared with the artist’s active exclusive deals. Record its product category and use territory codes such as `US` in **Market**. A matching category and market shows **exclusive hold**, and a blank category while a hold covers that market shows **category unknown**. Either one blocks qualification, outreach and a win until the manager marks **Exclusive hold check** cleared with new evidence, such as the partner’s written waiver. The holding partner’s own leads and cancelled or passed holds are not flagged.

## Track a commitment from a structured export

Save a private file called `team.json`. This example records a request to a distributor. Replace the sample dates with dates from the source. Omit message bodies, logins and sensitive links.

```json
{
  "format": "mimh-inbox-1",
  "artist": "harbor-lights",
  "source": "team",
  "checked_at": "2026-12-14T17:00:00Z",
  "availability": "current",
  "events": [
    {
      "artist": "harbor-lights", "thread": "support19", "ref": "m1",
      "kind": "email", "at": "2026-12-12T13:00:00Z",
      "name": "Verify the audio on the release post", "partner": "Distributor",
      "waiting": true, "due": "2026-12-17"
    },
    {
      "artist": "harbor-lights", "thread": "support19", "ref": "m2",
      "kind": "reply", "at": "2026-12-14T15:00:00Z",
      "notes": "The distributor reports no strikes. Check playback."
    }
  ]
}
```

```sh
python3 -m mimh -a harbor-lights inbox team.json --partial
python3 -m mimh -a harbor-lights inbox team.json --partial --commit DIGEST
python3 -m mimh -a harbor-lights brief --json
```

Each thread becomes one journal record. An open item needs an owner and a next check. Defaults are the artist’s decision maker and the local review day. Replies return work to the brief. Verify the result independently before entering proof. A commitment and any separate muted-post review have independent evidence requirements.

To group related promises, use the same optional `case_name` on their opening events or `--case-name` on a commitment record. Capitalization and extra spaces do not split a case. Each artist has separate cases. The summary counts open, verified and total commitments and points to the earliest open review. Cancelled items remain in the total. Keep individual owners, dates and proof on each commitment. Link the same artist’s existing opportunity ID with `opportunity` or `--opportunity` when applicable. Closing an item leaves its linked opportunity unchanged.

```sh
python3 -m mimh -a harbor-lights record commitment --update ID --stage verified \
  --date 2026-12-14 --proof "Playback check P9" --evidence "Artist confirmed playback P9"
python3 -m mimh -a harbor-lights history ID
```

### Source and event rules

- Use ISO timestamps with a time zone for `at` and `checked_at`. Use `YYYY-MM-DD` for an artist-local date. An observation must be no later than the source check. Future observations are rejected.
- Each `source`, `thread` and `ref` is a short alias of up to 64 letters, digits, hyphens or underscores, starting with a letter or digit. Use a unique event reference within each source. Preserve original references when replaying data.
- Open a commitment with `email`, `meeting` or `deal`. Open a lead with `opportunity`. Include `name` and `partner`. Optional fields are `owner`, `due`, `notes` and `deal` (an existing deal ID). A commitment can include the boolean `waiting`. Leads can include `fit`, `contact`, `deadline` and `channel`. Supported channels are brand, sync, live, press, playlist, collab and other.
- For a live opportunity, include `market`, `show_date` or `rating` if known. Ratings are `unassessed`, `maybe` and `strong`. Leave unknown dates blank. A past show needs a date check or closure before qualification.
- Use `reply` or `conflict` for a later event, with a new reference and optional notes. A source cannot verify a commitment or close a lead. A conflict stays visible until a manager reviews it.
- Use `--partial` for a subset. A full JSON import represents a source-wide availability check for that artist. Set `availability` to `unavailable` with an empty `events` array for a failed check. A later full `current` check restores source availability. Records remain in the journal even if the file disappears. Current sources age to stale after seven local days without a new check.
- Keep exports under 5 MB and at most 1,000 observations. Review original sources before acting. The digest protects against accidental changes and does not authenticate anyone.
