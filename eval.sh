#!/usr/bin/env bash
# =============================================================================
# eval.sh — Automated Golden Dataset Evaluation Runner (Offline & Live Modes)
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_DIR="${SCRIPT_DIR}/agent"

usage() {
  cat <<EOF
Usage: ./eval.sh [OPTIONS]

Runs the automated ADK v2 golden dataset evaluation harness in agent/tests/eval/run_eval.py.

Options:
  --mode offline|live   Evaluation mode (default: offline deterministic regression harness)
  --output <PATH>       Optional JSON scorecard output path
  -h, --help            Show this help message

Examples:
  ./eval.sh                      # Runs deterministic offline golden eval suite
  ./eval.sh --mode offline       # Explicit offline golden dataset regression check
  ./eval.sh --mode live          # Live Vertex AI LLM-as-a-Judge evaluation (requires ADC)
EOF
}

if [[ ! -d "${AGENT_DIR}" ]]; then
  echo "[ERROR] Agent directory not found: ${AGENT_DIR}" >&2
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "[ERROR] 'uv' is required to run the evaluation harness (https://docs.astral.sh/uv/)." >&2
  exit 1
fi

HAS_MODE=false
for arg in "$@"; do
  case "${arg}" in
    -h|--help)
      usage
      exit 0
      ;;
    --mode|--mode=*)
      HAS_MODE=true
      ;;
  esac
done

cd "${AGENT_DIR}"
if [[ "${HAS_MODE}" == "true" ]]; then
  exec uv run python tests/eval/run_eval.py "$@"
else
  exec uv run python tests/eval/run_eval.py --mode offline "$@"
fi
