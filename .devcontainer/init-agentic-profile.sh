#!/bin/bash
set -euo pipefail

# The Python helper owns the provider/skills locks while importing shared
# settings, adding missing defaults and synchronizing the result.
if ! agentic-profile initialize; then
    echo "Profile setup deferred. Inspect the reported problem, then rerun init-agentic-profile.sh." >&2
fi
