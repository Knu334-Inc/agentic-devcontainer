#!/bin/bash
# A successful daemon launch alone does not prove that a supplied password
# unlocked its Secret Service collection.
set -euo pipefail
call() {
    timeout 2s gdbus call --session --dest org.freedesktop.secrets "$@" 2>/dev/null
}
verify() {
    local alias response path locked found=0
    local alias_re="^\\(objectpath '(/[A-Za-z0-9_/]*)',\\)$"
    for alias in login default; do
        response=$(call --object-path /org/freedesktop/secrets \
            --method org.freedesktop.Secret.Service.ReadAlias "$alias") || return 1
        [[ "$response" =~ $alias_re ]] || return 1
        path=${BASH_REMATCH[1]}
        [[ "$path" != "/" ]] || continue
        found=1
        locked=$(call --object-path "$path" \
            --method org.freedesktop.DBus.Properties.Get org.freedesktop.Secret.Collection Locked) || return 1
        [[ "$locked" == "(<false>,)" ]] || return 1
    done
    ((found == 1))
}
for attempt in 1 2 3 4 5; do
    if verify; then
        exit 0
    fi
    sleep 0.2
done
echo "Secret Service keyring is missing or locked; refusing to start the agentic shell." >&2
exit 1
