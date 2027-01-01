#!/bin/bash
set -euo pipefail
umask 077

usage() {
  echo "Usage: agentic-session COMMAND [ARG...]"
  echo "Example: agentic-session agentic-orchestrator --remote-control"
}
if (($# == 0)); then
  usage >&2
  exit 2
fi
if [[ "$1" == --help && $# == 1 ]]; then
  usage
  exit 0
fi

# Keep the shared keyring locked for the lifetime of the private D-Bus session.
# Acquire separately so a command returning 75 is not mistaken for contention.
exec 9>>"$HOME/.agentic-profile/keyring.lock"
status=0
flock -n -E 75 9 || status=$?
if [ "$status" -ne 0 ]; then
  if [ "$status" -eq 75 ]; then
    echo "A shared keyring session is already active. Exit that agentic-session first." >&2
  fi
  exit "$status"
fi

exec dbus-run-session -- bash --noprofile --norc -c '
  set +x
  set -euo pipefail
  # dbus-run-session retains the lock; do not leak it to launched programs.
  exec 9>&-
  read -rsp "Keyring password: " keyring_password
  printf "\n"
  if [ -z "$keyring_password" ]; then
    echo "A nonempty keyring password is required." >&2
    exit 1
  fi
  printf "%s" "$keyring_password" | gnome-keyring-daemon --unlock --components=secrets >/dev/null
  unset keyring_password
  timeout --kill-after=2s 15s /usr/local/bin/verify-agentic-keyring.sh
  exec -- "$@"
' agentic-session "$@"
