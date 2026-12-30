resource "google_artifact_registry_repository" "research_assistant" {
  project       = var.project_id
  location      = var.region
  repository_id = var.app_name
  description   = "Docker images for the AI Research Assistant ADK v2 multi-agent runtime."
  format        = "DOCKER"
  labels        = var.labels

  cleanup_policies {
    id     = "keep-recent-versions"
    action = "KEEP"

    most_recent_versions {
      keep_count = 10
    }
  }

  depends_on = [google_project_service.services]
}

resource "google_artifact_registry_repository_iam_member" "agent_runtime_reader" {
  project    = var.project_id
  location   = var.region
  repository = google_artifact_registry_repository.research_assistant.repository_id
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.agent_runtime_sa.email}"
}

resource "google_artifact_registry_repository_iam_member" "vertex_sa_reader" {
  project    = var.project_id
  location   = var.region
  repository = google_artifact_registry_repository.research_assistant.repository_id
  role       = "roles/artifactregistry.reader"
  member     = google_project_service_identity.vertex_sa.member
}

resource "google_artifact_registry_repository_iam_member" "vertex_re_sa_reader" {
  project    = var.project_id
  location   = var.region
  repository = google_artifact_registry_repository.research_assistant.repository_id
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"
}
