# Evidence and imports

Use a separate folder for each profile. Inside the chosen data root the settings live at `ID/act.json`. The artist’s model-visible workspace is `ID/work/`. Keep tokens, legal files and unrelated client material out of it. Only connect sources you have the authority to use. For a practical guide to the signals and limitations, see [the research](research.md).

## Bring a meeting into a profile

Put a transcript under `acts/riverside/work/imports/calls/` for a profile named `riverside`. Supported extensions are `.txt`, `.md`, `.vtt`, `.srt` and `.json`. For plain text, a date in the filename is preferable to a file modification date. A meeting JSON can look like this.

```json
{
  "title": "Riverside planning",
  "start": "2026-10-12T10:30:00-07:00",
  "attendees": ["Alex", "Sam"],
  "transcript": "Sam: I will send the final stems to Alex by Friday.\nAlex: Let us check the mix after delivery.",
  "summary": "Check the stems and listen to the mix."
}
```

```sh
python3 -m mimh -a riverside calls scan
python3 -m mimh -a riverside calls list
python3 -m mimh -a riverside calls search "final stems"
python3 -m mimh -a riverside actions
```

A scan copies the normalized text and indexes it. It leaves the original in place. Repeating a scan of unchanged content and metadata skips the import. It does not run a model. The private vault references calls. See [the vault guide](vault.md) for the separate handling of excerpts.

For a dedicated export directory, set `sources.calls.folder` to its path. Treat that whole directory as belonging to this artist. For a shared folder, give each artist distinctive phrases in `sources.calls.match`, for example `["Riverside", "Sam Example"]`, then use `python3 -m mimh calls scan --folder "/path/to/meetings"`. `MIMH_CALLS_DIR` sets the shared directory for future scans. Matching checks normalized phrases against the title, filename, attendees and first 4,000 transcript characters. The scanner compares the entire roster even during a single-artist scan. Multiple matches are held. No match is reported as unrouted. Inspect both lists locally. Keep the shared folder separate from the roster, vault and backups.

The optional `calls scan --thread` starts a cloud run for each newly imported meeting. Use `thread PATH` on a selected exported transcript when you want to process a previous import. Check permission before transmitting any call. Thread entries must point to a matching passage from one normalized line. A matching quote supports what was said. It cannot establish that an interpretation or commitment is correct. Relative dates such as Friday require confirmation. Use `actions --confirm ID --due YYYY-MM-DD --owner Sam --evidence "Confirmation reference"` and later `actions --done ID --evidence "Delivery reference"` with the profile selected.

## Read local audience exports

Put Spotify for Artists exports under `work/imports/spotify/` and Apple Music for Artists exports under `work/imports/apple/`. Use a single artist per folder, UTF-8 CSV files, one header row and an unambiguous reporting period. Keep old overlapping exports outside the active folder.

```sh
python3 -m mimh -a riverside pull --only spotify_for_artists apple_music_for_artists --no-calls
python3 -m mimh dashboard
```

The reader identifies timelines from a date column, ranked tracks from names and geographic tables from city or country columns. A 28-day stream total needs 28 consecutive dated readings. Inspect the source period, skipped files and partial imports. Reimporting an old export does not create new observations.

For CSVs that contain `Artist slug`, the reader keeps only rows matching the current profile before building tables, totals or rankings. `Artist` and `Artist name` must match the display name, ignoring case. A collaborative credit may need manual review. The reader trusts folder assignment for unlabeled exports. Keep unfiltered roster files out of model-visible folders.

## Track fan pages

The fan page tracker follows pages fans run about the profile, like Chartex's Fan Pages tab. It ranks them by median views and last post. Followers alone mislead. A large page that stopped posting ranks below a small page that posted this week.

Keep its files in `acts/riverside/fan-pages/`, beside `act.json` and outside `work/`. Agents never read that folder. They see only the snapshot, which holds no email addresses. Add `"fan_pages": {"active_days": 30}` under `sources` to turn it on.

- Download the CSV from the artist's Fan Pages tab in Chartex and save it there. Columns are matched loosely. A handle column is required. Rows without a usable handle are skipped and counted. A median column is read as median views even when its name says 7d, and a column about views is never read as the 7-day follower change.
- A “Creates By Fan Pages” export with a date column and a creates or videos column becomes fan-page videos per day. The 7-day total needs seven consecutive days. Overlapping exports that disagree leave that day unknown.
- “3 days ago” is read against the export date. Put the date in the file name as YYYY-MM-DD. Otherwise the file's modification date is used. An old export goes stale after seven days like any other source.

```sh
python3 -m mimh -a riverside fanpages
python3 -m mimh -a riverside fanpages add @riverside.edits --platform TikTok --email edits@fans.example --source "TikTok bio link"
python3 -m mimh -a riverside fanpages under18 @riverside.kid
python3 -m mimh -a riverside pull --only fan_pages --no-calls
```

A page with no post in `active_days` is inactive. A page with no readable last post stays unknown. Each page's numbers come whole from its newest reading. An older export never fills a blank in a newer one. A page that gained at least 1,000 followers, and at least 5 percent, in 7 days raises an alert to investigate. Growth alone cannot show why.

An email needs `--source`, the place you read it. `under18` takes the handle off every list on every platform, deletes its contact (in `pages.json`, and its email and contact cells in the CSV exports in `fan-pages/`) and rebuilds the snapshot at once. Only a hash of each address is kept with the flag, so UGC outreach refuses the handle and the address under any other handle. Rebuild the dashboard and desk to clear older copies. The flag lives in `fan-pages/pages.json`. If that file is damaged the tracker stops rather than risk showing a flagged page. The tracker never creates, runs or messages a page.

## Review a reported mute

This development feature uses a local file of structured observations. The [offline regression](../tests/test_post_mute.py) creates the fictional example below in a fresh temporary profile. Run it with `python3 -m pytest -q tests/test_post_mute.py::test_cross_source_post_mute`. [View the mobile review](../qa/screens/mobile-mute.png).

For a manual review, keep an array in `post-reports.json` beside the profile’s `act.json`, outside `work/`. Use a short alias for each source and an opaque reference unique within it. Keep the underlying mail, URLs and names private. Every entry needs the exact profile slug and an observation time with a time zone. Identifiers use letters, digits, hyphens and underscores, start with a letter or digit and are at most 64 characters.

```json
[
  {"artist":"quilt-comet","at":"2026-02-18T13:05:00Z","source":"support","ref":"m1","kind":"distributor","thread":"T-19","strikes":0,"requested":"release_id"},
  {"artist":"quilt-comet","at":"2026-02-18T13:10:00Z","source":"support","ref":"m2","kind":"playback","by":"artist","thread":"T-19","platform":"Clipweft","post":"CW-901","release_id":"QC-318","audio":"muted"},
  {"artist":"quilt-comet","at":"2026-02-18T13:12:00Z","source":"second-inbox","ref":"m1","kind":"signup","status":"sent"},
  {"artist":"quilt-comet","at":"2026-02-18T13:17:00Z","source":"schedule","ref":"ev7","kind":"meeting","response":"accepted"}
]
```

The manager brief matches the distributor by inbox and thread. Its strike count describes the distributor’s system only. The signup and meeting appear as separate context for the profile. Neither establishes conversion or a signed agreement. The harness reads these observations as supplied. It cannot access inboxes, authenticate senders, interpret raw mail or check playback.

For the optional comparison, the regression sets `sources.spotify_for_artists.csv_dir` to `.mimh/roster` and puts a normalized `week.csv` under `work/.mimh/roster/`, hidden from agent file tools. Use columns `Artist slug,Release ID,Streams,Previous streams`. Only artist-scoped tables with an exact release match contribute numbers. The current importer displays up to 50 rows per table. A blank comparison stays unknown. The date shown for an undated table is the local import date.

```sh
python3 -m mimh -a quilt-comet pull --only spotify_for_artists apple_music_for_artists --no-calls
python3 -m mimh -a quilt-comet brief --json
python3 -m mimh -a quilt-comet desk
python3 -m mimh -a quilt-comet book mutes
```

Open **Review item** on the daily brief to see the sources. The empty Apple export folder in the regression yields a real `ok=false` snapshot. It appears as a missing source in the review and an independent Data reminder. This records a local import failure. The harness has no general availability field for inboxes or calendars.

Keep the original observations. To record a subsequent restoration, append a playback observation for the same artist, platform, post and release with a new reference (the platform name matches in any letter case; the post and release IDs must match exactly), a later time, `by` set to `artist` or `platform` and `audio` set to `audible`. Rebuild the desk. The open item leaves the queue and `book mutes` shows the resolution under the same ID. Identical replays collapse. Conflicting release IDs block closure. Conflicting copies of a reference raise a data warning. Removing the source file removes the derived view. This workflow creates no draft, approval, message or deal.

## Check a royalty statement

Use the [sample statement](../examples/royalties.csv), [catalog](../examples/catalog.csv) and [walkthrough](manager-guide.md#check-the-catalog-and-statement). The royalty reader accepts UTF-8 CSV or TSV, up to 25 MB and 150,000 rows. The separate catalog command accepts a CSV up to 5 MB.

| Standard field | Treatment |
| --- | --- |
| `title`, `isrc`, `period`, `store`, `earnings` | Required statement columns. A missing identifier on a line is an exception. |
| `currency` | Use a supported currency code. An explicit `Earnings (USD)` header can supply USD. |
| `artist` or `artist name` | Optional, checked on every row if supplied. A mismatch stops processing. |
| `territory`, `quantity` | Optional. Negative activity is retained for review. |
| Catalog | Use `title,isrc,writers,splits,artist` as in the example. The metadata check also understands ISWC. |

The current [column aliases](../mimh/royalties.py) include service, DSP, sales month and net earnings. The comparison keeps original fractional earnings until totals are calculated. It compares recording IDs and flags title differences, possible repeated rows and missing reference material. An absent play or identifier cannot establish a missing payment.

## Optional online sources

Only the configured API readers below need remote access. Supply credentials through the process environment. Store public identifiers and configuration under `sources` in the private profile. Editor-created profiles start with the two local CSV imports. Add any desired source object explicitly. Keep the CLI template’s unneeded sections disabled or remove them. Run a narrow check with `python3 -m mimh -a riverside pull --only youtube --no-calls` after configuring a source.

| Source | Configuration | Interpretation |
| --- | --- | --- |
| Chartex | `CHARTEX_APP_ID`, `CHARTEX_APP_TOKEN` and `chartex.spotify_artist_id`, `songs` with `spotify_track_id`, and `tiktok_sounds` with `id` | Look for a sustained change across creates, listeners, discovery and ticket or fan outcomes. A Shazam spike alone cannot distinguish a Reel, radio, television or a live room. |
| YouTube | `YOUTUBE_API_KEY` and `youtube.videos` with public video links, IDs or objects with `title` and `id` | The [public video resource](https://developers.google.com/youtube/v3/docs/videos/list) supplies counts. The harness computes observed change per hour. |
| Soundcharts | `SOUNDCHARTS_APP_ID`, `SOUNDCHARTS_API_KEY` and `soundcharts.artist_uuid`, with optional `platforms` and `days` (1 to 90) | Followers per platform and Spotify monthly listeners, each with its date. A missing count stays unknown. Likes and views never stand in for followers. |
| Shopify | `shopify.shop` as a bare `myshopify.com` shop domain, `days`, `api_version` and optional `preorder` with `match` and `pressing_min` | Current order value, current units and permitted ship-to cities. Compare with actual payouts separately. |

### Connect Shopify

Connect a profile's store by entering your Shopify info when the harness asks for it:

```sh
python3 -m mimh -a riverside shopify connect
```

It asks for the store address (the bare name, the `myshopify.com` address, or a link to the store's admin all work) and the Admin API access token. Typing the token stays hidden. In the local editor (`python3 -m mimh desk --edit`), open **Money** for the artist and choose **Connect Shopify** for the same two fields. Either way:

- The token comes from a Shopify app you make for the store: Settings → Apps → Develop apps → Create an app → Configure Admin API scopes with `read_orders` and `read_products` only → Install → API credentials.
- The harness checks the token with Shopify first, reading only the store's name. A token Shopify refuses, or one from a different store, saves nothing.
- The store address goes in `sources.shopify.shop` in the profile. The token goes in the Mac's Keychain (service `mimh-shopify`, one item per profile). It is never written to a file, printed or shown in the desk again.
- Off a Mac there is no Keychain: the store is saved and the harness names the variable to set, such as `MIMH_SHOPIFY_TOKEN_RIVERSIDE`. A variable set in the environment also overrides the Keychain.
- `python3 -m mimh -a riverside shopify status` says whether a token is found and where, never what it is. `shopify disconnect` removes it from the Keychain. To revoke the token itself, uninstall the app in Shopify.

The shared `SHOPIFY_ADMIN_TOKEN` is used only when `MIMH_SHOPIFY_SHOP` matches the profile's store, so one store's token never reaches another artist. A protected city field can be unavailable. Reports exceeding the order window or line-item limits need review. See the [Shopify Order reference](https://shopify.dev/docs/api/admin-graphql/latest/objects/Order).

Soundcharts reads two plots, audience and Spotify listening, from `customer.api.soundcharts.com`. It sends the `x-app-id` and `x-api-key` headers. Soundcharts now marks those keys as legacy and also offers short-lived access tokens, which the harness does not use. Radio, playlists and charts are not read. Find the artist UUID with Soundcharts' lookup by Spotify artist ID. Compare one pull with the Soundcharts app before relying on it.

YouTube deduplicates targets and requests up to 50 per batch. The first observation starts a baseline. Subsequent readings use a 30-minute to two-hour interval closest to one hour and a separate 24-hour interval within ten percent. A gap or downward correction can return to measuring. The default green threshold is 100 views per hour, adjustable in `green_per_hour`. Warming starts at one quarter of it. Green is a cue to check traffic sources and retention. It cannot predict virality.

## Run a single refresh

`bin/daily` processes profiles with `daily` enabled, checks calls, refreshes their sources, writes local review batches and rebuilds dashboards. `bin/hourly` checks enabled YouTube targets and rebuilds the dashboards. Both run once. Neither installs a schedule. Without `--with-agents` neither starts a model run. They can still call configured data providers. A full `pull` includes a call scan unless `--no-calls` is supplied.

Read individual source results. A completed refresh can contain a source marked unavailable. The signal list suppresses stale snapshots, including YouTube data older than two hours and other data older than seven days. For model-assisted reactions, review [the agent guide](agents.md) and [privacy boundaries](../SECURITY.md) first.
