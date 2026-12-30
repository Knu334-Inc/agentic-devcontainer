#!/bin/bash
set -euo pipefail

# Open a private D-Bus session without persisting the keyring passphrase.
exec dbus-run-session -- bash --noprofile --norc -c '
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
'
