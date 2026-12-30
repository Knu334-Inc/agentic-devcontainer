#!/bin/sh
# Run on the Docker host before opening this repository in its DevContainer.
set -eu
[ "$#" -eq 1 ] || { echo "Usage: $0 PROJECT_ID" >&2; exit 2; }
project=$1
volume=${AGENTIC_STORAGE_VOLUME:-agentic-devcontainer-state}
uid=${AGENTIC_STORAGE_UID:-1000}
gid=${AGENTIC_STORAGE_GID:-1000}
case "$project" in ''|[!a-z0-9]*|*[!a-z0-9_-]*) echo "Invalid project ID." >&2; exit 2;; esac
[ "${#project}" -le 128 ] || exit 2
case "$volume" in ''|[!a-zA-Z0-9]*|*[!a-zA-Z0-9_.-]*) echo "Invalid volume name." >&2; exit 2;; esac
case "$uid" in ''|*[!0-9]*) echo "Invalid UID." >&2; exit 2;; esac
case "$gid" in ''|*[!0-9]*) echo "Invalid GID." >&2; exit 2;; esac
dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
docker volume create "$volume" >/dev/null
docker run --rm -i --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/state,volume-nocopy" \
    busybox:1.37 sh -s -- /state "$project" "$uid" "$gid" < "$dir/prepare-agentic-storage.sh"
printf 'Set in .devcontainer/.env (keep existing values):\nAGENTIC_STORAGE_VOLUME=%s\nAGENTIC_PROJECT_ID=%s\n' "$volume" "$project"
