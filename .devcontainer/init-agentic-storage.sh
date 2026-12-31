#!/bin/sh
# Run on the Docker host before opening this repository in its DevContainer.
set -eu
umask 077
migrate=normal
if [ "${1:-}" = --migrate ]; then migrate=migrate; shift; fi
lexical_workspace=""
if [ "${1:-}" = --workspace-name ]; then
    [ "$#" -ge 2 ] && [ -n "$2" ] || { echo "Missing workspace name." >&2; exit 2; }
    lexical_workspace=$2; shift 2
fi
[ "$#" -le 1 ] || { echo "Usage: $0 [--migrate] [--workspace-name NAME] [PROJECT_ID]" >&2; exit 2; }
dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
workspace=$(basename "$(dirname "$dir")")
folder=$(printf '%s' "$workspace" | LC_ALL=C tr '[:upper:]' '[:lower:]')
envfile="$dir/.env"
fail() { printf '%s\n' "$*" >&2; exit 2; }
[ -z "$lexical_workspace" ] || [ "$lexical_workspace" = "$workspace" ] || fail "Open the canonical repository folder, not a differently named symlink."
# Compose distinguishes unset from an explicitly empty exported value. An
# empty shell override must not silently prepare a different saved volume.
nonempty_export() {
    [ "$1" != x ] || [ -n "$2" ] || fail "Unset the empty $3 environment override."
}
nonempty_export "${AGENTIC_STORAGE_VOLUME+x}" "${AGENTIC_STORAGE_VOLUME:-}" AGENTIC_STORAGE_VOLUME
nonempty_export "${AGENTIC_PROJECT_ID+x}" "${AGENTIC_PROJECT_ID:-}" AGENTIC_PROJECT_ID
nonempty_export "${AGENTIC_STORAGE_UID+x}" "${AGENTIC_STORAGE_UID:-}" AGENTIC_STORAGE_UID
nonempty_export "${AGENTIC_STORAGE_GID+x}" "${AGENTIC_STORAGE_GID:-}" AGENTIC_STORAGE_GID
nonempty_export "${AGENTIC_WORKSPACE_BASENAME+x}" "${AGENTIC_WORKSPACE_BASENAME:-}" AGENTIC_WORKSPACE_BASENAME
[ "${COMPOSE_ENV_FILES+x}" != x ] && [ "${COMPOSE_DISABLE_ENV_FILE+x}" != x ] ||
    fail "Unset COMPOSE_ENV_FILES and COMPOSE_DISABLE_ENV_FILE; use .devcontainer/.env."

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

# Read only the storage values; never source .env or print auth.
LC_ALL=C awk -v mode=read -f "$dir/agentic-storage-env.awk" "$tmp/original" > "$tmp/storage-values"
value() { awk -F= -v k="$1" '$1==k { print $2; exit }' "$tmp/storage-values"; }
saved_project=$(value AGENTIC_PROJECT_ID)
saved_volume=$(value AGENTIC_STORAGE_VOLUME)
saved_uid=$(value AGENTIC_STORAGE_UID)
saved_gid=$(value AGENTIC_STORAGE_GID)
saved_workspace=$(value AGENTIC_WORKSPACE_BASENAME)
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
case "$workspace" in ''|[!A-Za-z0-9]*|*[!A-Za-z0-9_-]*) fail "Unsupported repository folder name. Use letters, digits, _ or -.";; esac
[ "${#workspace}" -le 128 ] || fail "Workspace folder too long."
[ -z "$saved_workspace" ] || [ "$saved_workspace" = "$workspace" ] || fail "Workspace folder differs from saved path; keep the original name or migrate explicitly."
[ -z "${AGENTIC_WORKSPACE_BASENAME:-}" ] || [ "$AGENTIC_WORKSPACE_BASENAME" = "$workspace" ] || fail "Workspace basename must match the repository folder."
case "$project" in ''|[!a-z0-9]*|*[!a-z0-9_-]*) fail "Invalid project ID (pass a distinct lowercase ID explicitly).";; esac
[ "${#project}" -le 128 ] || fail "Project ID too long."
case "$volume" in ''|[!a-zA-Z0-9]*|*[!a-zA-Z0-9_.-]*) fail "Invalid volume name.";; esac
case "$uid" in ''|*[!0-9]*) fail "Invalid UID.";; esac
case "$gid" in ''|*[!0-9]*) fail "Invalid GID.";; esac

LC_ALL=C awk -v mode=write -v project="$project" -v volume="$volume" -v uid="$uid" -v gid="$gid" -v workspace="$workspace" \
    -f "$dir/agentic-storage-env.awk" "$tmp/original" > "$tmp/updated"

# Recheck every time, including an already initialized project. Only publish
# the dotenv file after Docker has successfully prepared/validated storage.
if [ "$migrate" = migrate ]; then
    running=$(docker ps --filter "volume=$volume" --format '{{.ID}}')
    [ -z "$running" ] || fail "Stop all containers using this volume before migrating."
fi
docker volume create "$volume" >/dev/null
# The ordinary lightweight initializer stays on BusyBox. Only explicit legacy
# migration needs JSON parsing; use the same Node base as the development image.
storage_image=busybox:latest
[ "$migrate" != migrate ] || storage_image=node:26-trixie-slim
docker run --rm -i --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/state,volume-nocopy" \
    "$storage_image" sh -s -- /state "$project" "$uid" "$gid" "$workspace" "$migrate" "$(dirname "$dir")" < "$dir/prepare-agentic-storage.sh"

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
