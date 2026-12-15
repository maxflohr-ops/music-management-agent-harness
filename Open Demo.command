#!/bin/sh
# macOS shortcut. Only opens the bundled fictional HTML.
set -eu
cd "$(dirname "$0")"
exec open "$PWD/docs/demo/roster.html"
