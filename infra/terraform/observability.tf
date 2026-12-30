# ---------------------------------------------------------------------------
# Cloud Observability (Cloud Trace + Cloud Logging + Cloud Monitoring ONLY)
# BigQuery telemetry datasets and sinks are intentionally NOT provisioned.
# ---------------------------------------------------------------------------

# 1. Log-based Metric: Completed Research Runs (Agent Runtime + Research Worker)
resource "google_logging_metric" "research_runs_completed" {
  project     = var.project_id
  name        = "research_assistant_runs_completed"
  description = "Count of completed deep research and amendment runs emitted by Agent Runtime or research-worker."
  filter      = <<-EOT
    (resource.type="aiplatform.googleapis.com/ReasoningEngine" OR (resource.type="cloud_run_revision" AND resource.labels.service_name="research-worker"))
    AND (jsonPayload.event="research_completed" OR jsonPayload.status="completed" OR jsonPayload.message="Research workflow invocation completed")
  EOT

  metric_descriptor {
    metric_kind  = "DELTA"
    value_type   = "INT64"
    unit         = "1"
    display_name = "Research Assistant Completed Runs"
  }

  depends_on = [google_project_service.services]
}

# 2. Log-based Metric: Application & Agent Errors
resource "google_logging_metric" "research_runs_errors" {
  project     = var.project_id
  name        = "research_assistant_errors"
  description = "Count of ERROR/CRITICAL log entries across Agent Runtime, research-api, and research-worker."
  filter      = <<-EOT
    severity>=ERROR
    AND (
      resource.type="aiplatform.googleapis.com/ReasoningEngine"
      OR (resource.type="cloud_run_revision" AND (resource.labels.service_name="research-api" OR resource.labels.service_name="research-worker"))
    )
  EOT

  metric_descriptor {
    metric_kind  = "DELTA"
    value_type   = "INT64"
    unit         = "1"
    display_name = "Research Assistant Errors"
  }

  depends_on = [google_project_service.services]
}

# 3. Cloud Monitoring Custom Dashboard (Agent Runtime + Cloud Functions + Tasks)
resource "google_monitoring_dashboard" "research_assistant" {
  project = var.project_id

  dashboard_json = jsonencode({
    displayName = "AI Research Assistant — Agent Runtime & Cloud Functions"
    mosaicLayout = {
      columns = 12
      tiles = [
        {
          xPos   = 0
          yPos   = 0
          width  = 6
          height = 4
          widget = {
            title = "Vertex AI Agent Runtime — Request Throughput & Status"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"aiplatform.googleapis.com/reasoning_engine/request_count\" resource.type=\"aiplatform.googleapis.com/ReasoningEngine\""
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_RATE"
                        crossSeriesReducer = "REDUCE_SUM"
                        groupByFields      = ["metric.label.response_code"]
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "Agent Runtime ($${metric.labels.response_code})"
                }
              ]
              yAxis = {
                label = "req/s"
                scale = "LINEAR"
              }
            }
          }
        },
        {
          xPos   = 6
          yPos   = 0
          width  = 6
          height = 4
          widget = {
            title = "Vertex AI Agent Runtime — P50 / P95 Request Latency"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"aiplatform.googleapis.com/reasoning_engine/request_latencies\" resource.type=\"aiplatform.googleapis.com/ReasoningEngine\""
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_PERCENTILE_50"
                        crossSeriesReducer = "REDUCE_MEAN"
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "Agent Runtime P50"
                },
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"aiplatform.googleapis.com/reasoning_engine/request_latencies\" resource.type=\"aiplatform.googleapis.com/ReasoningEngine\""
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_PERCENTILE_95"
                        crossSeriesReducer = "REDUCE_MEAN"
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "Agent Runtime P95"
                }
              ]
              yAxis = {
                label = "ms"
                scale = "LINEAR"
              }
            }
          }
        },
        {
          xPos   = 0
          yPos   = 4
          width  = 6
          height = 4
          widget = {
            title = "Cloud Functions (API & Worker) — Request Throughput"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"run.googleapis.com/request_count\" resource.type=\"cloud_run_revision\" resource.label.\"service_name\"=monitoring.regex.full_match(\"research-api|research-worker\")"
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_RATE"
                        crossSeriesReducer = "REDUCE_SUM"
                        groupByFields      = ["resource.label.service_name", "metric.label.response_code_class"]
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "$${resource.labels.service_name} ($${metric.labels.response_code_class})"
                }
              ]
              yAxis = {
                label = "req/s"
                scale = "LINEAR"
              }
            }
          }
        },
        {
          xPos   = 6
          yPos   = 4
          width  = 6
          height = 4
          widget = {
            title = "Cloud Functions (API & Worker) — P50 / P95 Latency"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"run.googleapis.com/request_latencies\" resource.type=\"cloud_run_revision\" resource.label.\"service_name\"=monitoring.regex.full_match(\"research-api|research-worker\")"
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_PERCENTILE_50"
                        crossSeriesReducer = "REDUCE_MEAN"
                        groupByFields      = ["resource.label.service_name"]
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "$${resource.labels.service_name} P50"
                },
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"run.googleapis.com/request_latencies\" resource.type=\"cloud_run_revision\" resource.label.\"service_name\"=monitoring.regex.full_match(\"research-api|research-worker\")"
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_PERCENTILE_95"
                        crossSeriesReducer = "REDUCE_MEAN"
                        groupByFields      = ["resource.label.service_name"]
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "$${resource.labels.service_name} P95"
                }
              ]
              yAxis = {
                label = "ms"
                scale = "LINEAR"
              }
            }
          }
        },
        {
          xPos   = 0
          yPos   = 8
          width  = 6
          height = 4
          widget = {
            title = "Research Runs Completed vs. Errors (Log-Based Metrics)"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.research_runs_completed.name}\""
                      aggregation = {
                        alignmentPeriod    = "300s"
                        perSeriesAligner   = "ALIGN_SUM"
                        crossSeriesReducer = "REDUCE_SUM"
                      }
                    }
                  }
                  plotType       = "STACKED_BAR"
                  legendTemplate = "Completed Runs"
                },
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.research_runs_errors.name}\""
                      aggregation = {
                        alignmentPeriod    = "300s"
                        perSeriesAligner   = "ALIGN_SUM"
                        crossSeriesReducer = "REDUCE_SUM"
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "Errors"
                }
              ]
              yAxis = {
                label = "count / 5m"
                scale = "LINEAR"
              }
            }
          }
        },
        {
          xPos   = 6
          yPos   = 8
          width  = 6
          height = 4
          widget = {
            title = "Vertex AI Memory Bank — Retrievals & Mutations"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"aiplatform.googleapis.com/reasoning_engine/memory_bank/memory_retrieval_count\" resource.type=\"aiplatform.googleapis.com/ReasoningEngine\""
                      aggregation = {
                        alignmentPeriod    = "300s"
                        perSeriesAligner   = "ALIGN_SUM"
                        crossSeriesReducer = "REDUCE_SUM"
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "Memory Retrievals"
                },
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"aiplatform.googleapis.com/reasoning_engine/memory_bank/memory_mutation_count\" resource.type=\"aiplatform.googleapis.com/ReasoningEngine\""
                      aggregation = {
                        alignmentPeriod    = "300s"
                        perSeriesAligner   = "ALIGN_SUM"
                        crossSeriesReducer = "REDUCE_SUM"
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "Memory Mutations"
                }
              ]
              yAxis = {
                label = "ops / 5m"
                scale = "LINEAR"
              }
            }
          }
        },
        {
          xPos   = 0
          yPos   = 12
          width  = 6
          height = 4
          widget = {
            title = "Cloud Tasks — research-jobs-queue Attempts"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"cloudtasks.googleapis.com/queue/task_attempt_count\" resource.type=\"cloud_tasks_queue\" resource.label.\"queue_id\"=\"${google_cloud_tasks_queue.research_jobs.name}\""
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_SUM"
                        crossSeriesReducer = "REDUCE_SUM"
                        groupByFields      = ["metric.label.response_code"]
                      }
                    }
                  }
                  plotType       = "STACKED_BAR"
                  legendTemplate = "Dispatch ($${metric.labels.response_code})"
                }
              ]
              yAxis = {
                label = "tasks / min"
                scale = "LINEAR"
              }
            }
          }
        },
        {
          xPos   = 6
          yPos   = 12
          width  = 6
          height = 4
          widget = {
            title = "Cloud Functions — Active Instances & Memory Utilization"
            xyChart = {
              dataSets = [
                {
                  timeSeriesQuery = {
                    timeSeriesFilter = {
                      filter = "metric.type=\"run.googleapis.com/container/memory/utilizations\" resource.type=\"cloud_run_revision\" resource.label.\"service_name\"=monitoring.regex.full_match(\"research-api|research-worker\")"
                      aggregation = {
                        alignmentPeriod    = "60s"
                        perSeriesAligner   = "ALIGN_PERCENTILE_95"
                        crossSeriesReducer = "REDUCE_MAX"
                        groupByFields      = ["resource.label.service_name"]
                      }
                    }
                  }
                  plotType       = "LINE"
                  legendTemplate = "$${resource.labels.service_name} Mem P95"
                }
              ]
              yAxis = {
                label = "ratio (0-1)"
                scale = "LINEAR"
              }
            }
          }
        }
      ]
    }
  })

  depends_on = [
    google_project_service.services,
    google_logging_metric.research_runs_completed,
    google_logging_metric.research_runs_errors,
  ]
}
