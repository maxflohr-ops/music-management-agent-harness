# A private edition for one artist

The artist portal is a dated, standalone HTML file. The recipient can read it on a phone, jump to a section or print it. It runs offline without a login, a tracking pixel or a connection to the manager desk. Anyone with the file can read it. Keep it private.

## Prepare an edition

1. In the local editor select one artist and add a **Portal item**. Choose **Decision** for a question, **Upcoming** for a calendar date, **Progress** for an update or **Opportunity** for a possibility. Only use dates and wording the artist can see.
2. Enter the title and message. Add a date for an upcoming event. For a decision, the optional date is the requested reply date. Set the last day to include the item, cite the private source and save as **draft**.
3. Read the saved draft. Check the artist, dates, facts and permission to include the exact wording. Change visibility to **visible** and enter a distinct review reference. The journal requires a separately saved draft. If the copy needs a correction, save a new draft and review again.
4. Preview the edition and generate the local file. Open `portal.html` in that artist’s folder and review the entire result before giving a copy to anyone. Keep the manager desk, vault and profile folder private.

A visible item authorizes inclusion only in a local file. It cannot send a message, accept a deal, mark a decision answered or approve an agent draft. Replies go through the artist’s usual private channel.

## Inspect proposed wording

The manager’s **Draft preview** shows current drafts alongside cleared items for one artist. A persistent warning and a label on each draft distinguish it from the artist file. Drafts without an expiry can appear here for review. Expired items and past events are omitted. Keep this preview private, including screenshots. Opening it leaves the journal and artist edition unchanged.

## Try the command line with fictional data

Use an isolated practice roster with an existing `harbor-lights` profile. The following example creates a draft with a two-week lifetime. Use a new ID for a second exercise.

```sh
last_day=$(python3 -c 'from datetime import date,timedelta; print(date.today()+timedelta(days=14))')
python3 -m mimh -a harbor-lights record bulletin --id cover \
  --section decision --name "Choose the cover" \
  --message "Which image feels closer to the song, the harbor photo or the studio portrait?" \
  --expires "$last_day" --evidence "Artwork meeting 14"
python3 -m mimh -a harbor-lights history cover
```

After checking the text and securing a separate review, record the result. The preview prints the artist-facing fields without writing an HTML file.

```sh
python3 -m mimh -a harbor-lights record bulletin --update cover \
  --stage visible --evidence "Artwork copy review 15"
python3 -m mimh -a harbor-lights portal --preview
python3 -m mimh -a harbor-lights portal
```

To withdraw the item, return it to draft and regenerate the edition.

```sh
python3 -m mimh -a harbor-lights record bulletin --update cover \
  --stage draft --evidence "Cover choice received 16"
python3 -m mimh -a harbor-lights portal
```

## What crosses the boundary

The file includes the artist display name, build date, section, title, message and optional date. It omits journal IDs, source references, expiry dates, private notes, other artists and unreviewed content. The renderer escapes text and includes no user-controlled hyperlinks. Check the wording itself for private details. The software cannot determine whether a sentence is appropriate to share.

A fresh build uses the profile’s local day. Items stay eligible through their expiry date. Past events drop out of Upcoming, and unanswered decisions can remain visible until expiry. Changing the artist name invalidates the prior clearance. Return the item to draft and review it under the current profile. The check assumes a trusted local operator.

**Rebuild after changes.** Expiry, withdrawal and corrections affect the next edition. They cannot recall earlier files. The generator replaces its own `portal.html` and refuses linked paths or an unrelated file at that location.
