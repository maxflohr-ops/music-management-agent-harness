# Creator outreach and bounties

Two desks for getting a song into clips. **UGC outreach** emails creators who already post in the song's lane. **Bounties** list a clipping bounty for the sound on Bounty Clipping (bountysounds.com, formerly Bounty Sounds). Both wait for your yes. Both are off until you turn them on, and the harness never pays for anything.

## UGC creator outreach

Nova, the marketing agent, finds the creators. Code writes the email in your format, so it never drifts.

1. **Set the campaign.** One per song. `--budget` is optional. Leave it out and the email names no money at all.

   ```sh
   python3 -m mimh -a riverside ugc campaign "Night Swim" --window "Jun 6-10" \
     --sound https://www.tiktok.com/music/... --spotify https://open.spotify.com/track/... \
     --out Friday --hook "Summer at 2am." --budget '$150 per edit'
   ```

2. **Add creators.** Nova adds them in a marketing run with web tools: `python3 -m mimh -a riverside run "Find creators for Night Swim" --as marketing --web`. Add one yourself with `ugc add @handle --lane "pool-party edits" --median-views 88K --email ... --source "TikTok bio"`, or a creators CSV with `ugc import creators.csv --source "Modash export 12/16"`.
3. **Draft.** `ugc draft "Night Swim"` writes one email per creator, best median views first, up to ten. Creators with no published email go on a DM list for a person. Read them with `batch`.
4. **Answer.** `answer CODE yes` after reading the whole email, or `no`.
5. **Send.** `send CODE`. See [sending](#sending-after-your-yes).
6. **Log replies.** `ugc rate @handle 1=120 3=300 5=450 --age-ok --source "reply 12/18"`. `ugc list` shows where each creator stands.

The email says why them (their lane), the paid ask and the window, organic with no ads, `#ad`, their rate for 1, 3 and 5, an 18+ check, and the sound and Spotify links. It's signed with your first name.

### Always on

- **An address needs a source.** An email is stored only with where it was read, like a bio or a media kit. Nothing is guessed.
- **Creators name their rate.** The email asks for theirs. The only money in it is the budget you set on the campaign, in your words. An agent's draft that names money in any form is refused: a currency symbol or code beside a number (€150, 150 USD, 1,500 CAD), money words like dollars or bucks, or a percent.
- **Under-18s get nothing.** A creator flagged under 18 gets no email, and the flag can't be taken off. It covers the handle and the address: the same address under another handle, from a later import or an agent's draft, is refused too. A page flagged with `fanpages under18` counts the same. A flag added after your yes holds the email at send time.
- **No Spark Ads codes.** Any outreach that mentions Spark Ads or a Spark code is refused.
- **No AI wording.** An email or reply that says Claude, "as an AI", "AI assistant", "language model" or signs off as an AI agent is refused. It goes out in your name.
- **Agents see that a draft exists, not who it's for.** In `read_records`, the queue and approved views blank the address, the creator, where the address was found, your budget words and a bounty's contact email.
- **Never twice.** The same email to the same creator for the same song is drafted once.

## Bounties on Bounty Sounds

Agents can't draft a bounty. Nova can recommend one, and the rate and purse are yours.

```sh
python3 -m mimh -a riverside bounty draft "Night Swim" --per-1k 1 --purse 500 --deadline 2027-02-01 --contact you@yourcompany.com
python3 -m mimh -a riverside batch
python3 -m mimh -a riverside answer CODE yes
python3 -m mimh -a riverside send CODE
```

`--sound` takes the TikTok sound link. Leave it out to use the campaign's. The listing goes to Bounty Sounds' public listings API exactly as you read it in the batch. Featured placement is always none and the listing is public. The contact is `decider_email`, or `sources.bounty_sounds.contact_email`.

Bounty Sounds answers with a checkout link for the listing fee. The harness records it and never opens it. You pay it on the site, then post the purse there. `bounty list` shows each bounty and its checkout link.

## Sending after your yes

`send CODE` works for any approved email draft, including a curator or press pitch an agent drafted, and for a bounty. It writes the approved copy to `handoffs/CODE.json`, the same file as `handoff`. Then:

- **Sending off** (the default): that file is the result. A person sends the email or lists the bounty at bountysounds.com/list-sound.
- **Sending on:** the exact content of that file goes out once. Nothing else does.

Turn a channel on in `act.json`:

```json
"sources": {
  "email": {"send": true, "from": "you@yourcompany.com", "host": "smtp.yourmail.com", "user": "you@yourcompany.com"},
  "bounty_sounds": {"send": true}
}
```

Passwords and tokens never go in `act.json`. `send` refuses to run with one there.

- **Email password:** `MIMH_SMTP_PASSWORD` in the environment, or on the Mac run `security add-generic-password -s mimh-smtp -a you@yourcompany.com -w` and type it at the prompt. Port 587 uses STARTTLS and 465 uses TLS. Plain sign-in is never used. At most 25 emails go out a day; change it with `max_per_day`.
- **Bounty Sounds token:** `BOUNTY_SOUNDS_TOKEN`, a sign-in token from your Bounty Sounds account. It expires, so set a fresh one when it's refused.

At send time the house rules, the do-not-contact list and the under-18 flag are checked again. If the email or listing changed after your yes, nothing goes.

### When it's unclear

A send is recorded before and after. If the mail server or Bounty Sounds stops answering after the request left, it may have gone out. It stays **sending** and is never tried again on its own. Check your Sent folder or your Bounty Sounds listings, then:

```sh
python3 -m mimh -a riverside send settle CODE sent      # it went out
python3 -m mimh -a riverside send settle CODE not-sent  # it didn't; send CODE tries again
```

A refusal before anything left, like a wrong password, is safe to retry with `send CODE`. `send status` lists everything sent, handed off, held or unclear. Each email carries a Message-ID made from its code, so you can find it in your Sent folder.

A copy handed off while sending was off stays with the person. If nobody sent it and you've turned sending on, `send settle CODE not-sent` lets `send CODE` send it.

## What it keeps

`work/.mimh/creators.json` holds the creators, their lanes, emails with sources, flags and rates. `ugc_campaigns.json` holds the campaigns. `outbound/state.json` holds each send: when, where, the Message-ID or listing ID and the checkout link. Agents can't read these files. Nothing here runs a model, and no background job is installed.
