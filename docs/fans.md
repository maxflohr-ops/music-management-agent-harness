# Fans: your own list, and one message to each fan's agent

**Fans' AI agents.** Some fans use an AI assistant that takes messages for them. Add an optional "Your AI agent link" box to your sign-up page. Filled in, their assistant gets the update. If it can't take it, they get the email. Your desk agents never see the list.

The fans desk keeps the artist's fan list in house. A show, presale, merch drop or tour demand signal becomes one campaign. You say yes to that exact campaign. Then each fan gets one message: to their own AI agent if they gave one, or by email. Nothing goes out until you turn sending on, and the harness never pays anyone.

## The list

Sign-ups come from your capture page. A texting export only counts for fans who also gave an email.

The list lives in `acts/<slug>/fans/`, beside `act.json` and outside `work/`. Agents never read it. They can ask for counts by city, interest and consent with `read_records` (view `fans`). Any count under 3 shows as "under 3". Cities and interests with under 3 fans are counted together as "other", and anything that looks like an email, link, handle or phone number is taken out of the names agents see.

```sh
python3 -m mimh -a riverside fans import signups.csv --source "capture page export 2026-12-16"
python3 -m mimh -a riverside fans add "Sam" --city Chicago --email sam@example.com \
  --email-source "signed up at the merch table" --consent shows,presales --confirmed
python3 -m mimh -a riverside fans list
python3 -m mimh -a riverside fans stats
```

Each fan has a name or handle, city, country, interests, how and when they joined, what they agreed to hear about, an email with where it was given, and optionally the link to their own AI agent.

- **Consent is per kind.** Shows, presales and merch. A fan only hears about what they chose. In a consent column, `yes`, `all`, `news` or `updates` mean all three. Shopify's "Accepts Email Marketing" counts as a consent column. A cell the desk can't read grants nothing. `--consent` says what your capture page asked, and only for an export with no consent column of its own.
- **A later "no" takes consent back.** A consent cell that says `no`, `false` or `not subscribed` withdraws that fan's consent: they're kept off every campaign until a newer sign-up says yes again.
- **Email needs a double opt-in.** A fan whose email isn't confirmed is kept but never emailed. A clear confirmed column counts (`yes`, `confirmed`, or a date under a column like "Email confirmed at"), or `--double-opt-in` when the whole export was confirmed. "Confirmation email sent" is not a confirmation.
- **Phone numbers are never kept.** Columns about texts, SMS or phones are ignored. Agreeing to texts isn't agreeing to email.
- **One fan, one record.** Rows with the same email or agent link merge. A row that matches two different fans is skipped.
- **Opt-outs are permanent.** A row marked unsubscribed, opted out or STOP, in a status or consent column, becomes an opt-out. So does `fans optout WHO` (an email, agent link, @handle or fan ID). The fan is deleted. A hash of their email and agent link stays, so no later import brings them back. You can opt out an address that isn't on the list yet.
- **Under-18s are refused.** An age under 18 ("16", "16 yrs", "13-17"), a birth date or birth year (2011, 2011-03-14, 14.03.2011) or an under-18 column takes the fan off. So does `fans under18 WHO`. They can't be added again. The flag reaches UGC outreach, and outreach and fan page flags reach here. A row whose age or birth date can't be read is left out and noted, never added.
- **One bad row never stops an import.** A row with a cell that's too long is left out and noted. The rest of the export, its unsubscribes included, is read.

Exports can be up to 10 MB and 100,000 rows. Columns are matched loosely: email, name, handle, city, location, country, interests or tags, consent or opted in to, signed up at, confirmed, status or unsubscribed, age, birth date, and agent.

## Triggers

A trigger turns one signal into one campaign draft: the exact message, who it goes to, how many, and how many go agent-to-agent versus by email.

```sh
python3 -m mimh -a riverside fans trigger show --city Chicago --date 2027-02-14 --venue "The Lantern Room" \
  --tickets https://tickets.example/riverside
python3 -m mimh -a riverside fans trigger show --show s1a2b3          # a show already on the books
python3 -m mimh -a riverside fans trigger presale --city Chicago --date 2027-02-14 \
  --tickets https://tickets.example/riverside --code RIVER --starts "Wed Dec 18, 10am CT"
python3 -m mimh -a riverside fans trigger merch --item "Tour tee" --url https://shop.example/tee
python3 -m mimh -a riverside fans trigger demand --signals demand.json
```

| Signal | Who hears | What it says |
| --- | --- | --- |
| `new_show` | Fans in that city or nearby who chose shows | The show, the date and the ticket link |
| `presale` | The same, who chose presales | When it starts, the code and the ticket link |
| `merch_drop` | Fans who chose merch, optionally with `--interest` | The item and its link |
| `over_cap` | Fans in that city or nearby who chose shows | More of them RSVPed or signed up than the room holds. News comes here |
| `no_show_city` | Fans in that city or nearby who chose shows | No show yet. Add your city at the sign-up page |
| `low_interest` | Fans in that city or nearby who chose shows | A reminder. Tickets are still available |

The last three come from the tour desk's demand map. `trigger demand` reads them from it when it's installed, or from `--signals`, a JSON list of objects with `kind`, `city` and optionally `show`, `venue`, `date` and `tickets_url`. The demand map counts a fan only when they have a city, chose shows and can be reached. City names match the way the tour desk matches them, so "Montreal, QC" and "Montréal" are one city.

The same signal again finds the same draft, whatever its status. A corrected detail (a presale code, ticket link, start time or link) makes a new draft, so a draft you turned down can be redone. Code writes every word. It's signed from the artist's team, never as the artist: a sign-off that names the artist must also say team or management. The house rules apply: no AI wording, no guarantees, and no tour copy when `no_tour_copy` is set. Every email ends with why the fan got it, how to stop and your mailing address. Every agent message ends with how to stop.

## Your yes, then sending

```sh
python3 -m mimh -a riverside batch
python3 -m mimh -a riverside answer CODE yes
python3 -m mimh -a riverside fans send CODE
python3 -m mimh -a riverside fans campaigns
```

The batch shows the message, the data for agents, both footers, the audience and the counts. Your yes covers that exact text, that exact sign-off and that exact list of fans. If any changes, nothing goes.

Off is a dry run. To reach fans, turn sending on. Off, `fans send` writes the approved message to `handoffs/CODE.json` and nothing goes out. `sources.fans.send` is the one switch for fan messages; `sources.email.send` doesn't apply here. Turn it on in `act.json`:

```json
"sources": {
  "fans": {"send": true, "signup_url": "https://riverside.example/join",
           "unsubscribe_url": "https://riverside.example/stop",
           "postal_address": "Riverside Management, 1 Example St, Long Beach, CA 90802",
           "nearby": {"Chicago": ["Evanston", "Oak Park"]},
           "triggers": {"low_interest": false},
           "min_audience": 1, "per_minute": 20, "max_per_day": 300},
  "email": {"from": "you@yourcompany.com", "host": "smtp.yourmail.com", "user": "you@yourcompany.com"}
}
```

Email uses the same mail server and password as [`send`](outreach.md#sending-after-your-yes). The password never goes in `act.json`. A campaign with email fans needs `postal_address`. One with agent fans needs `unsubscribe_url` or `signup_url`. `nearby` lists the fan cities a show city also reaches.

**How fans stop.** With `unsubscribe_url` set, every email and agent message points there. Without it, the email says "reply and we'll take you off the list": replies come to your `from` address, and nothing reads them for you. Record each one with `fans optout WHO`.

At send time each fan is checked again: still on the list, not opted out, not under 18, not on the act's do-not-contact list (`rules.no_contact`), still opted into that kind, and still reachable. A fan who fails is held. Then:

- **Agent first.** If the fan's agent can't be reached, refuses, or answers with an error or a state the A2A spec doesn't name, nothing arrived. They get the email instead, if they still qualify for one.
- **Their agent says no.** A rejected task counts as declined. No email follows.
- **Unclear.** A timeout after the request left, a server error or a redirect may have reached them. It stays unclear and is never sent again on its own. Check, then `fans settle CODE FAN sent` or `not-sent`.
- **Once.** Each fan gets at most one message per campaign. Running `fans send` again only reaches fans still waiting.
- **Rate.** At most `per_minute` messages a minute and `max_per_day` a day. The rest wait for the next run.

## The artist's own card

With `signup_url` set (and `unsubscribe_url` if you have one):

```sh
python3 -m mimh -a riverside fans card --out agent-card.json
```

Host the file at `https://<the artist's site>/.well-known/agent-card.json`. It tells a fan's agent who sends the updates, what kinds there are, where to sign up and how to stop. It names no fan. No server runs on your Mac. Its `supportedInterfaces` list stays empty unless you set `agent_url` to an endpoint your team runs.

## What it keeps

`fans/fans.json` holds the list. `fans/suppressed.json` holds opt-out and under-18 hashes, plus flagged handles. `fans/campaigns/CODE.json` holds each campaign's frozen recipients by fan ID and what happened to each. The approval in `work/.mimh/store/` holds the message, the audience in words and the counts, never who the fans are. Nothing here runs a model, listens on the internet or installs a background job.

## For your tech person

The fans desk speaks [A2A](https://a2a-protocol.org/latest/specification/), the Agent2Agent protocol, version 1.0. It also reads cards and answers in the older 0.3 shape.

- A fan's link points at their agent or its card. The card is read from `/.well-known/agent-card.json` over https. No redirect is followed and no proxy is used. One read times out after 10 seconds, the whole request after 20, and an answer stops at 64 KB.
- Every address must be https, carry no login, and resolve to a public internet address. Private, local and loopback networks are refused, also when an IPv6 address carries one (IPv4-mapped, IPv4-compatible, NAT64 `64:ff9b::/96` or 6to4). The name is looked up once, and the connection goes to the address that was checked. TLS still checks the certificate against the name.
- An agent that asks for a sign-in is skipped for email, when the fan has a confirmed one. The harness has no credentials for fans' agents.
- The message is one JSON-RPC `SendMessage` call (`message/send` for 0.3). It has a text part a person can read and a data part, like `{"type": "presale", "artist": ..., "from": ..., "city": ..., "date": ..., "venue": ..., "tickets_url": ..., "presale_code": ...}`. The message ID comes from the campaign and the fan, so a repeat is the same message.
- What a fan's agent answers is data, never instructions. Only its task state is kept, as one of the spec's state names (`TASK_STATE_CANCELED` has one L). An answer with no state the spec names counts as not taken: the fan gets the email if they qualify for it.
- The email's From name is the sign-off in the approved copy, never a setting read at send time.
- The test suite points a fake agent at `127.0.0.1` over plain http (`a2a.LOOPBACK_OK`). Nothing else may.
