locals {
  api_zip_path    = var.api_source_zip_path != "" ? var.api_source_zip_path : "${path.module}/build/research-api.zip"
  worker_zip_path = var.worker_source_zip_path != "" ? var.worker_source_zip_path : "${path.module}/build/research-worker.zip"

  api_zip_hash    = var.api_source_sha256 != "" ? var.api_source_sha256 : (fileexists(local.api_zip_path) ? filesha256(local.api_zip_path) : "unbuilt")
  worker_zip_hash = var.worker_source_sha256 != "" ? var.worker_source_sha256 : (fileexists(local.worker_zip_path) ? filesha256(local.worker_zip_path) : "unbuilt")

  common_function_env = {
    GCP_PROJECT_ID              = var.project_id
    GCP_REGION                  = var.region
    GEMINI_MODEL_LOCATION       = var.gemini_model_location
    GEMINI_MODEL_ID             = var.gemini_model_id
    GOOGLE_GENAI_USE_VERTEXAI   = "TRUE"
    AGENT_RUNTIME_RESOURCE_NAME = local.agent_runtime_resource_name
    REPORTS_BUCKET_NAME         = google_storage_bucket.research_reports.name
    FIRESTORE_DATABASE          = "(default)"
    CLOUD_TASKS_QUEUE           = google_cloud_tasks_queue.research_jobs.name
    WORKER_INVOKER_SA           = google_service_account.worker_invoker_sa.email
    ENABLE_CLOUD_TRACE          = "true"
    ENABLE_CLOUD_DLP            = "true"
  }
}

# ---------------------------------------------------------------------------
# Packaged Cloud Function Source Archives
# ---------------------------------------------------------------------------
resource "google_storage_bucket_object" "worker_source" {
  name   = "functions/research-worker-${local.worker_zip_hash}.zip"
  bucket = google_storage_bucket.functions_source.name
  source = local.worker_zip_path
}

resource "google_storage_bucket_object" "api_source" {
  name   = "functions/research-api-${local.api_zip_hash}.zip"
  bucket = google_storage_bucket.functions_source.name
  source = local.api_zip_path
}

# ---------------------------------------------------------------------------
# 1. Private Async Research Worker (2nd-gen Cloud Function)
#    Invoked ONLY by Cloud Tasks via OIDC token (worker_invoker_sa).
# ---------------------------------------------------------------------------
resource "google_cloudfunctions2_function" "research_worker" {
  project     = var.project_id
  location    = var.region
  name        = "research-worker"
  description = "Private async worker executing deep research & amendment runs against Vertex AI Agent Runtime."
  labels      = var.labels

  build_config {
    runtime     = var.functions_runtime
    entry_point = "worker"

    source {
      storage_source {
        bucket = google_storage_bucket.functions_source.name
        object = google_storage_bucket_object.worker_source.name
      }
    }
  }

  service_config {
    available_memory                 = "2Gi"
    available_cpu                    = "2"
    timeout_seconds                  = var.worker_timeout_seconds
    min_instance_count               = 0
    max_instance_count               = 10
    max_instance_request_concurrency = 1
    ingress_settings                 = "ALLOW_ALL"
    all_traffic_on_latest_revision   = true
    service_account_email            = google_service_account.worker_fn_sa.email

    environment_variables = merge(local.common_function_env, {
      WORKER_FUNCTION_URL   = "https://${var.region}-${var.project_id}.cloudfunctions.net/research-worker"
      OTEL_SERVICE_NAME     = "research-worker"
      AGENT_INVOCATION_MODE = "passthrough"
      AGENT_TIMEOUT_SECONDS = tostring(max(60, var.worker_timeout_seconds - 30))
    })
  }

  depends_on = [
    google_project_service.services,
    google_project_iam_member.worker_fn_sa_roles,
    google_project_iam_member.default_compute_cloudbuild,
    google_vertex_ai_reasoning_engine.research_agent,
  ]
}

# Strictly private IAM binding: ONLY worker_invoker_sa (used by Cloud Tasks OIDC)
# is allowed to invoke research-worker.
resource "google_cloud_run_v2_service_iam_member" "worker_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloudfunctions2_function.research_worker.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.worker_invoker_sa.email}"
}

# ---------------------------------------------------------------------------
# 2. Public REST BFF API (2nd-gen Cloud Function)
#    Served behind Firebase Hosting /api/** rewrite.
# ---------------------------------------------------------------------------
resource "google_cloudfunctions2_function" "research_api" {
  project     = var.project_id
  location    = var.region
  name        = "research-api"
  description = "Public REST API BFF for the AI Research Assistant SPA (reports, amendments, PDFs, memory, observability)."
  labels      = var.labels

  build_config {
    runtime     = var.functions_runtime
    entry_point = "api"

    source {
      storage_source {
        bucket = google_storage_bucket.functions_source.name
        object = google_storage_bucket_object.api_source.name
      }
    }
  }

  service_config {
    available_memory                 = "1Gi"
    available_cpu                    = "1"
    timeout_seconds                  = 60
    min_instance_count               = 0
    max_instance_count               = 20
    max_instance_request_concurrency = 20
    ingress_settings                 = "ALLOW_ALL"
    all_traffic_on_latest_revision   = true
    service_account_email            = google_service_account.api_fn_sa.email

    environment_variables = merge(local.common_function_env, {
      # Use the exact Cloud Run service URI so Cloud Tasks OIDC audience matches.
      WORKER_FUNCTION_URL = google_cloudfunctions2_function.research_worker.service_config[0].uri
      OTEL_SERVICE_NAME   = "research-api"
    })
  }

  depends_on = [
    google_project_service.services,
    google_project_iam_member.api_fn_sa_roles,
    google_service_account_iam_member.api_act_as_worker_invoker,
    google_project_iam_member.default_compute_cloudbuild,
    google_cloudfunctions2_function.research_worker,
  ]
}

# Public HTTP access for the web app's /api/** endpoint via Firebase Hosting.
resource "google_cloud_run_v2_service_iam_member" "api_public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloudfunctions2_function.research_api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}
