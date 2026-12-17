# Florra's own line

The florra chat with Florra as a member, on equipment you already own, for free. Florra gets its own Apple ID, signed in to Messages in its own account on your Mac. Your artist texts "florra …" in a group with you and Florra. You text Florra `yes CODE`, then Florra updates the link and replies from its own number. Nothing reaches your artist before your yes, except the "Got it" card if you approve in the chat.

It's the same flow as [the Mac version](imessage.md), with the same queue, codes, house rules and send-once rule. Only the sender changes.

| | Mac version | Florra's own line |
| --- | --- | --- |
| Replies come from | Your number | Florra's number or address |
| Runs in | Your Mac account | A Florra account on the same Mac |
| Your yes | Your text-yourself thread, or in the chat | A text from your number to Florra, or in the group |
| Cost | Free | Free |

## Give Florra a number

- **With a SIM.** Put it in any iPhone (an old one works). Sign that iPhone in to Florra's Apple ID and turn on iMessage in Settings → Messages. The number then works in Florra's Messages on the Mac too. iMessage keeps the number only while that iPhone does, so keep it charged, connected and on the SIM's plan.
- **Without an iPhone.** Use the Apple ID's email address, such as florra@yourcompany.com. It works in iMessage groups. People see the address until they save Florra as a contact.
- **Not with an Android phone.** iMessage needs Apple hardware. For green-bubble texts from a SIM in an Android phone, one-to-one only, use the [Android line](android-line.md) instead.

## Set it up once

1. **Make Florra's Apple ID** at account.apple.com with an email address you control. Your own phone can receive its sign-in codes.
2. **Add a Florra account to the Mac**: System Settings → Users & Groups → Add User. Then turn on fast user switching (Control Center → Fast User Switching → Show in Menu Bar), so both accounts stay signed in.
3. **Log in as Florra and open Messages.** Sign in with Florra's Apple ID. In Messages → Settings → iMessage, tick Florra's number or address, and set Start new conversations from to the same one.
4. **Allow reading Messages.** System Settings → Privacy & Security → Full Disk Access → turn on Terminal.
5. **Text Florra once from your phone**, any message. That thread is where you say yes, and where Florra sends you its notes.
6. **Make the group on your iPhone** with you, the artist and Florra. Send one message there. For just the artist and Florra, skip the group and have the artist text Florra directly.
7. **Still logged in as Florra, run setup.** Run the commands below with your own values. The first reply makes macOS ask whether Terminal can control Messages. Choose OK.
8. **Switch back to your own account** from the menu bar. Florra's account stays signed in and keeps listening while its Terminal window is open.

```sh
python3 -m mimh -a riverside line groups
python3 -m mimh -a riverside line setup \
  --group "iMessage;+;chat123…" \
  --allow +15551234567 \
  --approve-from +15557654321 \
  --approve-in-chat \
  --send
python3 -m mimh -a riverside line watch
```

`--group auto` picks the one group that has everyone in `--allow`, and refuses if there's none or more than one. For the artist's one-to-one thread with Florra, use `--dm +15551234567` instead of `--group` and `--allow`, and drop `--approve-in-chat`. `--approve-from` is your own number, and setup refuses it if it's also on the allow list.

## Who counts

- **Requests** come only from listed members, in the listed chat, and only when the message starts with `florra`.
- **Your yes** counts only from your `--approve-from` numbers. Text it to Florra, or say it in the group if you set `--approve-in-chat`. The artist can't approve. Florra's own posts are never read back as requests or answers.
- **Sends** go out once. A reply is never sent twice, and a change to the link after the request makes Florra refuse it.
- **The right account.** If Florra's line is started in a Mac account whose Messages is signed in as you, it stops and says so instead of texting from your number.

## Commands

`line groups`, `line setup`, `line scan`, `line watch`, `line status`, `line answer CODE yes|no` and `line send CODE` work the same as their `imessage` versions. The settings live in `act.json` under `sources.florra_line`. Request state lives in `work/.mimh/line/`. Your own Mac version keeps its own settings and codes, so both can run. `line watch` never runs the [@accounting](accounting.md) desk: that stays with `imessage watch` in your own account.

## Keep it running

- **After a restart,** only your own account logs in automatically. Log in as Florra, run `line watch` in Terminal (the command from step 7), then switch back.
- **The first time,** check that a reply goes out while you're back in your own account. If one fails, `line send CODE` tries again.
- **The harness folder** has to open in the Florra account. External drives normally ignore file ownership. If Florra can't open the folder, select the drive in Finder, choose Get Info, and turn on Ignore ownership on this volume.

## One line per agent

Each of your agents can get a line the same way, with one Apple ID and one Mac account each and no extra phones. Each phone number still needs its own iPhone to hold the SIM. An email address needs nothing extra.

## Privacy

Florra's Messages keeps every message sent to Florra. Full Disk Access lets Terminal read that account's conversations, so give the Florra account a password. The harness keeps only requests from listed members that start with the trigger, plus your answers. See [privacy guidance](../SECURITY.md).
