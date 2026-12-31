#!/bin/bash
set -euo pipefail
# Refuse a host invocation, or a container with broader capabilities.
if [[ ! -e /.dockerenv || "$(id -u)" != 0 || "$(awk '$1 == "CapEff:" {print $2}' /proc/self/status)" != 0000000000003000 ]]; then
    echo "Run only via the Compose firewall service with NET_ADMIN and NET_RAW." >&2
    exit 1
fi
# Bash may spill larger here-strings to a temporary file. The rootfs is
# read-only; /run is the dedicated writable tmpfs.
export TMPDIR=/run
exec /usr/local/bin/init-firewall.sh
