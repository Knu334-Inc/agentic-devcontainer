#!/bin/bash
# Default for the three-model orchestrator only; direct agy usage is unchanged.
set -euo pipefail
effort="${AGENTIC_GEMINI_EFFORT:-high}"
args=()
while (($#)); do
    case "$1" in
        --effort)
            (($# >= 2)) || { echo "Missing effort." >&2; exit 2; }
            effort=$2; shift 2;;
        --effort=*) effort=${1#*=}; shift;;
        --model|--model=*|-m|-m=*) echo "agentic-neon uses Gemini 4 Neon. Use agy directly for another model." >&2; exit 2;;
        --) args+=("$@"); break;;
        *) args+=("$1"); shift;;
    esac
done
case "$effort" in low|medium|high|xhigh) ;; *) echo "Unsupported Gemini Neon effort." >&2; exit 2;; esac
exec agy --model gemini-4-neon --effort "$effort" "${args[@]}"
