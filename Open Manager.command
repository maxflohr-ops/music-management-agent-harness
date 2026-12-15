#!/bin/sh
# macOS shortcut for the optional local editor. It never installs anything.
set -eu
cd "$(dirname "$0")"
if test -x .venv/bin/python3; then
    python_path="$PWD/.venv/bin/python3"
else
    python_path=python3
fi
if ! "$python_path" -c 'import playwright.sync_api' >/dev/null 2>&1; then
    printf '%s\n' "The editor needs a one-time setup from the project folder." \
      'python3 -m venv .venv' \
      '.venv/bin/python3 -m pip install -e ".[browser]"' \
      '.venv/bin/python3 -m playwright install chromium' \
      'For a preview with no installation, open docs/demo/roster.html.'
    exit 1
fi
exec "$python_path" -m mimh desk --edit
