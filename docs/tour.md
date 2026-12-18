# The tour desk

Two checks for a run of shows. The **demand map** puts interest in each city next to the room. The **Bandsintown check** compares each listing with your show record and gives you a fix list. Both read files you save. The harness never writes to Bandsintown and never fetches a ticket site.

The tour desk uses the shows you already keep with `show add`. It adds a few details to those same records.

## Add the tour details

```sh
python3 -m mimh -a harbor-lights show add London 2027-03-20 --venue "The Lantern Room" --cap 150 \
  --tickets https://www.ticketmaster.co.uk/harbor-lights-london-20-03-2027/event/1F00ABC
python3 -m mimh -a harbor-lights tour set SHOW_ID --start 19:30 --tz Europe/London \
  --presale "2027-03-04 10:00" --onsale "2027-03-06 10:00"
```

- `--start` is the show time on the ticket page, in the venue's local time.
- `--tz` is the venue's time zone, like `Europe/London` or `America/Chicago`. Abbreviations like BST are refused, because they don't say which rules apply.
- `--presale` and `--onsale` are the times sales open, in the venue's local time.
- `--brief-presale "2027-03-04 10:00 Europe/London"` is what your marketing brief says. Set it on several shows at once by listing their IDs.
- `--sold-out "promoter email 3/4"` marks the show sold out, with where it says so. `--not-sold-out` clears it. A show whose latest count reaches capacity also counts as sold out.
- `--bit-id 123456` pins the show's Bandsintown event ID.

An empty value clears a field, like `--start ""`. The show's counts and steps are kept.

## Save what you have

Put files in `tour/` beside `act.json`, outside `work/`, so agents never read them. A YYYY-MM-DD date in a file name is the day it describes. Otherwise it's the day you saved it.

| Folder | What goes in it |
| --- | --- |
| `tour/bandsintown/` | Your Bandsintown listings, as JSON or CSV. Add an RSVP column if you have the counts. The newest file is used. |
| `tour/signups/` | Fan sign-ups by city, one CSV per source, like `capture-2027-03-01.csv` and `texting-2027-03-02.csv`. |

A Bandsintown CSV export is read by its column names, matched loosely:

| Column | What it holds |
| --- | --- |
| Date | The show date, YYYY-MM-DD (or one Date time column) |
| Time | The start time on the listing |
| Venue | The venue name |
| City | The city |
| Ticket link | The ticket link on the listing |
| RSVPs | The RSVP count, if you have it |
| Event ID | Bandsintown's event ID |

Date and City are required. On-sale, presale, time zone, sold out and country columns are read too when they're there.

A sign-up file needs a city column. A count column is added up. Otherwise each row is one sign-up. Only the city and count are read. Emails, phone numbers and names in the file are never kept or shown.

The demand map has two more sources. The [fan list](fans.md) counts opted-in fans per city, as its own source called "fan list", dated today. Listener cities come from your last Spotify for Artists import, if there is one.

## Read the demand map

```sh
python3 -m mimh -a harbor-lights tour map
```

Each upcoming show lists RSVPs, sign-ups per source (the fan list is one of them) and Spotify listeners, each with its source and date. Anything missing stays unknown, never zero. Ticket sales come last.

Three signals can appear. They are prompts to check, not predictions.

- **Could sell out in presale.** RSVPs or one source's sign-ups are at or above the room's capacity. Consider a bigger room or a second date. On a sold-out show it suggests a second date.
- **Low interest close to the date.** Within 14 days of the show, the best figure is under a tenth of the room. Check the local push.
- **Demand with no show.** A city with 25 or more sign-ups from one source, or a top-10 Spotify listener city, and no show booked. Use it when you route the next run.

Sign-ups from different sources aren't added together, because one fan can be on both lists. The fan list is kept apart from the sign-up files for the same reason. The thresholds are house settings, not industry benchmarks.

## Check Bandsintown

```sh
python3 -m mimh -a harbor-lights tour check
```

Each upcoming show gets a list. A **fix** is a mismatch to correct in Bandsintown for Artists or in your brief. A **check** is something the harness can't confirm, like a show with no start time on record.

- **Date and start time.** Bandsintown at 8:00 PM and the show record at 7:30 PM is a fix. Correct whichever is wrong.
- **Time zone.** A listing with the right clock time in the wrong zone is a fix. A time with no zone is read as local.
- **Venue and city.** A different name is a fix.
- **Ticket link.** A listing with no link is a fix from two days before sales open. Bandsintown takes only a link that goes straight to the purchase page. Short links, link pages, Live Nation landing and artist pages, artist or venue pages, search pages and home or tour pages are flagged. The link is never opened.
- **Presale times.** Your brief's time is shown in the venue's local time and compared with the show record. A brief that says 10:00 London time for a city that opens at 18:00 local is a fix. Bandsintown's on-sale and presale times are compared too.
- **Sold out.** A show the record says is sold out, with a listing that isn't marked sold out, is a fix.
- **Duplicates.** Two listings for one show split RSVPs and links. Keep one.
- **A new event ID.** Each check notes the event IDs it saw. A deleted and recreated listing gets a new ID, so its RSVPs start over and old links go nowhere. The fix stays until you pin the new ID with `tour set SHOW_ID --bit-id NEW_ID`.

A listing with no show on the books is a check. Add the show or delete the listing. Apply every fix yourself in Bandsintown.

## Read listings from Bandsintown's API

This is optional and read only. Use your own Bandsintown app ID, and only if Bandsintown has given you access.

```sh
export BANDSINTOWN_APP_ID=your-app-id
python3 -m mimh -a harbor-lights tour fetch
```

Add the artist name as Bandsintown has it to `act.json`:

```json
"sources": {"bandsintown": {"artist": "Harbor Lights"}}
```

The app ID stays in the environment. `tour fetch` refuses to run with an ID in `act.json`. It reads upcoming events from `rest.bandsintown.com`, never follows a redirect, saves them as `tour/bandsintown/api-DATE.json` without the ID, then runs the check. Bandsintown puts your app ID on the event and ticket links it sends back. It comes off every link before anything is checked, saved or printed. The public API has no RSVP counts, so the map keeps using the newest file that has them, with that file's date.

## In the brief and dashboard

The daily brief shows each signal, one Bandsintown line per show with fixes, and the cities with demand but no show. It asks for a fresh export when the newest listings are more than seven days old. The dashboard's Tour tab has the demand map, the fix list and the routing cities, above ticket sales.

Text in these files is data. Nothing in a listing or sign-up file can approve, send or change anything.
