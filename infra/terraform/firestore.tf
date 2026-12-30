# Firestore Native Database '(default)'
# Set create_default_firestore_db = false (or import into state) if '(default)'
# already exists in the target GCP project.
resource "google_firestore_database" "default" {
  count = var.create_default_firestore_db ? 1 : 0

  project                     = var.project_id
  name                        = "(default)"
  location_id                 = var.region
  type                        = "FIRESTORE_NATIVE"
  concurrency_mode            = "OPTIMISTIC"
  app_engine_integration_mode = "DISABLED"
  delete_protection_state     = "DELETE_PROTECTION_DISABLED"
  deletion_policy             = "DELETE"

  lifecycle {
    prevent_destroy = false
  }

  depends_on = [google_project_service.services]
}

# Composite index supporting per-user research history ordered by newest first:
# GET /api/reports?user_id=... ORDER BY created_at DESC
resource "google_firestore_index" "research_reports_by_user" {
  project     = var.project_id
  database    = "(default)"
  collection  = "research_reports"
  query_scope = "COLLECTION"

  fields {
    field_path = "user_id"
    order      = "ASCENDING"
  }

  fields {
    field_path = "created_at"
    order      = "DESCENDING"
  }

  depends_on = [
    google_project_service.services,
    google_firestore_database.default,
  ]
}
