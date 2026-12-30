#!/usr/bin/env bash
# =============================================================================
# deploy.sh — Full-Stack GCP + Vertex AI Agent Runtime + Firebase Deployment
# Powered cleanly by Application Default Credentials (ADC) — no interactive
# `gcloud auth login` or `firebase login` required.
# Project: AI Research Assistant (aiin5days-research-assistant)
# =============================================================================
set -euo pipefail

export CLOUDSDK_CORE_DISABLE_PROMPTS=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${SCRIPT_DIR}"
TF_DIR="${REPO_ROOT}/infra/terraform"
TF_BUILD_DIR="${TF_DIR}/build"
FIREBASE_DIR="${REPO_ROOT}/infra/firebase"

# Defaults (overridable via env vars, gcloud config, or CLI flags)
PROJECT_ID="${GCP_PROJECT_ID:-}"
REGION="${GCP_REGION:-us-central1}"
SKIP_ADC_CHECK=false
SKIP_WEB=false
SKIP_AGENT_BUILD=false

# Pretty output helpers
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
Usage: ./deploy.sh [OPTIONS]

Deploys the AI Research Assistant end-to-end on Google Cloud & Firebase using ADC:
  1. Preflight checks (CLI tools + GCP ADC authentication)
  2. Package 2nd-gen Python Cloud Functions (research-api, research-worker)
  3. Bootstrap core GCP APIs, IAM, Artifact Registry, and Storage via Terraform
  4. Build & push ADK v2 multi-agent Docker image to Artifact Registry via Cloud Build
  5. Apply full Terraform IaC (Vertex AI Agent Runtime + Memory Bank, Cloud Tasks,
     Cloud Functions, Firestore, Firebase Hosting site, Cloud Monitoring dashboard)
  6. Build React SPA (web/) and deploy to Firebase Hosting + Firestore Rules via REST API
  7. Run live /api/health verification and print endpoints

Options:
  --project <PROJECT_ID>  Target GCP project ID (or set GCP_PROJECT_ID / gcloud config project)
  --region <REGION>       Target GCP region (default: ${REGION})
  --skip-adc-check        Skip interactive gcloud ADC check (for CI/WIF environments)
  --skip-agent-build      Skip Cloud Build Docker build (reuses existing/latest image)
  --skip-web              Skip React SPA build & Firebase Hosting deploy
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
    --skip-adc-check)
      SKIP_ADC_CHECK=true
      shift
      ;;
    --skip-agent-build)
      SKIP_AGENT_BUILD=true
      shift
      ;;
    --skip-web)
      SKIP_WEB=true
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

# Fetch a fresh OAuth2 access token from ADC (falling back to gcloud CLI auth in CI/WIF)
# and wire it into CLOUDSDK_AUTH_ACCESS_TOKEN so all gcloud subcommands work with ADC alone.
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

# Portable SHA-256 helper (macOS shasum vs Linux sha256sum)
compute_sha256() {
  local file="$1"
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "${file}" | awk '{print $1}'
  elif command -v sha256sum >/dev/null 2>&1; then
    sha256sum "${file}" | awk '{print $1}'
  else
    python3 -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "${file}"
  fi
}

# Portable zip helper for Cloud Functions 2nd gen source directories
package_function() {
  local src_dir="$1"
  local out_zip="$2"
  if [[ ! -d "${src_dir}" ]]; then
    log_err "Function directory not found: ${src_dir}"
    exit 1
  fi
  rm -f "${out_zip}"
  (
    cd "${src_dir}"
    zip -rq "${out_zip}" . \
      -x "*.pyc" \
      -x "*__pycache__/*" \
      -x ".venv/*" \
      -x ".pytest_cache/*" \
      -x ".ruff_cache/*" \
      -x "tests/*" \
      -x ".DS_Store"
  )
}

# =============================================================================
# Step 1: Preflight Checks
# =============================================================================
log_step "Step 1/7: Preflight checks (Project: ${PROJECT_ID}, Region: ${REGION})"

REQUIRED_BINS=(gcloud terraform python3 node npm zip curl)
MISSING_BINS=()
for bin in "${REQUIRED_BINS[@]}"; do
  if ! command -v "${bin}" >/dev/null 2>&1; then
    MISSING_BINS+=("${bin}")
  fi
done

if [[ ${#MISSING_BINS[@]} -gt 0 ]]; then
  log_err "Missing required CLI tools: ${MISSING_BINS[*]}"
  log_err "Please install them and ensure they are on PATH before re-running."
  exit 1
fi

TF_VER="$(terraform version -json 2>/dev/null | python3 -c 'import sys,json; print(json.load(sys.stdin).get("terraform_version",""))' 2>/dev/null || terraform version | head -n1)"
if command -v uv >/dev/null 2>&1; then
  log_ok "CLI tools verified: gcloud, terraform (${TF_VER}), uv, python3, node, npm, zip"
else
  log_ok "CLI tools verified: gcloud, terraform (${TF_VER}), python3, node, npm, zip"
  log_warn "'uv' not found on PATH (optional for deploy.sh, required for local Python dev/tests)."
fi

# Verify Application Default Credentials (ADC) or CI credentials
if [[ "${SKIP_ADC_CHECK}" == "false" && -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]]; then
  if ! refresh_access_token >/dev/null; then
    log_err "Application Default Credentials (ADC) are missing or expired."
    log_err "Terraform, gcloud, and Firebase REST deployment require valid ADC."
    printf "\nRun the following commands to authenticate, then re-run ./deploy.sh:\n\n" >&2
    printf "  gcloud auth application-default login\n" >&2
    printf "  gcloud auth application-default set-quota-project %s\n\n" "${PROJECT_ID}" >&2
    exit 1
  fi
  log_ok "Application Default Credentials (ADC) verified (CLOUDSDK_AUTH_ACCESS_TOKEN active)."
else
  refresh_access_token >/dev/null || true
  log_info "Using non-interactive/WIF credentials (ADC interactive check skipped)."
fi

# Ensure bootstrap APIs are enabled before Terraform reads project metadata
log_info "Ensuring Service Usage and Cloud Resource Manager APIs are enabled..."
gcloud services enable serviceusage.googleapis.com cloudresourcemanager.googleapis.com \
  --project="${PROJECT_ID}" --quiet

# =============================================================================
# Step 2: Package 2nd-Gen Cloud Functions (functions/api & functions/worker)
# =============================================================================
log_step "Step 2/7: Packaging 2nd-gen Cloud Functions"

mkdir -p "${TF_BUILD_DIR}"
API_ZIP="${TF_BUILD_DIR}/research-api.zip"
WORKER_ZIP="${TF_BUILD_DIR}/research-worker.zip"

package_function "${REPO_ROOT}/functions/api" "${API_ZIP}"
package_function "${REPO_ROOT}/functions/worker" "${WORKER_ZIP}"

API_SHA="$(compute_sha256 "${API_ZIP}")"
WORKER_SHA="$(compute_sha256 "${WORKER_ZIP}")"

log_ok "Packaged research-api.zip    (sha256: ${API_SHA:0:12}...)"
log_ok "Packaged research-worker.zip (sha256: ${WORKER_SHA:0:12}...)"

# =============================================================================
# Step 3: Terraform Init & Bootstrap Core Infra (APIs, IAM, Artifact Registry)
# =============================================================================
log_step "Step 3/7: Bootstrapping GCP APIs, IAM, Storage, and Artifact Registry"

cd "${TF_DIR}"
terraform init -input=false

terraform apply -auto-approve -input=false \
  -var="project_id=${PROJECT_ID}" \
  -var="region=${REGION}" \
  -target=google_project_service.bootstrap \
  -target=google_project_service.services \
  -target=google_project_service_identity.vertex_sa \
  -target=google_service_account.agent_runtime_sa \
  -target=google_project_iam_member.agent_runtime_sa_roles \
  -target=google_project_iam_member.vertex_sa_roles \
  -target=google_project_iam_member.vertex_re_sa_roles \
  -target=google_service_account_iam_member.vertex_re_act_as_agent_runtime_sa \
  -target=google_project_iam_member.default_compute_cloudbuild \
  -target=google_artifact_registry_repository.research_assistant \
  -target=google_artifact_registry_repository_iam_member.agent_runtime_reader \
  -target=google_artifact_registry_repository_iam_member.vertex_sa_reader \
  -target=google_artifact_registry_repository_iam_member.vertex_re_sa_reader \
  -target=google_storage_bucket.research_reports \
  -target=google_storage_bucket.functions_source \
  -target=google_storage_bucket.agent_staging

log_ok "Core APIs, Artifact Registry, IAM, and GCS buckets ready."

# Detect if the '(default)' Firestore Native DB already exists outside Terraform state
# (checked after firestore.googleapis.com has been enabled in Step 3).
# Note: capture `terraform state list` into a variable to avoid SIGPIPE under `set -o pipefail`.
refresh_access_token >/dev/null
TF_STATE_LIST="$(terraform state list 2>/dev/null || true)"
CREATE_DEFAULT_FIRESTORE_DB="true"
if ! grep -q '^google_firestore_database\.default' <<< "${TF_STATE_LIST}"; then
  if gcloud firestore databases describe --database="(default)" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    log_warn "Firestore '(default)' database already exists in ${PROJECT_ID}; leaving existing database unmanaged by Terraform."
    CREATE_DEFAULT_FIRESTORE_DB="false"
  fi
fi

# =============================================================================
# Step 4: Build & Push ADK v2 Multi-Agent Container Image (agent/)
# =============================================================================
# Use a unique immutable tag per build so Agent Runtime always rolls out a fresh revision
GIT_SHA="$(git -C "${REPO_ROOT}" rev-parse --short HEAD 2>/dev/null || echo "local")"
IMAGE_TAG="${GIT_SHA}-$(date +%Y%m%d%H%M%S)"
AR_REPO="${REGION}-docker.pkg.dev/${PROJECT_ID}/research-assistant"
AGENT_IMAGE_URI="${AR_REPO}/research-agent:${IMAGE_TAG}"
AGENT_LATEST_URI="${AR_REPO}/research-agent:latest"

if [[ "${SKIP_AGENT_BUILD}" == "false" ]]; then
  log_step "Step 4/7: Building & pushing agent/ Docker image via Cloud Build"
  log_info "Target image: ${AGENT_IMAGE_URI}"
  refresh_access_token >/dev/null
  gcloud builds submit "${REPO_ROOT}/agent" \
    --project="${PROJECT_ID}" \
    --region="${REGION}" \
    --tag="${AGENT_IMAGE_URI}" \
    --quiet
  gcloud artifacts docker tags add "${AGENT_IMAGE_URI}" "${AGENT_LATEST_URI}" --quiet || true
  log_ok "Pushed ${AGENT_IMAGE_URI} (also tagged :latest)"
else
  log_step "Step 4/7: Skipping agent Docker build (--skip-agent-build)"
  if grep -q '^google_vertex_ai_reasoning_engine\.research_agent$' <<< "${TF_STATE_LIST}"; then
    log_info "Existing Agent Runtime detected in Terraform state; preserving deployed container image."
  else
    log_info "Reusing ${AGENT_LATEST_URI} for initial Agent Runtime creation."
  fi
  AGENT_IMAGE_URI="${AGENT_LATEST_URI}"
fi

# =============================================================================
# Step 5: Full Terraform Apply + Agent Runtime Container Rollout
# =============================================================================
log_step "Step 5/7: Applying full Terraform infrastructure"

# Handle pre-enabled Firebase project / hosting site idempotently (e.g. after
# accepting Firebase Terms of Service in Firebase Console).
TF_STATE_LIST="$(terraform state list 2>/dev/null || true)"
if ! grep -q '^google_firebase_project\.default$' <<< "${TF_STATE_LIST}"; then
  ACCESS_TOKEN="$(refresh_access_token)"
  if curl -fsS "https://firebase.googleapis.com/v1beta1/projects/${PROJECT_ID}" \
      -H "Authorization: Bearer ${ACCESS_TOKEN}" \
      -H "x-goog-user-project: ${PROJECT_ID}" >/dev/null 2>&1; then
    log_info "Firebase project '${PROJECT_ID}' already enabled; importing into Terraform state..."
    terraform import -input=false \
      -var="project_id=${PROJECT_ID}" \
      -var="region=${REGION}" \
      google_firebase_project.default "projects/${PROJECT_ID}" || true
  fi
fi

EXPECTED_SITE_ID="${FIREBASE_HOSTING_SITE_ID:-${PROJECT_ID}-research}"
TF_STATE_LIST="$(terraform state list 2>/dev/null || true)"
if ! grep -q '^google_firebase_hosting_site\.research_app$' <<< "${TF_STATE_LIST}"; then
  ACCESS_TOKEN="$(refresh_access_token)"
  if curl -fsS "https://firebasehosting.googleapis.com/v1beta1/projects/${PROJECT_ID}/sites/${EXPECTED_SITE_ID}" \
      -H "Authorization: Bearer ${ACCESS_TOKEN}" \
      -H "x-goog-user-project: ${PROJECT_ID}" >/dev/null 2>&1; then
    log_info "Firebase Hosting site '${EXPECTED_SITE_ID}' already exists; importing into Terraform state..."
    terraform import -input=false \
      -var="project_id=${PROJECT_ID}" \
      -var="region=${REGION}" \
      google_firebase_hosting_site.research_app "projects/${PROJECT_ID}/sites/${EXPECTED_SITE_ID}" || true
  fi
fi

TF_STATE_LIST="$(terraform state list 2>/dev/null || true)"
AGENT_ALREADY_IN_STATE=false
if grep -q '^google_vertex_ai_reasoning_engine\.research_agent$' <<< "${TF_STATE_LIST}"; then
  AGENT_ALREADY_IN_STATE=true
fi

terraform apply -auto-approve -input=false \
  -var="project_id=${PROJECT_ID}" \
  -var="region=${REGION}" \
  -var="agent_image_uri=${AGENT_IMAGE_URI}" \
  -var="api_source_zip_path=${API_ZIP}" \
  -var="api_source_sha256=${API_SHA}" \
  -var="worker_source_zip_path=${WORKER_ZIP}" \
  -var="worker_source_sha256=${WORKER_SHA}" \
  -var="create_default_firestore_db=${CREATE_DEFAULT_FIRESTORE_DB}"

AGENT_RUNTIME_RESOURCE_NAME="$(terraform output -raw agent_runtime_resource_name)"
AGENT_RUNTIME_ID="$(terraform output -raw agent_runtime_id)"
API_FUNCTION_URL="$(terraform output -raw api_function_url)"
WORKER_FUNCTION_URL="$(terraform output -raw worker_function_url)"
FIREBASE_SITE_ID="$(terraform output -raw firebase_hosting_site_id)"
WEB_APP_URL="$(terraform output -raw web_app_url)"
CLOUD_TRACE_URL="$(terraform output -raw cloud_trace_url)"
CLOUD_MONITORING_URL="$(terraform output -raw cloud_monitoring_dashboard_url)"

# Because Agent Runtime ignores spec[0].container_spec and spec[0].deployment_spec
# in Terraform lifecycle to prevent state drift, roll out the freshly built container
# image AND ensure ENABLE_CLOUD_DLP=true is present in deploymentSpec.env on updates.
if [[ "${AGENT_ALREADY_IN_STATE}" == "true" && "${SKIP_AGENT_BUILD}" == "false" ]]; then
  log_info "Updating existing Vertex AI Agent Runtime container image to ${AGENT_IMAGE_URI}..."
  ACCESS_TOKEN="$(refresh_access_token)"
  CURRENT_ENGINE_JSON="$(curl -fsS "https://${REGION}-aiplatform.googleapis.com/v1beta1/${AGENT_RUNTIME_RESOURCE_NAME}" \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" \
    -H "x-goog-user-project: ${PROJECT_ID}")"
  PATCH_PAYLOAD="$(printf '%s' "${CURRENT_ENGINE_JSON}" | python3 -c '
import json, sys
img = sys.argv[1]
eng = json.load(sys.stdin)
dep = dict(eng.get("spec", {}).get("deploymentSpec", {}))
env_list = list(dep.get("env", []))
env_map = {e["name"]: e["value"] for e in env_list if isinstance(e, dict) and "name" in e}
env_map["ENABLE_CLOUD_DLP"] = "true"
dep["env"] = [{"name": k, "value": v} for k, v in env_map.items()]
print(json.dumps({
    "spec": {
        "containerSpec": {"imageUri": img, "port": 8080},
        "deploymentSpec": dep,
    }
}))
' "${AGENT_IMAGE_URI}")"
  PATCH_URL="https://${REGION}-aiplatform.googleapis.com/v1beta1/${AGENT_RUNTIME_RESOURCE_NAME}?updateMask=spec.containerSpec,spec.deploymentSpec.env"
  OP_JSON="$(curl -fsS -X PATCH "${PATCH_URL}" \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" \
    -H "x-goog-user-project: ${PROJECT_ID}" \
    -H "Content-Type: application/json" \
    -d "${PATCH_PAYLOAD}")"
  OP_NAME="$(printf '%s' "${OP_JSON}" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("name",""))' 2>/dev/null || true)"
  if [[ -n "${OP_NAME}" ]]; then
    log_info "Waiting for Agent Runtime update operation: ${OP_NAME}"
    for _ in $(seq 1 60); do
      ACCESS_TOKEN="$(refresh_access_token)"
      OP_STATUS="$(curl -fsS "https://${REGION}-aiplatform.googleapis.com/v1beta1/${OP_NAME}" \
        -H "Authorization: Bearer ${ACCESS_TOKEN}" \
        -H "x-goog-user-project: ${PROJECT_ID}")"
      IS_DONE="$(printf '%s' "${OP_STATUS}" | python3 -c 'import sys,json; d=json.load(sys.stdin); print("true" if d.get("done") else "false")')"
      if [[ "${IS_DONE}" == "true" ]]; then
        HAS_ERR="$(printf '%s' "${OP_STATUS}" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d.get("error",{}).get("message",""))')"
        if [[ -n "${HAS_ERR}" ]]; then
          log_err "Agent Runtime update failed: ${HAS_ERR}"
          exit 1
        fi
        log_ok "Agent Runtime container updated cleanly."
        break
      fi
      sleep 10
    done
  fi
fi

log_ok "Terraform infrastructure provisioned."

# =============================================================================
# Step 6: Build React SPA (web/) & Deploy to Firebase Hosting via ADC REST API
# =============================================================================
if [[ "${SKIP_WEB}" == "false" ]]; then
  log_step "Step 6/7: Building React SPA and deploying to Firebase Hosting & Firestore Rules (ADC REST API)"

  cd "${REPO_ROOT}/web"
  if [[ -f package-lock.json ]]; then
    npm ci
  else
    npm install
  fi
  npm run build

  # Generate local .firebaserc matching Terraform outputs (for optional CLI usage)
  cat > "${FIREBASE_DIR}/.firebaserc" <<EOF
{
  "projects": {
    "default": "${PROJECT_ID}"
  },
  "targets": {
    "${PROJECT_ID}": {
      "hosting": {
        "research-app": [
          "${FIREBASE_SITE_ID}"
        ]
      }
    }
  }
}
EOF

  ACCESS_TOKEN="$(refresh_access_token)"

  # Deploy static bundle + ServingConfig (/api/** -> Cloud Run research-api, ** -> /index.html)
  # directly via Firebase Hosting REST API v1beta1 using the ADC Bearer token.
  python3 - "${PROJECT_ID}" "${REGION}" "${FIREBASE_SITE_ID}" "${REPO_ROOT}/web/dist" "${FIREBASE_DIR}/firebase.json" "${FIREBASE_DIR}/firestore.rules" "${ACCESS_TOKEN}" <<'PYEOF'
import gzip
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import urllib.parse

project_id, region, site_id, dist_dir, fb_json_path, rules_path, token = sys.argv[1:8]


def api_request(method: str, url: str, body=None, content_type: str = "application/json", quota_project: str = ""):
    cmd = ["curl", "-sS", "-X", method, "-w", "\n%{http_code}", "-H", f"Authorization: Bearer {token}"]
    if quota_project:
        cmd += ["-H", f"x-goog-user-project: {quota_project}"]
    tmp_path = None
    try:
        if body is not None:
            cmd += ["-H", f"Content-Type: {content_type}"]
            raw_bytes = bytes(body) if isinstance(body, (bytes, bytearray)) else json.dumps(body).encode("utf-8")
            with tempfile.NamedTemporaryFile(delete=False) as tf:
                tf.write(raw_bytes)
                tmp_path = tf.name
            cmd += ["--data-binary", f"@{tmp_path}"]
        cmd.append(url)
        res = subprocess.run(cmd, capture_output=True, check=False)
        if res.returncode != 0:
            raise SystemExit(f"curl failed ({res.returncode}) {method} {url}: {res.stderr.decode('utf-8', errors='replace')}")
        out = res.stdout.decode("utf-8", errors="replace")
        body_text, _, code_str = out.rpartition("\n")
        status_code = int(code_str.strip()) if code_str.strip().isdigit() else 0
        if status_code < 200 or status_code >= 300:
            raise SystemExit(f"HTTP {status_code} {method} {url}: {body_text}")
        return json.loads(body_text) if body_text.strip() else {}
    finally:
        if tmp_path:
            pathlib.Path(tmp_path).unlink(missing_ok=True)


# 1. Build ServingConfig from infra/firebase/firebase.json
fb_cfg = json.loads(pathlib.Path(fb_json_path).read_text())
hosting_cfg = fb_cfg.get("hosting", {})

serving_headers = []
for h in hosting_cfg.get("headers", []):
    hdr_map = {item["key"]: item["value"] for item in h.get("headers", [])}
    serving_headers.append({"glob": h["source"], "headers": hdr_map})

serving_rewrites = []
for rw in hosting_cfg.get("rewrites", []):
    entry = {"glob": rw["source"]}
    if "run" in rw:
        run_cfg = dict(rw["run"])
        run_cfg["region"] = region
        entry["run"] = run_cfg
    elif "destination" in rw:
        entry["path"] = rw["destination"]
    serving_rewrites.append(entry)

base_url = "https://firebasehosting.googleapis.com/v1beta1"
version = api_request(
    "POST",
    f"{base_url}/sites/{site_id}/versions",
    body={"config": {"headers": serving_headers, "rewrites": serving_rewrites}},
    quota_project=project_id,
)
version_name = version["name"]
print(f"[INFO]  Created Firebase Hosting version: {version_name}")

# 2. Gzip & hash all files in web/dist
dist_root = pathlib.Path(dist_dir)
files_map = {}
blobs_by_hash = {}
for path in sorted(dist_root.rglob("*")):
    if not path.is_file():
        continue
    rel = "/" + path.relative_to(dist_root).as_posix()
    gz_bytes = gzip.compress(path.read_bytes(), compresslevel=9, mtime=0)
    digest = hashlib.sha256(gz_bytes).hexdigest()
    files_map[rel] = digest
    blobs_by_hash[digest] = gz_bytes

populate = api_request(
    "POST",
    f"{base_url}/{version_name}:populateFiles",
    body={"files": files_map},
    quota_project=project_id,
)
required_hashes = populate.get("uploadRequiredHashes", [])
upload_url = populate.get("uploadUrl", "")
print(f"[INFO]  Uploading {len(required_hashes)}/{len(files_map)} static assets to Firebase Hosting...")

# 3. Upload gzipped file blobs
for digest in required_hashes:
    api_request(
        "POST",
        f"{upload_url}/{digest}",
        body=blobs_by_hash[digest],
        content_type="application/octet-stream",
    )

# 4. Finalize version
api_request(
    "PATCH",
    f"{base_url}/{version_name}?update_mask=status",
    body={"status": "FINALIZED"},
    quota_project=project_id,
)

# 5. Release version to live channel
rel_q = urllib.parse.urlencode({"versionName": version_name})
release = api_request(
    "POST",
    f"{base_url}/sites/{site_id}/releases?{rel_q}",
    body={},
    quota_project=project_id,
)
print(f"[OK]    Released Firebase Hosting version: {release.get('name', version_name)}")

# 6. Deploy Firestore security rules via Firebase Rules REST API
rules_src = pathlib.Path(rules_path).read_text()
rules_base = f"https://firebaserules.googleapis.com/v1/projects/{project_id}"
try:
    ruleset = api_request(
        "POST",
        f"{rules_base}/rulesets",
        body={"source": {"files": [{"name": "firestore.rules", "content": rules_src}]}},
        quota_project=project_id,
    )
    ruleset_name = ruleset["name"]
    release_name = f"projects/{project_id}/releases/cloud.firestore"
    try:
        api_request(
            "PATCH",
            f"https://firebaserules.googleapis.com/v1/{release_name}",
            body={"release": {"name": release_name, "rulesetName": ruleset_name}},
            quota_project=project_id,
        )
    except SystemExit:
        api_request(
            "POST",
            f"{rules_base}/releases",
            body={"name": release_name, "rulesetName": ruleset_name},
            quota_project=project_id,
        )
    print(f"[OK]    Deployed Firestore security rules: {ruleset_name}")
except SystemExit as rules_err:
    print(f"[WARN]  Skipped Firestore rules update: {rules_err}")
PYEOF

  log_ok "React SPA deployed to ${WEB_APP_URL}"
else
  log_step "Step 6/7: Skipping React SPA & Firebase Hosting deploy (--skip-web)"
fi

# =============================================================================
# Step 7: Live Health Check & Summary
# =============================================================================
log_step "Step 7/7: Running live health verification"

HEALTH_OK=false
HEALTH_URL="${WEB_APP_URL}/api/health"
if [[ "${SKIP_WEB}" == "true" ]]; then
  HEALTH_URL="${API_FUNCTION_URL}/api/health"
fi

for attempt in 1 2 3 4 5 6; do
  if RESPONSE="$(curl -fsS --max-time 20 "${HEALTH_URL}" 2>/dev/null)"; then
    log_ok "Health check passed (${HEALTH_URL}): ${RESPONSE}"
    HEALTH_OK=true
    break
  fi
  log_info "Waiting for service warm-up / CDN propagation (attempt ${attempt}/6)..."
  sleep 5
done

if [[ "${HEALTH_OK}" == "false" ]]; then
  log_warn "Health check via ${HEALTH_URL} did not return 200 yet; checking direct API URL..."
  if DIRECT_RESP="$(curl -fsS --max-time 20 "${API_FUNCTION_URL}/api/health" 2>/dev/null)"; then
    log_ok "Direct API health check passed: ${DIRECT_RESP}"
  else
    log_warn "Health endpoint still warming up. Check Cloud Logging for research-api."
  fi
fi

cat <<EOF

===============================================================================
  AI Research Assistant — Deployment Complete
===============================================================================
  Web App (Firebase Hosting):  ${WEB_APP_URL}
  Public API Function:         ${API_FUNCTION_URL}
  Private Worker Function:     ${WORKER_FUNCTION_URL}
  Agent Runtime Resource:      ${AGENT_RUNTIME_RESOURCE_NAME}
  Agent Runtime ID:            ${AGENT_RUNTIME_ID}
  Model:                       Vertex AI Gemini 4 Helium (gemini-helium @ global)
  Cloud Trace Explorer:        ${CLOUD_TRACE_URL}
  Cloud Monitoring Dashboard:  ${CLOUD_MONITORING_URL}
===============================================================================
EOF
