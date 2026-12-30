#!/bin/bash
# Download only the browser binaries to the shared, architecture-specific cache.
set -euo pipefail
umask 077
root="$HOME/.cache/agentic-playwright"
arch=$(uname -m)
cache="$root/linux-$arch"
link="$HOME/.cache/agentic-playwright-current"
if [[ ! -d "$root" || -L "$root" || ! -L "$link" ||
      "$(readlink "$link")" != "$cache" || "${PLAYWRIGHT_BROWSERS_PATH:-}" != "$link" || -L "$cache" ]]; then
    echo "Playwright shared browser cache is missing or misconfigured." >&2
    exit 1
fi
mkdir -p "$cache"
# A different DevContainer may still require an older browser revision. Do not
# let a new installation delete it during startup.
export PLAYWRIGHT_SKIP_BROWSER_GC=1
# The Playwright CLI performs its own revision checks; a cache hit is cheap.
# Serialize install/update across containers sharing the same architecture.
flock -w 300 -E 75 "$root/.install-linux-$arch.lock" \
    timeout --kill-after=10s 300s playwright-cli install-browser chromium
echo "Playwright Chromium cache ready ($arch)."
