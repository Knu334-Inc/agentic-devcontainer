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
        --) args+=("$@"); break;;
        *) args+=("$1"); shift;;
    esac
done
[[ "$model" =~ ^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$ ]] || { echo "Invalid model ID." >&2; exit 2; }
case "$effort" in low|medium|high|xhigh|max) ;; *) echo "Invalid reasoning effort." >&2; exit 2;; esac
exec agy --model "$model" --effort "$effort" "${args[@]}"
