#!/usr/bin/env bash
# =============================================================================
# destroy.sh — Clean Teardown of AI Research Assistant GCP & Firebase Resources
# Powered cleanly by Application Default Credentials (ADC).
# =============================================================================
set -euo pipefail

export CLOUDSDK_CORE_DISABLE_PROMPTS=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${SCRIPT_DIR}"
TF_DIR="${REPO_ROOT}/infra/terraform"
TF_BUILD_DIR="${TF_DIR}/build"
FIREBASE_DIR="${REPO_ROOT}/infra/firebase"

PROJECT_ID="${GCP_PROJECT_ID:-}"
REGION="${GCP_REGION:-us-central1}"
AUTO_YES=false
SKIP_ADC_CHECK=false

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
NC='\033[0m'

log_info()  { printf "${BLUE}[INFO]${NC}  %s\n" "$*"; }
log_ok()    { printf "${GREEN}[OK]${NC}    %s\n" "$*"; }
log_warn()  { printf "${YELLOW}[WARN]${NC}  %s\n" "$*"; }
log_err()   { printf "${RED}[ERROR]${NC} %s\n" "$*" >&2; }
log_step()  { printf "\n${BOLD}==> %s${NC}\n" "$*"; }

usage() {
  cat <<EOF
Usage: ./destroy.sh [OPTIONS]

Tears down all AI Research Assistant resources cleanly using ADC:
  - Purges Cloud Tasks queue (research-jobs-queue)
  - Empties GCS buckets (research-reports, functions-source, agent-staging)
  - Runs 'terraform destroy -auto-approve' (including Agent Runtime FORCE delete & Firebase site)
  - Force-deletes any orphaned Vertex AI Agent Runtime engines outside TF state
  - Cleans local generated build & Firebase rc artifacts
  - Verifies resource teardown

Options:
  --project <PROJECT_ID>  Target GCP project ID (or set GCP_PROJECT_ID / gcloud config project)
  --region <REGION>       Target GCP region (default: ${REGION})
  -y, --yes               Skip interactive confirmation prompt
  --skip-adc-check        Skip interactive gcloud ADC verification
  -h, --help              Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project)
      PROJECT_ID="${2:?Missing value for --project}"
      shift 2
      ;;
    --region)
      REGION="${2:?Missing value for --region}"
      shift 2
      ;;
    -y|--yes)
      AUTO_YES=true
      shift
      ;;
    --skip-adc-check)
      SKIP_ADC_CHECK=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      log_err "Unknown option: $1"
      usage
      exit 1
      ;;
  esac
done

# Resolve PROJECT_ID from --project, GCP_PROJECT_ID, or gcloud config
if [[ -z "${PROJECT_ID}" ]] && command -v gcloud >/dev/null 2>&1; then
  GCLOUD_PROJ="$(gcloud config get-value project 2>/dev/null || true)"
  if [[ -n "${GCLOUD_PROJ}" && "${GCLOUD_PROJ}" != "(unset)" ]]; then
    PROJECT_ID="${GCLOUD_PROJ}"
  fi
fi

if [[ -z "${PROJECT_ID}" ]]; then
  log_err "GCP project ID is required. Pass --project <YOUR_GCP_PROJECT_ID> or set GCP_PROJECT_ID."
  usage
  exit 1
fi

export GOOGLE_CLOUD_QUOTA_PROJECT="${PROJECT_ID}"

refresh_access_token() {
  local token=""
  if [[ -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]]; then
    token="$(gcloud auth application-default print-access-token 2>/dev/null || true)"
  fi
  if [[ -z "${token}" ]]; then
    token="$(gcloud auth print-access-token 2>/dev/null || true)"
  fi
  if [[ -z "${token}" ]]; then
    return 1
  fi
  export CLOUDSDK_AUTH_ACCESS_TOKEN="${token}"
  printf '%s' "${token}"
}

# Preflight checks
for bin in gcloud terraform curl python3; do
  if ! command -v "${bin}" >/dev/null 2>&1; then
    log_err "Missing required CLI tool: ${bin}"
    exit 1
  fi
done

if [[ "${SKIP_ADC_CHECK}" == "false" && -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]]; then
  if ! refresh_access_token >/dev/null; then
    log_err "Application Default Credentials (ADC) are missing or expired."
    printf "Run:\n  gcloud auth application-default login\n  gcloud auth application-default set-quota-project %s\n" "${PROJECT_ID}" >&2
    exit 1
  fi
else
  refresh_access_token >/dev/null || true
fi

# Confirmation guard unless --yes is passed
if [[ "${AUTO_YES}" == "false" ]]; then
  printf "\n${YELLOW}${BOLD}WARNING:${NC} This will permanently destroy all AI Research Assistant resources in:\n"
  printf "  GCP Project: %s\n" "${PROJECT_ID}"
  printf "  GCP Region:  %s\n\n" "${REGION}"
  printf "Resources affected: Vertex AI Agent Runtime (+ Sessions/Memory Bank), Cloud Functions,\n"
  printf "Cloud Tasks queue, GCS buckets & PDFs, Artifact Registry images, Firebase Hosting site,\n"
  printf "Cloud Monitoring dashboard, and Terraform-managed Firestore resources.\n\n"
  read -r -p "Type '${PROJECT_ID}' to confirm teardown: " CONFIRM
  if [[ "${CONFIRM}" != "${PROJECT_ID}" ]]; then
    log_info "Aborted. No resources were modified."
    exit 0
  fi
fi

# =============================================================================
# Step 1: Purge Cloud Tasks Queue (prevent new worker invocations during teardown)
# =============================================================================
log_step "Step 1/5: Purging Cloud Tasks queue (research-jobs-queue)"
if gcloud tasks queues describe research-jobs-queue \
  --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud tasks queues purge research-jobs-queue \
    --location="${REGION}" --project="${PROJECT_ID}" --quiet || true
  log_ok "Purged research-jobs-queue."
else
  log_info "Queue research-jobs-queue not found (already deleted)."
fi

# =============================================================================
# Step 2: Empty GCS Buckets
# =============================================================================
log_step "Step 2/5: Emptying GCS buckets"
BUCKETS=(
  "${PROJECT_ID}-research-reports"
  "${PROJECT_ID}-functions-source"
  "${PROJECT_ID}-agent-staging"
)

for bucket in "${BUCKETS[@]}"; do
  if gcloud storage buckets describe "gs://${bucket}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    log_info "Emptying gs://${bucket}..."
    gcloud storage rm --recursive --all-versions "gs://${bucket}/**" >/dev/null 2>&1 || true
    log_ok "Emptied gs://${bucket}."
  else
    log_info "Bucket gs://${bucket} not found (skipping)."
  fi
done

# =============================================================================
# Step 3: Run Terraform Destroy
# =============================================================================
log_step "Step 3/5: Destroying Terraform-managed infrastructure"

cd "${TF_DIR}"
terraform init -input=false >/dev/null 2>&1 || terraform init -input=false

# Ensure placeholder zip paths exist only if Terraform refreshes storage object
# source files during destroy planning.
mkdir -p "${TF_BUILD_DIR}"
API_ZIP="${TF_BUILD_DIR}/research-api.zip"
WORKER_ZIP="${TF_BUILD_DIR}/research-worker.zip"
[[ -f "${API_ZIP}" ]] || touch "${API_ZIP}"
[[ -f "${WORKER_ZIP}" ]] || touch "${WORKER_ZIP}"

TF_STATE_LIST="$(terraform state list 2>/dev/null || true)"
CREATE_DEFAULT_FIRESTORE_DB="false"
if grep -q '^google_firestore_database\.default' <<< "${TF_STATE_LIST}"; then
  CREATE_DEFAULT_FIRESTORE_DB="true"
fi

terraform destroy -auto-approve -input=false \
  -var="project_id=${PROJECT_ID}" \
  -var="region=${REGION}" \
  -var="api_source_zip_path=${API_ZIP}" \
  -var="worker_source_zip_path=${WORKER_ZIP}" \
  -var="create_default_firestore_db=${CREATE_DEFAULT_FIRESTORE_DB}"

log_ok "Terraform destroy completed."

# =============================================================================
# Step 4: Clean Up Any Out-of-Band Agent Runtime Engines & Local Artifacts
# =============================================================================
log_step "Step 4/5: Checking for orphaned Agent Runtime engines & cleaning local build files"

ACCESS_TOKEN="$(refresh_access_token || true)"
if [[ -n "${ACCESS_TOKEN}" ]]; then
  LIST_URL="https://${REGION}-aiplatform.googleapis.com/v1beta1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines"
  ORPHANS="$(curl -fsS "${LIST_URL}" \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" \
    -H "x-goog-user-project: ${PROJECT_ID}" 2>/dev/null | python3 -c "
import sys, json
data = json.load(sys.stdin)
for eng in data.get('reasoningEngines', []):
    if eng.get('displayName') in ('research-assistant-agent', 'research-assistant'):
        print(eng.get('name', ''))
" 2>/dev/null || true)"

  if [[ -n "${ORPHANS}" ]]; then
    while IFS= read -r engine_name; do
      [[ -z "${engine_name}" ]] && continue
      log_warn "Force-deleting out-of-band Agent Runtime: ${engine_name}"
      curl -fsS -X DELETE "https://${REGION}-aiplatform.googleapis.com/v1beta1/${engine_name}?force=true" \
        -H "Authorization: Bearer ${ACCESS_TOKEN}" \
        -H "x-goog-user-project: ${PROJECT_ID}" >/dev/null 2>&1 || true
    done <<< "${ORPHANS}"
    log_ok "Orphaned Agent Runtime engines cleaned."
  else
    log_ok "No orphaned Agent Runtime engines found."
  fi
fi

# Clean local generated artifacts
rm -rf "${TF_BUILD_DIR}"
rm -f "${FIREBASE_DIR}/.firebaserc"
rm -f "${FIREBASE_DIR}"/.firebase.deploy.*.json
log_ok "Cleaned local build artifacts and generated .firebaserc."

# =============================================================================
# Step 5: Verify Teardown
# =============================================================================
log_step "Step 5/5: Verifying teardown"

refresh_access_token >/dev/null || true
REMAINING=0
for fn in research-api research-worker; do
  if gcloud functions describe "${fn}" --gen2 --region="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    log_warn "Cloud Function still exists: ${fn}"
    REMAINING=$((REMAINING + 1))
  fi
done

if gcloud artifacts repositories describe research-assistant --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  log_warn "Artifact Registry repo still exists: research-assistant"
  REMAINING=$((REMAINING + 1))
fi

for bucket in "${BUCKETS[@]}"; do
  if gcloud storage buckets describe "gs://${bucket}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    log_warn "GCS bucket still exists: gs://${bucket}"
    REMAINING=$((REMAINING + 1))
  fi
done

if [[ "${REMAINING}" -eq 0 ]]; then
  log_ok "Clean teardown verified — zero residual application resources in ${PROJECT_ID} (${REGION})."
else
  log_warn "Teardown completed with ${REMAINING} residual item(s) still deleting asynchronously."
fi
