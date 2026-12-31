#!/bin/bash
set -euo pipefail
umask 077

SCRIPT_SRC="/usr/local/lib/claude-statusline.sh"
SCRIPT_DST="$HOME/.claude/statusline.sh"
SETTINGS="$HOME/.claude/settings.json"

if [[ ! -e "$SCRIPT_DST" && ! -L "$SCRIPT_DST" ]]; then
    cp "$SCRIPT_SRC" "$SCRIPT_DST"
fi
if [[ ! -f "$SETTINGS" ]]; then
    printf '{}\n' >"$SETTINGS"
fi
# A user's existing statusLine (including an explicit null) is not a default.
if jq -e 'has("statusLine")' "$SETTINGS" >/dev/null; then
    exit 0
fi
tmp=$(mktemp "$SETTINGS.tmp.XXXXXX")
trap 'rm -f "$tmp"' EXIT
jq '. + {"statusLine":{"type":"command","command":"cat | bash ~/.claude/statusline.sh"}}' "$SETTINGS" >"$tmp"
mv "$tmp" "$SETTINGS"
