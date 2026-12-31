#!/bin/bash
set -euo pipefail

# The Python helper serializes only concurrent missing-default setup.
# Native CLI sessions share the home directly; no provider-wide session lock.
if ! agentic-profile initialize; then
    echo "Profile setup deferred. Inspect the reported problem, then rerun init-agentic-profile.sh." >&2
fi
