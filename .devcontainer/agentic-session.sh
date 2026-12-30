#!/bin/bash
set -euo pipefail
umask 077

# Open a private D-Bus session without persisting the keyring passphrase.
# Separate D-Bus daemons must not concurrently write the shared keyring.
# The lock is held for the whole interactive shell and released on exit.
status=0
flock -n -E 75 "$HOME/.agentic-profile/keyring.lock" dbus-run-session -- bash --noprofile --norc -c '
  set +x
  set -euo pipefail
  read -rsp "Keyring password: " keyring_password
  printf "\n"
  if [ -z "$keyring_password" ]; then
    echo "A nonempty keyring password is required." >&2
    exit 1
  fi
  printf "%s" "$keyring_password" | gnome-keyring-daemon --unlock --components=secrets >/dev/null
  unset keyring_password
  exec /bin/zsh
' || status=$?
if [ "$status" -eq 75 ]; then
  echo "A shared keyring session is already active. Exit that agentic-session first." >&2
fi
exit "$status"
