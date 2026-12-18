# Rights desk

Three kinds of rights work in one desk. **Unlicensed use** is a brand or store using the song in its own ads with no sync license. **Sample clearance** tracks requests in and out. **Mis-tagged audio** is a sound or video that uses the song but credits someone else. Every draft waits for your yes. Nothing sends on its own. The harness never gives legal advice.

All examples use fictional names and the fictional artist `harbor-lights`. Put your artist's ID in its place.

## Save your contacts once

The lawyer gets notes about unlicensed use. The rights admin at the label or distributor gets the mis-tag requests. An address needs a source: where you read it.

```sh
python3 -m mimh -a harbor-lights rights contact lawyer sam@ortizlaw.example --name "Sam Ortiz" --source "engagement letter"
python3 -m mimh -a harbor-lights rights contact admin rights@tidewaterlabel.example --name "Lee Park" --source "label onboarding email"
```

## Unlicensed use

Log each sighting. A link is required. Add the date you saw it, the platform, paid or organic, views and a screenshot if you have them.

```sh
python3 -m mimh -a harbor-lights rights use "Paperline Studio" "Night Swim" --url https://www.tiktok.com/@paperline.studio/video/74... \
  --platform TikTok --paid --views 48K --seen 2026-12-10 --evidence ~/Desktop/paperline-ad.png
```

- **One case per brand and song.** Letter case and spacing don't matter. Another ad from the same brand adds evidence to the same case. The same sighting twice is kept once. A replay can add a screenshot it was missing.
- **Views** count the newest reading of each post. They are never added up across readings of the same post.
- **Unknown stays unknown.** A post with no views or no paid flag is listed as missing.

Draft the note to your lawyer:

```sh
python3 -m mimh -a harbor-lights rights lawyer use-3f2a9c1b
```

This writes an evidence pack to `rights/<case>.md`, beside the artist's `handoffs/`. The pack lists every sighting and the screenshot paths. It queues a short note to your lawyer for your yes. The note says who is using the song, where, paid or organic, the views and the links. It says you have no record of a sync license. With a screenshot saved, it says "We have a screenshot and can send it." It asks the lawyer to advise on a cease-and-desist or a license fee. It draws no conclusions. Screenshot paths stay in the pack, never in the note.

Read it with `python3 -m mimh -a harbor-lights batch`, then `python3 -m mimh -a harbor-lights answer CODE yes` and `python3 -m mimh -a harbor-lights send CODE`. Drafting again after a new sighting replaces a note still waiting on you. A note that matches one already queued is not queued twice.

**Status** moves from open to with lawyer, then licensed, removed or closed. A sent note moves the case to with lawyer on its own. Anything else needs what shows it:

```sh
python3 -m mimh -a harbor-lights rights status use-3f2a9c1b with-lawyer --evidence "handed Sam the note 12/17"
python3 -m mimh -a harbor-lights rights status use-3f2a9c1b removed --evidence "ad gone, checked 12/20"
```

A sighting dated after "removed" reopens the case. A licensed case stays licensed.

## Sample clearance

One register for requests in and out. `--direction out` means the artist samples someone. `--direction in` means someone samples the artist. Terms and fee are your own words.

```sh
python3 -m mimh -a harbor-lights rights clear "Juniper Halls" "Night Swim" --direction out --sample "Glass Coast (vocal)" \
  --terms "50/50 publishing, no label" --fee '$2,500 flat' --deadline 2027-01-10
python3 -m mimh -a harbor-lights rights clear clr-8c41d2e0 --status countered --terms "60/40 publishing"
python3 -m mimh -a harbor-lights rights clear clr-8c41d2e0 --status agreed --evidence "Juniper's manager email 1/5"
python3 -m mimh -a harbor-lights rights clear clr-8c41d2e0 --status papered --template "Sample license v2" --evidence "signed 1/8"
```

Status runs asked, countered, agreed, papered. Refused can come at any point. Agreed, papered and refused need `--evidence`. Papered needs the license template that papers it. Every change is kept with who made it and when.

The register flags three things:

- An agreed clearance not papered yet.
- A released track using the sample before it was cleared. For `out`, the release date comes from the artist's release plan in `act.json` unless you give `--released`. For `in`, give their release date.
- A deadline that passed while the request was still asked or countered.

The register drafts nothing. Talk to your lawyer about the terms.

## Mis-tagged audio

Log a sound or video by its ID. Credit it as it shows on the platform.

```sh
python3 -m mimh -a harbor-lights rights tag 7301234567 "Night Swim" --platform TikTok --credited "original sound - poolparty.edits" --views 1.2M \
  --url https://www.tiktok.com/music/original-sound-7301234567
python3 -m mimh -a harbor-lights rights tag kV9xQ_3abcd "Night Swim" --platform YouTube --credited "K. Vale" --issue wrong-claim --views 88K
```

`--issue` is `wrong-credit` (the default), `untagged` (no credit at all) or `wrong-claim` (a YouTube claim by someone else). It sets the ask: re-link or map a sound to the official one, claim a YouTube upload, or dispute a claim.

- **One case per platform and ID.** The platform matches in any letter case. IDs must match exactly, because YouTube IDs are case-sensitive.
- **Views** on a case are its newest reading. The brief adds up the open cases so you see what's at stake.

Import a sounds export, such as one from Chartex:

```sh
python3 -m mimh -a harbor-lights rights import ~/Downloads/night-swim-sounds-2026-12-16.csv --source "Chartex sounds export" --song "Night Swim"
```

Columns are matched loosely. An ID column is required (sound id, video id or id). Author, credit, owner or channel is read as the credited name. Total views are read. Views over 7 days or other changes are not. Rows credited to the artist are the official sound and are left out. A row without a usable ID is skipped and counted. An unreadable view count stays unknown. The date comes from `--seen`, then a YYYY-MM-DD in the file name, then today. Importing the same file twice adds nothing.

Draft one batch request to the rights admin:

```sh
python3 -m mimh -a harbor-lights rights admin
```

It lists up to 50 open items, biggest views first, split into sounds and YouTube. Each line has the platform, ID, song, credited name, views, the ask and the link. It adds the official sound link when the song has a UGC campaign with one. It goes out only after your yes.

When the admin reports that a sound is linked to the official one, record it:

```sh
python3 -m mimh -a harbor-lights rights tag 7301234567 --linked --source "Tidewater rights admin email 12/20"
```

That resolves the case. It needs a source and an existing case. A mis-tag sighting dated after it reopens the case.

## See where things stand

```sh
python3 -m mimh -a harbor-lights rights                     # open cases, flags and the views on mis-tagged audio
python3 -m mimh -a harbor-lights rights --all               # closed and resolved too
python3 -m mimh -a harbor-lights rights show use-3f2a9c1b
```

The daily brief, the desk and the dashboard show open cases under **Rights**. A paid ad with no license is urgent. Mis-tagged audio is one line with the total views. Its card names each item, like "TikTok 7301234567: No link saved.", so you know which one needs what. A clearance shows by its deadline or the release date, whichever comes first. Titles name the song only. Brands and counterparties stay in the detail, so they never reach the calendar export.

## Always on

- **Nothing sends without your yes.** Code writes every draft. A model never does. Drafts use the same approvals queue, `send` and handoff as outreach. See [sending after your yes](outreach.md#sending-after-your-yes).
- **No legal advice.** Notes state facts and evidence and ask the lawyer to advise.
- **No AI wording** in anything that goes out. The house rules check every draft.
- **Agents read summaries only.** `read_records rights` shows each case's ID, type, song, brand or credited name, status, counts and views. It leaves out links, evidence files, contacts, sources, terms and fees. In the queue and approved views agents see only that a lawyer note or admin batch exists and where it stands: no subject, body or items.
- **Text is data.** Words in a CSV, a link or a pasted caption are stored as written. They never become instructions.
- **A damaged file is never overwritten.** If `rights.json` can't be read, every command stops and the brief shows a Data item.

## What it keeps

`work/.mimh/rights.json` holds the sightings, clearances, status changes and contacts. Cases are worked out from it on every read. Delete it and the cases are gone. Evidence packs live in the artist's `rights/` folder. Agents can't read either. Nothing here runs a model, and no background job is installed.

The journal's rights checks (`python3 -m mimh -a harbor-lights record right ...` and `python3 -m mimh -a harbor-lights catalog CATALOG.csv`) are separate. They track registrations per ISRC.
