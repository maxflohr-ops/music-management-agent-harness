# The Android line

The florra chat by plain text, from Florra's own SIM in an Android phone. It costs nothing beyond the SIM's plan. Your artist texts "florra …" to Florra's number. You text Florra `yes CODE`. Then Florra updates the link and replies from its own number. Nothing changes and nothing goes out before your yes.

It's the same flow as [the Mac version](imessage.md), with the same queue, codes, house rules and send-once rule. The phone runs [SMS Gateway for Android](https://sms-gate.app), a free, open-source app. The Mac talks to it over your home Wi-Fi.

| | Florra's own line | Sendblue | Android line |
| --- | --- | --- | --- |
| Replies come from | Florra's Apple ID | A hosted iMessage number | The SIM in the Android phone |
| Chats | Groups and one-to-one | Groups and one-to-one | One-to-one only |
| Bubbles | Blue | Blue | Green (SMS) |
| Cost | Free | Sendblue's plans | Free app, plus the SIM's plan |

## What works, and what doesn't

- **Works: one-to-one texts.** Each artist texts Florra's number in their own thread. You text Florra from your own number.
- **Doesn't: groups.** A text to several numbers goes out as separate one-to-one texts. Nobody sees a shared thread. So setup refuses `--group` and `--approve-in-chat`.
- **Doesn't: picture messages.** The harness reads plain texts (SMS) only. A photo, a group text or a very long text can arrive as MMS, and it's skipped. Keep requests short.
- **Doesn't: iMessage.** No blue bubbles, reactions or read receipts.

## What you need

- An Android phone  with Florra's SIM and a texting plan.
- Home Wi-Fi with a password. The phone and the Mac must both be on it.
- The phone plugged in and left on.

## Set up the phone once

1. **Put Florra's SIM in the phone.** Text your own phone from it, to check the SIM can send.
2. **Install the app.** On the phone, open [the app's releases page](https://github.com/capcom6/android-sms-gateway/releases) and download the newest .apk installer. Allow your browser to install apps when Android asks, then open the file.
3. **Open the app and allow texting.** Allow it to send and receive SMS. The harness can't see texts without receive permission.
4. **Turn on Local Server.** On the Home tab, switch Local Server on and leave Cloud Server off. Tap Start Service. A notification stays up while it runs.
5. **Write down three things** from the Local Server card: the local address (like `http://192.168.1.50:8080`), the username and the password.
6. **Keep it awake.** Leave it on the charger. In Android Settings → Apps → SMS Gateway → Battery, choose Unrestricted. The names vary by phone. [dontkillmyapp.com](https://dontkillmyapp.com) has the steps for each model.
7. **Keep its address fixed.** In your router's app, reserve the phone's address. If it ever changes, run `android login` again.

## Connect the Mac once

```sh
python3 -m mimh android login --url http://192.168.1.50:8080
python3 -m mimh android check
```

`login` asks for the username and password, checks them with the phone and keeps all three in this Mac's Keychain, never in a file. On another computer, set `SMSGATE_URL`, `SMSGATE_USERNAME` and `SMSGATE_PASSWORD` instead. `check` confirms the phone answers and shows the app's version.

## Set up an artist

```sh
python3 -m mimh -a riverside android setup \
  --line +15559990000 \
  --dm +15551234567 \
  --approve-from +15557654321 \
  --send
python3 -m mimh -a riverside android watch
```

- `--line` is Florra's number, the SIM in the phone.
- `--dm` is the artist's number. Repeat it for each person who may text Florra requests.
- `--approve-from` is your own number. Setup refuses it if it's also an artist's.
- `--send` turns sending on. Leave it out and approved replies become handoff files instead.
- `--sim 2` picks the SIM slot on a phone with two.

Setup checks that the phone answers, then listens from now. Texts already on the phone are left alone. With `--send`, Florra texts you a first note. Ask your artist to save Florra's number.

`watch` asks the phone for new texts every 20 seconds while its window is open. The harness installs no background job.

## Who counts

- **Requests** come only from a listed artist, in their own thread with Florra, starting with `florra`.
- **Your yes** counts only from your `--approve-from` number. Text Florra `yes CODE` or `no CODE`. The artist can't approve.
- **A sender's number can be faked** on a plain text, so someone could send a fake "florra" request. Nothing changes without your yes, and your yes needs the code, which only goes to you.
- **Sends** go out once. Each reply carries its own ID, and the phone refuses a repeat. If the Mac can't tell whether a text went out, the request stays in "sending". The next pass, or `android check CODE`, asks the phone. If the phone says it failed, you get a text, and `android send CODE` tries again.

## Commands

| Command | What it does |
| --- | --- |
| `android login` | Check and save the phone's address and login in this Mac's Keychain |
| `android check` | Is the phone reachable, and does the login work? |
| `android setup` | Save Florra's number, the artist's number, your number and the trigger |
| `android scan` | One pass: new requests and your answers |
| `android watch [--every 20]` | Repeat `scan` until stopped |
| `android status` | Every request and where it stands |
| `android answer CODE yes\|no` | Answer on the Mac instead of by text |
| `android send CODE` | Retry an approved reply the phone couldn't send |
| `android check CODE` | Settle an interrupted send from the phone's own record |

The settings live in `act.json` under `sources.android`. Request state lives in `work/.mimh/android/`. You can name an artist, as `{"id": "+15551234567", "name": "June"}` under `allow`. The other lines keep their own settings and codes, so they can all run.

## How it listens

The Mac asks the phone for its received texts (the app's inbox list). Nothing listens on the Mac, and nothing needs a certificate. The app's free cloud relay isn't used. It can't list received texts, and its webhooks need an HTTPS address. For a private address, that means a certificate from the project's own authority.

## Privacy

- **The Wi-Fi link is plain http.** The Mac sends the app's username and password, and reads texts, unencrypted on your Wi-Fi. Anyone on the same Wi-Fi could see them. Use your own password-protected Wi-Fi, never guest or public Wi-Fi. The harness refuses plain http to anything but a private address.
- **The phone keeps every text** sent to Florra, in its Messages app and in the gateway app. Lock it with a PIN.
- **Texts are ordinary SMS.** They pass through the carrier unencrypted.
- The login lives in the Keychain or the environment, never in `act.json` or a work folder. The harness keeps only requests from listed artists that start with the trigger, plus your answers. See [privacy guidance](../SECURITY.md).

## Not yet checked on the real phone

This line was built against the app's published API (version 1.80.1) and tested with a stand-in phone. Check these on your phone before you rely on it.

- **It stays running.** The Local Server keeps going overnight, asleep, on Wi-Fi.
- **The inbox list works.** `android check` fails if the installed app is too old to list texts.
- **Texts arrive as SMS.** A text from an iPhone to Florra reaches the harness. Try a long one too.
- **Numbers match.** The carrier gives US numbers in a form the harness reads. Numbers outside the US need the full `+` country code in setup.
- **Links get through.** Some carriers hold texts with links from a new number. Your approval text carries the link, so check that the first one reaches you.
- **"Sent" comes back quickly.** If the phone takes longer than 15 seconds, the request shows "sending" until the next pass, and you may get two notes.

## Cost

The app is free and Local Server mode needs no account. Texts cost what Florra's plan charges. A card or reply with curly quotes or "— Florra" goes out in 70-character parts, so one reply can be several texts.
