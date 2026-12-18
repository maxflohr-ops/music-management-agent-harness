# Set up the harness on a new computer

This page is for a coworker who has just downloaded the harness. Run every command on this page in Terminal, from the project folder. Four commands get you from a download to a working setup. None of them installs software, signs in anywhere, connects a service or sends a message. Anything that needs you comes back as a printed step.

## The short way

1. **Download and unpack** the project ZIP. Open Terminal in the unpacked folder. On a Mac, type `cd `, drag the folder onto the Terminal window, then press Return.
2. **Check the computer.**

   ```sh
   python3 -m mimh doctor
   ```

   Each line says `ok`, `warn`, `missing` or `skipped`, with a one-line fix. A fix marked *needs your consent* downloads or installs something. A fix marked *needs your access* needs an account, a key or a permission only you can give. Doctor exits 0 when the core is ready. Optional modules never fail it. `--json` prints the same as JSON, and `--all` checks every module, chosen or not.

   If the Mac asks to install developer tools when you type `python3`, that is Apple's installer. It's your choice. Python 3.9 or later from python.org works too.

3. **See the plan, then set up.**

   ```sh
   python3 -m mimh setup --plan
   python3 -m mimh setup
   ```

   Setup asks which optional modules you want, where each part of the suite lives on this computer, who is on the team and their roles, and whether to make your first profile. A new person's role is `coworker` unless you type another. Give `manager` only to someone who should see every note, including manager-only ones. `--plan` asks the same questions and shows every change, every consent and every manual step, then stops. Plain `setup` shows the same list and writes only after you type `y`.

4. **Try the fictional demo.**

   ```sh
   python3 -m mimh demo
   ```

   It builds the fictional roster, its vault and a fictional suite in a new temporary folder, then prints where. The demo's people are Dana (manager), Sam (research) and Lee (coworker). Your own data root is never touched. `--out FOLDER` picks the folder. It must be new or empty. To walk a research handoff on it, follow [the research handoff](research-handoff.md).

Run `python3 -m mimh doctor` again after setup. It now checks only the modules you chose, plus each suite folder.

## What setup does, and what it never does

| Setup does | Setup never does |
| --- | --- |
| Writes `acts/_suite/suite.json`: your modules, each component's folder and status, and people with roles | Install Python, Playwright, Chromium or any package |
| Makes the private data root (`acts/`, or `MIMH_ACTS`) if it isn't there | Grant a macOS permission or approve a prompt |
| Makes your first profile with the same code as `python3 -m mimh act new` | Sign in, create an account or save a password, key or token |
| Adds a line to the audit trail for each thing it writes (the settings, a new profile), signed `setup`, with the time. Never content | Guess a folder. Every path is one you type |
| Shows the manual steps that remain, as a checklist | Turn on a sender, or connect to Agent Relay or any other app |

Run it again whenever you like. The same answers change nothing. New answers change only what they name. Settings it wasn't asked about stay as they are.

Setup refuses any field that looks like a credential: a field name containing key, token, secret, password or auth (people's names, like Mickey, are fine), or a value with something that looks like an API key anywhere in it. Keys belong in your shell's environment or the Mac's Keychain. The module guides say which.

## Answers in a file

For a setup with no questions, write the answers as JSON and pass them with `--answers`. Use your own paths. The ones below are examples.

```json
{
  "modules": ["fans", "tour", "relay", "research_handoff"],
  "components": {
    "agent_relay": {"path": "~/Agent Relay", "status": "in progress"},
    "research_brain": {"path": "~/Florra Vault/Research Brain", "status": "in progress"},
    "phone_lab": {"status": "paused"}
  },
  "people": {"Dana": ["manager"], "Sam": ["research"]},
  "profile": {"slug": "riverside", "name": "Riverside", "decider": "Dana", "type": "artist"}
}
```

```sh
python3 -m mimh setup --plan --answers answers.json
python3 -m mimh setup --answers answers.json
```

With `--answers`, setup writes without asking. Look at the `--plan` output first. Add `--json` to get the plan, and what was written, as one JSON object. Nothing else goes to the screen's output then; notes go to the error stream. A file that isn't valid JSON is named, with the line and column.

- **Modules:** `editor`, `agents`, `imessage`, `florra_line`, `sendblue`, `android_line`, `email_send`, `fans`, `tour`, `money`, `rights`, `sources`, `relay`, `research_handoff`, `control_room`.
- **Components:** `agent_relay`, `research_brain`, `groundwork`, `florra_scroll`, `phone_lab`. Each takes a full `path` (starting with `/` or `~`) and a `status`: `not set up`, `planned`, `in progress`, `paused` or `set up`. Leave `status` out to keep the one already saved. A component setup hasn't seen before starts as `in progress` (the Phone Lab as `paused`). A component marked `set up` needs a path. The status is what you say about the component. The harness never raises it on its own.
- **People:** a name and a list of roles. `manager` sees every note, including manager-only ones. Roles are labels that keep a note or card in front of the right person. They are not logins. Anyone with the files can read them. See [privacy guidance](../SECURITY.md).

## What's automatic, and what's left to you

| Step | Automatic now | Left to you, with the exact command printed |
| --- | --- | --- |
| Python and the core | Doctor checks the version, the package, the time zone database and that the data root is writable | Installing Python 3.9 or later |
| Local editor | Doctor checks that Playwright is installed and Chromium is downloaded | `python3 -m venv .venv`, then `.venv/bin/python3 -m pip install -e ".[browser]"` and `.venv/bin/python3 -m playwright install chromium` |
| Cloud agent runs | Doctor checks the SDK and whether `ANTHROPIC_API_KEY` is set | `python3 -m venv .venv`, then `.venv/bin/python3 -m pip install -e ".[agents]"`, and setting your own key |
| Mac chat and Florra's own line | Doctor checks the Messages database can be opened (it reads nothing) and that `osascript` is there | Full Disk Access, the Automation prompt on the first reply, Florra's Apple ID and Mac account |
| Sendblue and the Android line | Doctor checks whether the login is in the environment or the Keychain, by name only | `python3 -m mimh sendblue login` or `python3 -m mimh android login`, the Sendblue plan, the phone app |
| Email sending | Doctor checks `MIMH_SMTP_PASSWORD` or the Keychain item for each mail user in your profiles | Saving the password and setting `sources.email` in `act.json` |
| Data pulls | Doctor lists which service variables are set, and which profiles have a Shopify store and token. `python3 -m mimh -a PROFILE shopify connect` (or Connect Shopify in the local editor) asks for your store and token, checks them with Shopify and keeps the token in the Keychain. Interactive setup offers it | Setting the Chartex, Soundcharts or YouTube variables for the services you pay for, and making the Shopify app that gives you the token |
| Suite folders | Setup records each folder. Doctor checks it exists, that Relay has `inbox/` and `outbox/`, and counts the Brain's `.md` notes without reading them | Installing and running Agent Relay, the Research Brain, Groundwork and Florra Scroll themselves |
| Audit trail | Doctor walks the hash chain and reports the first broken line | Restoring a damaged trail from your backup |
| First profile | Setup makes it | Answering the profile's `INTAKE.md` |
| Sending | Nothing sends during setup | Turning a sender on with `--send` or `"send": true`, after you've tried it with sending off |

### Optional installs go in `.venv`

The editor and cloud agent runs need extra packages. They go in a private Python folder, `.venv`, inside the project folder, so nothing else on the computer changes. The plan lists the steps in order:

```sh
python3 -m venv .venv
.venv/bin/python3 -m pip install --upgrade pip
.venv/bin/python3 -m pip install -e ".[agents]"
.venv/bin/python3 -m mimh doctor
```

Use `".[browser]"` for the editor. Doctor checks the Python that runs it, so run it with `.venv/bin/python3` to see what you installed there. Plain `python3 -m mimh doctor` still says those packages are missing.

## Consents, in plain words

You agree to these only when you turn the module on. Setup lists each one before it writes.

- **Local editor:** downloads Playwright and a Chromium browser, a few hundred MB.
- **Cloud agent runs:** sends the chosen artist's context to a model provider, and each run costs money.
- **Mac chat and Florra's own line:** the app that runs the harness, such as Terminal, reads the Messages database. It looks only at the chats you list.
- **Sendblue:** messages pass through Sendblue's servers, and a paid plan may apply.
- **Android line:** the phone texts from Florra's SIM on your Wi-Fi.
- **Email and bounty sending:** sends only what you approved, from your own mail account.
- **Fans:** uses only fans who opted in. Nothing goes out before your yes.
- **Data pulls:** reads your own accounts' numbers from those services, only when you run `pull`.
- **Agent Relay and research handoffs:** the harness reads card and note files on this computer. There is no live agent connection.

## If something goes wrong

- **`suite.json` can't be read.** Doctor says so and leaves the file alone. Move it aside and run setup again.
- **The audit chain is broken.** Someone edited, removed or reordered a line. Restore `acts/_suite/audit.jsonl` from your backup. To start a new chain, move the old file aside and keep it.
- **A suite folder is missing.** The path in `suite.json` no longer points at a folder. Run setup and give the new path.

How the pieces fit together is in [the suite](suite.md). For daily work, start with the [manager guide](manager-guide.md).
