output "project_id" {
  description = "GCP project ID."
  value       = var.project_id
}

output "region" {
  description = "Primary GCP region."
  value       = var.region
}

output "agent_runtime_resource_name" {
  description = "Canonical Vertex AI Agent Runtime resource name (projects/{project}/locations/{region}/reasoningEngines/{id})."
  value       = local.agent_runtime_resource_name
}

output "agent_runtime_id" {
  description = "Numeric/short Vertex AI Agent Runtime resource ID."
  value       = local.agent_runtime_id
}

output "agent_runtime_url" {
  description = "Vertex AI Agent Runtime service URL."
  value       = google_vertex_ai_reasoning_engine.research_agent.url
}

output "api_function_url" {
  description = "Public URL of the research-api 2nd-gen Cloud Function."
  value       = google_cloudfunctions2_function.research_api.service_config[0].uri
}

output "worker_function_url" {
  description = "Private Cloud Run URI of the research-worker 2nd-gen Cloud Function (OIDC audience for Cloud Tasks)."
  value       = google_cloudfunctions2_function.research_worker.service_config[0].uri
}

output "firebase_hosting_site_id" {
  description = "Firebase Hosting site ID serving the React SPA."
  value       = google_firebase_hosting_site.research_app.site_id
}

output "web_app_url" {
  description = "Live public Web App URL on Firebase Hosting."
  value       = "https://${google_firebase_hosting_site.research_app.site_id}.web.app"
}

output "reports_bucket_name" {
  description = "GCS bucket storing generated infographic PDF reports and ADK artifacts."
  value       = google_storage_bucket.research_reports.name
}

output "functions_source_bucket_name" {
  description = "GCS bucket storing packaged Cloud Functions source archives."
  value       = google_storage_bucket.functions_source.name
}

output "agent_staging_bucket_name" {
  description = "GCS bucket for Vertex AI Agent Runtime staging."
  value       = google_storage_bucket.agent_staging.name
}

output "artifact_registry_url" {
  description = "Artifact Registry Docker repository base URI."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.research_assistant.repository_id}"
}

output "cloud_tasks_queue_name" {
  description = "Cloud Tasks queue name for asynchronous research jobs."
  value       = google_cloud_tasks_queue.research_jobs.name
}

output "agent_runtime_sa_email" {
  description = "Service account email for Vertex AI Agent Runtime."
  value       = google_service_account.agent_runtime_sa.email
}

output "api_fn_sa_email" {
  description = "Service account email for research-api Cloud Function."
  value       = google_service_account.api_fn_sa.email
}

output "worker_fn_sa_email" {
  description = "Service account email for research-worker Cloud Function."
  value       = google_service_account.worker_fn_sa.email
}

output "worker_invoker_sa_email" {
  description = "Service account email used by Cloud Tasks OIDC to invoke research-worker."
  value       = google_service_account.worker_invoker_sa.email
}

output "cloud_trace_url" {
  description = "Direct link to Cloud Trace explorer for this project."
  value       = "https://console.cloud.google.com/traces/list?project=${var.project_id}"
}

output "cloud_logging_url" {
  description = "Direct link to Cloud Logging explorer for this project."
  value       = "https://console.cloud.google.com/logs/query?project=${var.project_id}"
}

output "cloud_monitoring_dashboard_url" {
  description = "Direct link to the Cloud Monitoring custom dashboard."
  value       = "https://console.cloud.google.com/monitoring/dashboards/custom/${basename(google_monitoring_dashboard.research_assistant.id)}?project=${var.project_id}"
}
