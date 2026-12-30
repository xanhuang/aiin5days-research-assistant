resource "google_cloud_tasks_queue" "research_jobs" {
  project  = var.project_id
  location = var.region
  name     = "research-jobs-queue"

  rate_limits {
    max_dispatches_per_second = 5
    max_concurrent_dispatches = 10
  }

  # Conservative retry policy tailored for long-running deep research jobs
  # (prevents runaway duplicate LLM spend on hard failures).
  retry_config {
    max_attempts       = 2
    min_backoff        = "10s"
    max_backoff        = "60s"
    max_doublings      = 2
    max_retry_duration = "1800s"
  }

  stackdriver_logging_config {
    sampling_ratio = 1.0
  }

  depends_on = [google_project_service.services]
}
