#!/bin/sh
# Run on the Docker host before opening this repository in its DevContainer.
set -eu
umask 077
[ "$#" -le 1 ] || { echo "Usage: $0 [PROJECT_ID]" >&2; exit 2; }
dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
folder=$(basename "$(dirname "$dir")" | LC_ALL=C tr '[:upper:]' '[:lower:]')
envfile="$dir/.env"
fail() { printf '%s\n' "$*" >&2; exit 2; }
[ ! -L "$envfile" ] || fail "Refusing a symlink .env."
[ ! -e "$envfile" ] || [ -f "$envfile" ] || fail ".env is not a regular file."
lock="$dir/.env.agentic-storage.lock"
mkdir "$lock" 2>/dev/null || fail "Storage initialization is already running (or a stale lock exists)."
tmp=""
cleanup() {
    [ -z "$tmp" ] || rm -rf -- "$tmp"
    rmdir "$lock" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
tmp=$(mktemp -d "$dir/.env.agentic-storage.XXXXXX")

existing=no
if [ -f "$envfile" ]; then
    existing=yes
    cat "$envfile" > "$tmp/original"
elif [ -f "$dir/.env.sample" ]; then
    cat "$dir/.env.sample" > "$tmp/original"
else
    : > "$tmp/original"
fi

# Read only the four literal storage values; never source .env or print auth.
LC_ALL=C awk -v mode=read -f "$dir/agentic-storage-env.awk" "$tmp/original" > "$tmp/storage-values"
value() { awk -F= -v k="$1" '$1==k { print $2; exit }' "$tmp/storage-values"; }
saved_project=$(value AGENTIC_PROJECT_ID)
saved_volume=$(value AGENTIC_STORAGE_VOLUME)
saved_uid=$(value AGENTIC_STORAGE_UID)
saved_gid=$(value AGENTIC_STORAGE_GID)
# An existing nonempty value identifies real persisted state. An explicit
# conflicting value must not silently switch a previously initialized repo.
choose() {
    name=$1 supplied=$2 saved=$3 fallback=$4
    if [ "$existing" = yes ] && [ -n "$saved" ] && [ -n "$supplied" ] && [ "$saved" != "$supplied" ]; then
        fail "$name conflicts with the existing .env; keep the saved ID/settings or deliberately migrate first."
    fi
    printf '%s' "${supplied:-${saved:-$fallback}}"
}
requested=${AGENTIC_PROJECT_ID:-}
if [ "$#" -eq 1 ]; then
    [ -n "$1" ] || fail "Invalid project ID."
    [ -z "$requested" ] || [ "$requested" = "$1" ] || fail "PROJECT_ID conflicts with AGENTIC_PROJECT_ID."
    requested=$1
fi
project=$(choose AGENTIC_PROJECT_ID "$requested" "$saved_project" "$folder")
volume=$(choose AGENTIC_STORAGE_VOLUME "${AGENTIC_STORAGE_VOLUME:-}" "$saved_volume" agentic-devcontainer-state)
uid=$(choose AGENTIC_STORAGE_UID "${AGENTIC_STORAGE_UID:-}" "$saved_uid" 1000)
gid=$(choose AGENTIC_STORAGE_GID "${AGENTIC_STORAGE_GID:-}" "$saved_gid" 1000)
case "$project" in ''|[!a-z0-9]*|*[!a-z0-9_-]*) fail "Invalid project ID (pass a distinct lowercase ID explicitly).";; esac
[ "${#project}" -le 128 ] || fail "Project ID too long."
case "$volume" in ''|[!a-zA-Z0-9]*|*[!a-zA-Z0-9_.-]*) fail "Invalid volume name.";; esac
case "$uid" in ''|*[!0-9]*) fail "Invalid UID.";; esac
case "$gid" in ''|*[!0-9]*) fail "Invalid GID.";; esac

LC_ALL=C awk -v mode=write -v project="$project" -v volume="$volume" -v uid="$uid" -v gid="$gid" \
    -f "$dir/agentic-storage-env.awk" "$tmp/original" > "$tmp/updated"

# Recheck every time, including an already initialized project. Only publish
# the dotenv file after Docker has successfully prepared/validated storage.
docker volume create "$volume" >/dev/null
docker run --rm -i --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/state,volume-nocopy" \
    busybox:1.37 sh -s -- /state "$project" "$uid" "$gid" < "$dir/prepare-agentic-storage.sh"

[ ! -L "$envfile" ] || fail ".env changed during setup; not replaced."
if [ "$existing" = yes ]; then
    [ -f "$envfile" ] && cmp -s "$envfile" "$tmp/original" || fail ".env changed during setup; not replaced."
else
    [ ! -e "$envfile" ] || fail ".env created during setup; not replaced."
fi
if [ "$existing" != yes ] || ! cmp -s "$tmp/original" "$tmp/updated"; then
    chmod 600 "$tmp/updated"
    mv -f -- "$tmp/updated" "$envfile"
fi
printf 'Updated .devcontainer/.env (other settings retained):\nAGENTIC_STORAGE_VOLUME=%s\nAGENTIC_PROJECT_ID=%s\n' "$volume" "$project"
