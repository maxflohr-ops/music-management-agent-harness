# The Sendblue line

To run this for free on your own Mac, use [Florra's own line](florra-line.md) instead. This page covers the hosted option.

The florra group chat, on its own number. Florra gets an iMessage line at [Sendblue](https://www.sendblue.com) and sits in the group with you and your artist. Your artist texts "florra …", you say yes, then Florra updates the link and replies from its own number. Nothing reaches your artist before your yes, except the "Got it" card if you approve in the chat. Sendblue is a paid service; [Florra's own line](florra-line.md) and the [Android line](android-line.md) are free.

It runs the same flow as [the Mac version](imessage.md), with the same queue, codes, house rules and send-once guarantee. What changes is who sends.

| | Mac version | Sendblue line |
| --- | --- | --- |
| Replies come from | Your own number | Florra's own number |
| Needs | A Mac signed in to Messages, plus Full Disk Access | Sendblue keys and Python on any computer |
| The chat | Any group you're in, or your thread with the artist | A group you start on your iPhone with the line in it, or the artist's thread with the line |
| Your yes | Your text-yourself thread, or in the chat | A text to the line saying `yes CODE`, or in the group |
| What it reads | Two chats in the Messages database | Only messages sent to the line |

## What it does

- **Listens without a server.** It asks Sendblue for new messages to the line. There's no web server, webhook or background job. `sendblue watch` asks every 20 seconds while its window is open.
- **Answers only listed people.** A request counts when someone you allowed sends it in the listed group, or in their own listed thread with the line, and it starts with `florra`. Every other message is skipped.
- **Takes your yes only from your number.** Text the line `yes CODE` or `no CODE`. With `--approve-in-chat`, you can also answer in the group, where the artist sees the request waiting on you. The artist can't approve, and the line's own posts are never read back.
- **Sends once.** Each card and reply carries a one-time tag, so it can't send twice. If Sendblue doesn't answer, the request stays in "sending" and nothing repeats it. The next pass, or `sendblue check CODE`, asks Sendblue whether it went out. If it did, the request is marked sent. If Sendblue has no record of it after a few minutes, it's marked failed and is safe to send again. `sendblue send CODE` then uses a new tag, so Sendblue sends it rather than replaying the first answer.
- **Turns requests into the same drafts.** Link updates, the stale-link check, "passed this to you" notes and manual handoffs with sending off all work exactly as on the Mac.

## Set it up

1. **Get a line.** Sign up at [sendblue.com](https://www.sendblue.com). Their site lists a free plan (API access, texting up to 10 verified contacts) and a Production plan ($100 a month per line, with your own number). Group messaging is in beta and only on some plans. Agent plans can reply in groups the line was added to, but they can't start new groups. So you start the group yourself. On the free shared line, you and your artist must both be verified contacts. Check Sendblue's current plans before you pay.
2. **Save the keys.** Copy the API key ID and secret from Sendblue, then run `python3 -m mimh sendblue login`. It checks the keys and keeps them in this Mac's Keychain, never in a file. On other computers, set `SENDBLUE_API_KEY_ID` and `SENDBLUE_API_SECRET_KEY` instead.
3. **Make the group on your iPhone.** Add yourself, the artist and the line's number, name the group, then send one message. For just the two of you, skip the group. The artist texts the line directly, and you use `--dm`.
4. **Find it.** Run `python3 -m mimh -a riverside sendblue groups --line +15559990000`. It lists group IDs, names and members, never message text.
5. **Save the settings.** Substitute your own values:

```sh
python3 -m mimh -a riverside sendblue setup \
  --line +15559990000 \
  --group GROUP_ID \
  --allow +15551234567 \
  --approve-from +15557654321 \
  --approve-in-chat \
  --send
```

`--allow` is each person who can make requests (repeat it). `--approve-from` is your own number, and setup refuses it if it's also on the allow list. For the artist's one-to-one thread with the line, use `--dm +15551234567` instead of `--group` and `--allow`, and drop `--approve-in-chat`. Leave out `--send` to keep sending off, so approved replies become manual handoff files. Setup checks with Sendblue that the artist is in the group, then listens from now. Everything already on the line is left alone.

6. **Listen.** `sendblue scan` runs one pass. `sendblue watch` repeats it until you stop it. The harness installs no background job.

## Commands

| Command | What it does |
| --- | --- |
| `sendblue login` | Check and save the API keys in this Mac's Keychain |
| `sendblue groups --line +1…` | Group threads the line is in: ID, name and members |
| `sendblue setup` | Save the line, chat, members, your number and the trigger |
| `sendblue scan` | One pass: new requests and your answers |
| `sendblue watch [--every 20]` | Repeat `scan` until stopped |
| `sendblue status` | Every request and where it stands |
| `sendblue answer CODE yes\|no` | Answer on the computer instead of by text |
| `sendblue send CODE` | Retry an approved reply that Sendblue refused |
| `sendblue check CODE` | Settle an interrupted send from Sendblue's own record |

The settings live in `act.json` under `sources.sendblue`. Request state lives in `work/.mimh/sendblue/`. You can name a member, as in `{"id": "+15551234567", "name": "June"}`, and change `sign` or `trigger`. Both versions can run for the same artist. Each one keeps its own requests and codes.

## Privacy

Everything said in a chat with the line passes through Sendblue, so use the group for requests rather than private matters. The harness keeps only requests from listed members that start with the trigger, plus your answers. The keys never go in `act.json` or the artist's work folder. Anyone who can unlock your phone can answer as you, so lock it. To turn sending off, set `send: false`. See [privacy guidance](../SECURITY.md).

## What it does not do

It doesn't start groups, change public pages or link-in-bio services, read photos or reactions, or run a model. It doesn't use Sendblue's webhooks, so nothing has to be reachable from the internet.
