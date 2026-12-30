#!/bin/sh
# Runs inside the one-time storage initialization container, not the devcontainer.
set -eu
umask 077
[ "$#" -eq 4 ] || exit 2
root=$1 project=$2 uid=$3 gid=$4
fail() { printf '%s\n' "$*" >&2; exit 1; }
case "$project" in ''|[!a-z0-9]*|*[!a-z0-9_-]*) fail "Invalid project ID (use lowercase letters, digits, _ or -).";; esac
[ "${#project}" -le 128 ] || fail "Project ID too long."
case "$uid" in ''|*[!0-9]*) fail "Invalid UID.";; esac
case "$gid" in ''|*[!0-9]*) fail "Invalid GID.";; esac
[ -d "$root" ] && [ ! -L "$root" ] || fail "Storage root is not a directory."
prepare() {
    path=$1 expected=$2
    if [ -L "$path" ]; then
        fail "Unexpected symlink: $path"
    elif [ ! -e "$path" ]; then
        # mkdir is atomic. A concurrent initializer may already have created it;
        # in that case fail safely and allow an idempotent retry.
        mkdir -m 700 "$path"
        if [ "$(stat -c '%u:%g' "$path")" != "$expected" ]; then
            chown "$expected" "$path"
        fi
    fi
    [ -d "$path" ] && [ ! -L "$path" ] || fail "Not a directory: $path"
    [ "$(stat -c '%u:%g' "$path")" = "$expected" ] || fail "Ownership mismatch: $path"
    [ "$(stat -c '%a' "$path")" = 700 ] || fail "Expected mode 0700: $path"
}
owner="$(id -u):$(id -g)"
prepare "$root/shared" "$owner"
prepare "$root/projects" "$owner"
prepare "$root/projects/$project" "$owner"
for part in profile keyrings skills playwright-browsers; do
    prepare "$root/shared/$part" "$uid:$gid"
done
for part in claude codex agy agents commandhistory; do
    prepare "$root/projects/$project/$part" "$uid:$gid"
done
printf 'Prepared project %s (shared state retained).\n' "$project"
