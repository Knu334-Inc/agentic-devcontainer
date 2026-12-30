#!/bin/bash
set -euo pipefail

# Import the shared settings before existing initializers create defaults.
# A busy/conflicting profile does not prevent the container from opening.
cp /usr/local/lib/claude-statusline.sh "$HOME/.claude/statusline.sh"
if ! agentic-profile sync claude || ! agentic-profile sync codex; then
  echo "Profile setup deferred. Resolve the reported conflict or close the active CLI, then rerun init-agentic-profile.sh." >&2
  exit 0
fi
/usr/local/bin/init-context7.sh
/usr/local/bin/init-statusline.sh
if ! agentic-profile sync claude || ! agentic-profile sync codex; then
  echo "Profile changes remain local. Resolve the reported conflict and rerun init-agentic-profile.sh." >&2
fi
