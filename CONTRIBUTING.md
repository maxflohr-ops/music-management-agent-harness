# Contributing

Build a small, testable improvement around one decision a manager has to make. Say what evidence supports it, what would change the answer and what a person must approve. Include a reproducible fictional example. Keep the core usable without a model account or network.

## Set up a local checkout

Run from the project root on macOS or Linux with Python 3.9 or later, a time zone database and an environment capable of running Chromium. The first install downloads test dependencies.

```sh
python3 -m venv .venv
.venv/bin/python3 -m pip install -e ".[dev]"
.venv/bin/python3 -m playwright install chromium
.venv/bin/python3 -m pytest -q -rs
```

With the environment activated, `npm run verify` runs the same Python suite. Node is optional. The desk checks use offline Chromium. The browser adapter tests use a temporary loopback server. Other integrations use fixtures or test doubles. No production credentials, roster or model are required. Review skipped tests as missing coverage.

## Where to make a change

| Area | Start here |
| --- | --- |
| Artist configuration and sources | `mimh/act.py`, `mimh/calls.py`, `mimh/threads.py`, `mimh/sources/` |
| Data entry and journal | `mimh/forms.py`, `mimh/records.py`, `mimh/management.py` |
| Decisions and reports | `mimh/boards.py`, `mimh/briefing.py`, `mimh/royalties.py`, `mimh/exports.py` |
| Human review and agent behavior | `mimh/loop.py`, `mimh/ticket_review.py`, `mimh/approvals.py`, `mimh/operations.py`, `mimh/imessage.py`, `mimh/sendblue.py`, `mimh/android.py` |
| Desk and individual files | `mimh/desk.py`, `mimh/ui/`, `mimh/dashboard.py` |
| Vault generation | `mimh/vault.py`, `mimh/vault_files.py`, `mimh/vault_schema.py`, `mimh/notebook.py` |
| Real command path | `mimh/cli.py`, `tests/test_agent_decisions.py`, `tests/test_desk.py`, `tests/test_release.py` |

## Review checklist

- Run the real CLI or desk with clean, missing, conflicting and wrong-artist inputs. Test repeat submissions, interrupted runs and safe refusal. Include a privacy assertion when adding a new field.
- Keep rule checks in executable code. A model prompt alone cannot authorize, settle or verify anything. Preserve approval history and record references.
- For a desk change, check the keyboard, phone width, desktop, back navigation, a stale form, no external requests and the opening state without any profiles.
- For vault changes, verify the links and generated sections, test a hand-edited note and keep the MIT notice. When possible inspect the views in the target Obsidian version.
- Use fictional data only. Review every staged path and run `git diff --cached --check` before contributing. Do not submit client exports, provider keys, rosters, local environments or logs.

## Generate the public samples

Choose new, empty output directories. `scripts/build_demo.py` constructs fresh fixtures, clears user source settings during generation, checks the vault and copies only the demo assets. It refuses to merge an existing folder.

```sh
python3 scripts/build_demo.py --out build/demo
python3 scripts/build_demo.py --starter --out build/starter
python3 -m mimh vault --check --out build/demo/Vault
python3 -m mimh vault --check --out build/starter
```

Inspect the files before replacing a public example. Re-run the suite after any replacement. The demo uses dates relative to its build day. Its IDs, timestamps and views will differ between builds. Keep the empty content directories when packaging a standalone starter ZIP. A Git tree alone omits empty directories.

## Packaging

After reviewing and committing the source and fictional preview, run `python3 scripts/package_release.py --out build/release` from the harness repository. It packages the committed tree, extracts the matching fictional vault, builds a new empty starter and writes SHA-256 checksums. It normalizes ZIP metadata for Unicode note names on macOS. It rejects common private paths. Still inspect the contents for client data. No upload is performed.

Use `python3 -m pip wheel --no-deps --wheel-dir build/wheels .` in a build environment. Install the wheel into an empty virtual environment and run the CLI from outside the checkout. Confirm the generated desk includes its CSS and JavaScript. The wheel contains the library, UI and command. Use the full source archive for the guides, checked-in HTML and example vault.

See [test notes](PLAYTEST.md), [implementation decisions](DECISIONS.md) and [privacy guidance](SECURITY.md).
