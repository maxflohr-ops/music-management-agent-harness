# The florra group chat

Your artist texts a request to a chat you share with them. You approve it, either right in that chat or with a text to yourself. Then the harness makes the change and replies in the chat. Nothing changes and no reply goes out before your yes.

This runs on a Mac that is signed in to Messages with your Apple ID. It needs no model, account or network. Replies come from your own number and end with a sign-off, "— Florra" by default, so the artist can tell the harness from you.

To give Florra its own number instead, use [Florra's own line](florra-line.md). It runs the same flow in a Florra account on the same Mac, for free. [Sendblue](sendblue.md) is the hosted option. The [Android line](android-line.md) sends plain texts from a SIM in an Android phone, one-to-one only.

## Pick a line

| | Mac chat | Florra's own line | Sendblue line | Android line |
| --- | --- | --- | --- | --- |
| Replies come from | Your number | Florra's Apple ID | A Sendblue number | Florra's SIM, as plain texts |
| Groups | Yes | Yes | Yes | No, one-to-one only |
| Cost | Free | Free | A paid Sendblue plan | Free, plus the SIM's plan |
| Runs on | Your Mac account | A Florra account on your Mac | Any computer with Python | Your Mac and an Android phone on your Wi-Fi |
| Guide | This page | [Florra's own line](florra-line.md) | [Sendblue line](sendblue.md) | [Android line](android-line.md) |

## What it does

- **Reads two chats, read-only.** The artist's chat you choose, and your own text-yourself thread. It never opens any other conversation.
- **Answers only listed people.** A message counts when someone you allowed sends it and it starts with the trigger word, `florra` by default. Every other message is skipped, including yours.
- **Turns each request into a draft.** The reply goes into the same approvals queue as every other draft, with the house rules, duplicate checks and exact-copy hash. Every message gets its own code, even when two get the same reply. The same link change asked twice while you decide stays one code.
- **Updates links.** "florra update my spotify link to https://…" stages a change to the profile's links, the buttons on the private dashboard. Only plain `https` links with a real host are accepted. Anything else, and any other request, gets a "passed this to you" reply for your review.
- **Waits for your answer.** It shows the change and the exact reply with a code. Answer `yes CODE` or `no CODE`. You choose where:
  - **In the chat** (`--approve-in-chat`): it posts “Got it · CODE” with the proposed reply in the artist's chat, and you answer there from any of your devices. The artist sees the request is waiting on you. Only your own messages that are exactly `yes CODE` or `no CODE` count. The artist can't approve, and the harness's own posts never match.
  - **In your text-yourself thread** (`--approve-from`): the artist sees nothing until you approve.
  - **On the Mac:** `imessage answer CODE yes`.
- **Then acts once.** On yes it applies the link change and sends the approved reply to the group. If the link changed since the request, it refuses and nothing sends. A reply is never sent twice. An interrupted send waits for you to check the chat. That includes Messages taking more than 30 seconds to answer: the request stays "sending" and nothing sends it again, so if the reply isn't in the chat, paste it in yourself.

## Set it up

1. **Allow reading Messages.** Open System Settings → Privacy & Security → Full Disk Access and turn on the app that runs `mimh`, such as Terminal.
2. **Text yourself once** from your phone, any message. This creates the thread used for approvals.
3. **Pick the chat.** Messages has no two-person group, so there are two ways in:
   - **Just you and the artist:** use your existing text thread with them. Pass `--dm` and their number in the next step.
   - **A group with more people:** run `python3 -m mimh -a riverside imessage groups`. It lists group chats with their names, members and last activity, never message text. Copy the ID that starts with `iMessage;+;` and pass it as `--group`.
4. **Save the settings.** Substitute your own values:

```sh
python3 -m mimh -a riverside imessage setup \
  --dm +15551234567 \
  --approve-in-chat \
  --send
```

Use `--approve-from +15557654321` with your own number instead of, or as well as, `--approve-in-chat` to answer in your text-yourself thread. With both, notes about problems go to your own thread.

For a group, use `--group "iMessage;+;chat123…" --allow +15551234567` instead of `--dm`. `--allow` is each person who can make requests (repeat it). `--approve-from` is your own number or Apple ID email. Leave out `--send` to keep sending off. Approved replies then become manual handoff files, as everywhere else in the harness.

Setup starts listening from now. Earlier messages in the group are left alone.

5. **Listen.** `imessage scan` runs one pass. `imessage watch` scans every 20 seconds until you stop it. The harness installs no background job. To keep it listening, run `watch` in a window you leave open, or schedule `scan` yourself. The first reply it sends makes macOS ask whether the app can control Messages. Choose OK.

## Commands

| Command | What it does |
| --- | --- |
| `imessage groups` | Group chats on this Mac, to find the ID |
| `imessage setup` | Save the chat, members, your approval thread and the trigger |
| `imessage scan` | One pass: new requests and your answers |
| `imessage watch [--every 20]` | Repeat `scan` until stopped |
| `imessage status` | Every request and where it stands |
| `imessage answer CODE yes\|no` | Answer on the Mac instead of by text |
| `imessage send CODE` | Retry an approved reply whose send failed |

The settings live in `act.json` under `sources.imessage`. You can add a name to a member, as `{"id": "+15551234567", "name": "June"}`, and change `sign` or `trigger`.

## What it does not do

It does not change public pages, link-in-bio services or social profiles. The links it updates are the ones in the profile. It does not read photos, reactions or other chats, or reply to comments on social posts. It does not run a model, so a request that isn't a link change gets a holding reply for you to follow up.

See [privacy guidance](../SECURITY.md) before turning on sending.
