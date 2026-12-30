#!/bin/bash
# Default for the three-model orchestrator only; direct agy usage is unchanged.
set -euo pipefail
model="${AGENTIC_GEMINI_MODEL:-gemini-4-neon}"
effort="${AGENTIC_GEMINI_EFFORT:-high}"
args=()
while (($#)); do
    case "$1" in
        --effort)
            (($# >= 2)) || { echo "Missing effort." >&2; exit 2; }
            effort=$2; shift 2;;
        --effort=*) effort=${1#*=}; shift;;
        --model|-m)
            (($# >= 2)) || { echo "Missing model ID." >&2; exit 2; }
            model=$2; shift 2;;
        --model=*|-m=*) model=${1#*=}; shift;;
        -m?*) model=${1#-m}; shift;;
        --settings|--settings=*) echo "Orchestrator uses the account provider; run agy directly to supply custom provider settings." >&2; exit 2;;
        --) args+=("$@"); break;;
        *) args+=("$1"); shift;;
    esac
done
[[ "$model" =~ ^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$ ]] || { echo "Invalid model ID." >&2; exit 2; }
case "$effort" in low|medium|high|xhigh|max) ;; *) echo "Invalid reasoning effort." >&2; exit 2;; esac
# Only the dedicated orchestrator requires the signed-in Google account.
# Ordinary agy calls remain free to use other configured providers.
unset GEMINI_API_KEY GOOGLE_API_KEY GOOGLE_APPLICATION_CREDENTIALS
export AGENTIC_ORCHESTRATOR_MODE=1
exec agy --settings '{"modelProvider":""}' --model "$model" --effort "$effort" "${args[@]}"
