data "google_project" "current" {
  project_id = var.project_id

  depends_on = [google_project_service.bootstrap]
}

locals {
  agent_runtime_sa_roles = [
    "roles/aiplatform.user",
    "roles/aiplatform.sessionUser",
    "roles/aiplatform.memoryUser",
    "roles/datastore.user",
    "roles/dlp.user",
    "roles/storage.objectAdmin",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/artifactregistry.reader",
    "roles/serviceusage.serviceUsageConsumer",
  ]

  api_fn_sa_roles = [
    "roles/datastore.user",
    "roles/dlp.user",
    "roles/storage.objectAdmin",
    "roles/iam.serviceAccountTokenCreator",
    "roles/cloudtasks.enqueuer",
    "roles/aiplatform.user",
    "roles/aiplatform.memoryViewer",
    "roles/cloudtrace.user",
    "roles/cloudtrace.agent",
    "roles/logging.viewer",
    "roles/logging.logWriter",
    "roles/monitoring.viewer",
    "roles/monitoring.metricWriter",
    "roles/serviceusage.serviceUsageConsumer",
  ]

  worker_fn_sa_roles = [
    "roles/aiplatform.user",
    "roles/aiplatform.sessionUser",
    "roles/aiplatform.memoryUser",
    "roles/datastore.user",
    "roles/dlp.user",
    "roles/storage.objectAdmin",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/serviceusage.serviceUsageConsumer",
  ]
}

# ---------------------------------------------------------------------------
# 1. Agent Runtime Service Account
# ---------------------------------------------------------------------------
resource "google_service_account" "agent_runtime_sa" {
  account_id   = "research-agent-runtime"
  display_name = "Research Assistant Agent Runtime SA"
  description  = "Runtime identity for the ADK v2 multi-agent workflow on Vertex AI Agent Runtime."
  project      = var.project_id

  depends_on = [google_project_service.services]
}

resource "google_project_iam_member" "agent_runtime_sa_roles" {
  for_each = toset(local.agent_runtime_sa_roles)

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.agent_runtime_sa.email}"

  depends_on = [google_project_service.services]
}

# Grant Vertex AI service agent permissions required to pull container images
# and emit telemetry during Agent Runtime deployment.
resource "google_project_iam_member" "vertex_sa_roles" {
  for_each = toset([
    "roles/artifactregistry.reader",
    "roles/storage.objectViewer",
    "roles/logging.logWriter",
    "roles/cloudtrace.agent",
  ])

  project = var.project_id
  role    = each.value
  member  = google_project_service_identity.vertex_sa.member

  depends_on = [google_project_service.services]
}

# Grant Vertex AI Reasoning Engine (Agent Runtime) service agent permissions
# to pull prebuilt container images from Artifact Registry and act as our
# custom agent_runtime_sa identity.
resource "google_project_iam_member" "vertex_re_sa_roles" {
  for_each = toset([
    "roles/artifactregistry.reader",
    "roles/storage.objectViewer",
    "roles/logging.logWriter",
    "roles/cloudtrace.agent",
  ])

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"

  depends_on = [google_project_service.services]
}

resource "google_service_account_iam_member" "vertex_re_act_as_agent_runtime_sa" {
  service_account_id = google_service_account.agent_runtime_sa.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"

  depends_on = [google_project_service.services]
}

# Allow default Compute Engine SA to build Cloud Functions 2nd gen and Cloud Build images.
resource "google_project_iam_member" "default_compute_cloudbuild" {
  project = var.project_id
  role    = "roles/cloudbuild.builds.builder"
  member  = "serviceAccount:${data.google_project.current.number}-compute@developer.gserviceaccount.com"

  depends_on = [google_project_service.services]
}

# ---------------------------------------------------------------------------
# 2. Public API Cloud Function Service Account (research-api)
# ---------------------------------------------------------------------------
resource "google_service_account" "api_fn_sa" {
  account_id   = "research-api-fn"
  display_name = "Research Assistant API Function SA"
  description  = "Least-privilege SA for the public research-api 2nd-gen Cloud Function."
  project      = var.project_id

  depends_on = [google_project_service.services]
}

resource "google_project_iam_member" "api_fn_sa_roles" {
  for_each = toset(local.api_fn_sa_roles)

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.api_fn_sa.email}"

  depends_on = [google_project_service.services]
}

# Allow research-api SA to sign its own V4 GCS signed URLs via IAM signBlob.
resource "google_service_account_iam_member" "api_fn_self_token_creator" {
  service_account_id = google_service_account.api_fn_sa.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${google_service_account.api_fn_sa.email}"
}

# ---------------------------------------------------------------------------
# 3. Private Worker Cloud Function Service Account (research-worker)
# ---------------------------------------------------------------------------
resource "google_service_account" "worker_fn_sa" {
  account_id   = "research-worker-fn"
  display_name = "Research Assistant Worker Function SA"
  description  = "Least-privilege SA for the private async research-worker 2nd-gen Cloud Function."
  project      = var.project_id

  depends_on = [google_project_service.services]
}

resource "google_project_iam_member" "worker_fn_sa_roles" {
  for_each = toset(local.worker_fn_sa_roles)

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.worker_fn_sa.email}"

  depends_on = [google_project_service.services]
}

# ---------------------------------------------------------------------------
# 4. Cloud Tasks OIDC Worker Invoker Service Account
# ---------------------------------------------------------------------------
resource "google_service_account" "worker_invoker_sa" {
  account_id   = "research-worker-invoker"
  display_name = "Research Assistant Cloud Tasks Worker Invoker SA"
  description  = "Dedicated OIDC identity used exclusively by Cloud Tasks to invoke the private research-worker function."
  project      = var.project_id

  depends_on = [google_project_service.services]
}

# Allow research-api SA to act as worker_invoker_sa when enqueuing Cloud Tasks
# with an OIDC token targeting research-worker.
resource "google_service_account_iam_member" "api_act_as_worker_invoker" {
  service_account_id = google_service_account.worker_invoker_sa.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.api_fn_sa.email}"
}
