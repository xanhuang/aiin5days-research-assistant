locals {
  # Minimal placeholder tar.gz containing a tiny Dockerfile, used only when
  # var.agent_image_uri is empty (e.g., for `agents-cli deploy` source builds).
  # When deploy.sh runs, it builds and pushes the real agent/ image first and
  # passes var.agent_image_uri so container_spec is used directly from creation.
  placeholder_source_b64 = "H4sIADCIIWoAA+2XX27TMBzHvSGEKM/w7Avg2In/tA99CDDUik4r3TSxJxQlhkZNk+Imo1fYDXjnBJyDU3ATnGmlXShrK9VBav2RrMROHP+c+Otvfv1g1pFBJJWDPiJgBoyxYAwCcQss65r5UaMvEuYS7GGKOYaYUCYYgDND8dyjmOaB0qHIJA6mMgyH8er7vg6lTB54zv1JQROhmoAwWMRRmxDcYoI3PAzHeTyWbSKamDVdSpsIC/1RhGC08b+Dtewcc6pfMNc/JVzohfaX/l3qVfTvcqL1j41HBg5e/+DxiyfgGIDTIIRn5/ADvKNsA091cXX5oktZ/77ZI/2Li8Hdadnjmy7PKrccLdqfh9kYBZNJItFEZdcyDdJQgqNj8Ojk3Y9fP29udjBJy7/o//H/sFBKpnkUq12Psc7/XVdU9M8ptv5fC1v5PxOw133lD153upcnaBbkuUKr1Nv233d9H1/2prLTi69GDdqC57pT7+qhTkuS"

  # Defensively normalize the Agent Runtime resource name to the full canonical format:
  # projects/{project}/locations/{region}/reasoningEngines/{id}
  agent_runtime_resource_name = (
    startswith(google_vertex_ai_reasoning_engine.research_agent.name, "projects/")
    ? google_vertex_ai_reasoning_engine.research_agent.name
    : "projects/${var.project_id}/locations/${var.region}/reasoningEngines/${google_vertex_ai_reasoning_engine.research_agent.name}"
  )

  agent_runtime_id = element(split("/", local.agent_runtime_resource_name), length(split("/", local.agent_runtime_resource_name)) - 1)
}

resource "google_vertex_ai_reasoning_engine" "research_agent" {
  provider        = google-beta
  project         = var.project_id
  region          = var.region
  display_name    = "${var.app_name}-agent"
  description     = "ADK v2 Multi-Agent Deep Research Assistant powered by Vertex AI Gemini 4 Helium"
  deletion_policy = "FORCE"
  labels          = var.labels

  # Long-term cross-session memory via Vertex AI Memory Bank
  context_spec {
    memory_bank_config {
      generation_config {
        model = "projects/${var.project_id}/locations/${var.gemini_model_location}/publishers/google/models/${var.memory_bank_generation_model}"
      }

      similarity_search_config {
        embedding_model = "projects/${var.project_id}/locations/${var.region}/publishers/google/models/${var.memory_bank_embedding_model}"
      }

      ttl_config {
        default_ttl = var.memory_bank_ttl
      }
    }
  }

  spec {
    agent_framework = var.agent_framework
    service_account = google_service_account.agent_runtime_sa.email
    identity_type   = "SERVICE_ACCOUNT"

    deployment_spec {
      min_instances         = var.agent_min_instances
      max_instances         = var.agent_max_instances
      container_concurrency = 8

      resource_limits = {
        cpu    = var.agent_cpu
        memory = var.agent_memory
      }

      # Note: GOOGLE_CLOUD_PROJECT is reserved and automatically injected by
      # Agent Runtime; setting it here is rejected by the API.
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }

      env {
        name  = "GCP_REGION"
        value = var.region
      }

      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.region
      }

      env {
        name  = "GEMINI_MODEL_LOCATION"
        value = var.gemini_model_location
      }

      env {
        name  = "GEMINI_MODEL_ID"
        value = var.gemini_model_id
      }

      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "TRUE"
      }

      env {
        name  = "REPORTS_BUCKET_NAME"
        value = google_storage_bucket.research_reports.name
      }

      env {
        name  = "FIRESTORE_DATABASE"
        value = "(default)"
      }

      env {
        name  = "ENABLE_CLOUD_DLP"
        value = "true"
      }

      env {
        name  = "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"
        value = "true"
      }

      env {
        name  = "OTEL_SERVICE_NAME"
        value = "${var.app_name}-agent"
      }

      env {
        name  = "OTEL_SEMCONV_STABILITY_OPT_IN"
        value = "gen_ai_latest_experimental"
      }

      env {
        name  = "ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"
        value = "false"
      }
    }

    dynamic "container_spec" {
      for_each = var.agent_image_uri != "" ? [1] : []
      content {
        image_uri = var.agent_image_uri
        port      = 8080
      }
    }

    dynamic "source_code_spec" {
      for_each = var.agent_image_uri == "" ? [1] : []
      content {
        inline_source {
          source_archive = local.placeholder_source_b64
        }
        image_spec {}
      }
    }
  }

  # Container image, source archive, runtime env overrides, and A2A agent card
  # are updated out-of-band by deploy.sh / CI/CD without causing Terraform drift.
  lifecycle {
    ignore_changes = [
      spec[0].container_spec,
      spec[0].source_code_spec,
      spec[0].deployment_spec,
      spec[0].agent_card,
    ]
  }

  depends_on = [
    google_project_service.services,
    google_project_iam_member.agent_runtime_sa_roles,
    google_project_iam_member.vertex_sa_roles,
    google_project_iam_member.vertex_re_sa_roles,
    google_service_account_iam_member.vertex_re_act_as_agent_runtime_sa,
    google_artifact_registry_repository_iam_member.agent_runtime_reader,
    google_artifact_registry_repository_iam_member.vertex_sa_reader,
    google_artifact_registry_repository_iam_member.vertex_re_sa_reader,
    google_storage_bucket.research_reports,
    google_storage_bucket.agent_staging,
  ]
}
