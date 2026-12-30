# 1. Research Reports & ADK Artifacts Bucket (PDF exports + chart artifacts)
resource "google_storage_bucket" "research_reports" {
  name                        = "${var.project_id}-research-reports"
  location                    = var.region
  project                     = var.project_id
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  labels                      = var.labels

  cors {
    origin          = ["*"]
    method          = ["GET", "HEAD", "OPTIONS"]
    response_header = ["Content-Type", "Content-Disposition", "Content-Length", "Cache-Control"]
    max_age_seconds = 3600
  }

  depends_on = [google_project_service.services]
}

# 2. Cloud Functions Source Code Archives Bucket
resource "google_storage_bucket" "functions_source" {
  name                        = "${var.project_id}-functions-source"
  location                    = var.region
  project                     = var.project_id
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  labels                      = var.labels

  lifecycle_rule {
    condition {
      age = 30
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.services]
}

# 3. Vertex AI Agent Runtime Staging Bucket
resource "google_storage_bucket" "agent_staging" {
  name                        = "${var.project_id}-agent-staging"
  location                    = var.region
  project                     = var.project_id
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  labels                      = var.labels

  depends_on = [google_project_service.services]
}
