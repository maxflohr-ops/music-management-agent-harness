# Find possible support slots

Use a local UTF-8 CSV of upcoming shows to look for a specific musical connection. This search reads your selected profile and the supplied listings only. A match gives you a reason to investigate. The venue must still confirm that a slot exists and that it accepts pitches.

## Try a fictional example

The [workflow demo](../examples/workflows.py) gives Harbor Lights a confirmed preference for acoustic sessions. Save this sample as `listings.csv` and adjust the show dates if needed.

```csv
profile,headliner,venue,market,show_date,support,tags,evidence,contact
harbor-lights,Nine Islands,Music Hall,Lakeside,2027-04-21,unknown,acoustic sessions|piano,Venue poster 21,studio@music.example
harbor-lights,Old Highway,Red Room,Lakeside,2027-05-09,filled,acoustic sessions,Venue poster 09,
```

From the project root, use a new practice directory for the first command. Skip that command if the fictional roster already exists.

```sh
python3 examples/workflows.py --out build/workflows
MIMH_ACTS=build/workflows python3 -m mimh -a harbor-lights discover listings.csv
```

The preview should show Nine Islands and the matching insight. Review the venue, date, evidence and contact. To save the proposed leads, repeat the preview command with `--commit DIGEST`, replacing `DIGEST` with the value printed in the preview. Changing the source or journal invalidates the preview. A saved lead starts unassessed. No pitch is prepared or sent.

## Prepare listings

Use one artist slug per file. Keep the header shown above. The `contact` column is optional. Add an optional `observed` column with the date on which you checked each listing. Both date fields use YYYY-MM-DD. Leave uncertain contact information blank. Use a dated source reference in `evidence`. The import accepts at most 1,000 listings and 5 MB.

- Use `open`, `unknown` or a blank value for support worth checking. The search sets aside named openers, filled slots, past dates, blocked contacts and conflicting copies of the same show. Observations over seven days old are skipped. Without an observation date, the record shows the import date and flags unknown freshness.
- Separate sound, format or reference tags with a pipe. Matching checks whole words or phrases of up to six words against profile focus and current, confirmed audience, creative or career insights. Generic terms such as “live” and “music” alone do not count. Wording that suggests a negative preference is skipped. Singular and plural forms of common formats such as ballads and sessions match. A text match can miss synonyms or misunderstand context.
- For a previously tracked show with the exact headliner, date, venue and city, a fresh dated report naming support proposes a conflict. Review it before saving. That change holds a qualified prospect for rechecking, preserves prior contact history and never counts as a lost booking. Other changes need a manager review.
