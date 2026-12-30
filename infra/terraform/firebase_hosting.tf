locals {
  firebase_site_id = var.firebase_hosting_site_id != "" ? var.firebase_hosting_site_id : "${var.project_id}-research"
}

resource "google_firebase_project" "default" {
  provider = google-beta
  project  = var.project_id

  depends_on = [google_project_service.services]
}

resource "google_firebase_hosting_site" "research_app" {
  provider = google-beta
  project  = var.project_id
  site_id  = local.firebase_site_id

  depends_on = [google_firebase_project.default]
}
