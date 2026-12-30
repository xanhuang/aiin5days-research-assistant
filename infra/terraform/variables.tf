variable "project_id" {
  description = "Google Cloud project ID for deployment."
  type        = string
}

variable "region" {
  description = "Primary GCP region for Agent Runtime, Cloud Functions, Firestore, Cloud Tasks, and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "app_name" {
  description = "Base slug for naming GCP resources."
  type        = string
  default     = "research-assistant"
}

variable "gemini_model_id" {
  description = "Vertex AI Gemini model ID used by the multi-agent research workflow."
  type        = string
  default     = "gemini-helium"
}

variable "gemini_model_location" {
  description = "Vertex AI location for Gemini model calls (global for Gemini 4 Helium)."
  type        = string
  default     = "global"
}

variable "memory_bank_generation_model" {
  description = "Model ID used by Vertex AI Memory Bank to extract and consolidate long-term memories."
  type        = string
  default     = "gemini-helium"
}

variable "memory_bank_embedding_model" {
  description = "Embedding model ID used by Vertex AI Memory Bank for similarity search."
  type        = string
  default     = "text-embedding-005"
}

variable "memory_bank_ttl" {
  description = "Default TTL for memories stored in Vertex AI Memory Bank (protobuf duration string, e.g. 7776000s = 90 days)."
  type        = string
  default     = "7776000s"
}

variable "agent_framework" {
  description = "Framework label on Vertex AI Agent Runtime."
  type        = string
  default     = "google-adk"
}

variable "agent_image_uri" {
  description = "Prebuilt Artifact Registry Docker image URI for Agent Runtime. When empty, Terraform provisions a lightweight placeholder source spec that deploy.sh replaces with the real image."
  type        = string
  default     = ""
}

variable "agent_min_instances" {
  description = "Minimum warm instances for Vertex AI Agent Runtime (0 scales to zero when idle)."
  type        = number
  default     = 0
}

variable "agent_max_instances" {
  description = "Maximum instances for Vertex AI Agent Runtime."
  type        = number
  default     = 5
}

variable "agent_cpu" {
  description = "CPU limit per Agent Runtime container instance."
  type        = string
  default     = "2"
}

variable "agent_memory" {
  description = "Memory limit per Agent Runtime container instance (WeasyPrint PDF + parallel ADK workflow)."
  type        = string
  default     = "4Gi"
}

variable "functions_runtime" {
  description = "Python runtime for 2nd-gen Cloud Functions."
  type        = string
  default     = "python312"
}

variable "api_source_zip_path" {
  description = "Path to the packaged ZIP archive for the research-api 2nd-gen Cloud Function. Defaults to infra/terraform/build/research-api.zip."
  type        = string
  default     = ""
}

variable "api_source_sha256" {
  description = "Optional precomputed SHA-256 hash of the research-api source archive to trigger Cloud Function redeploys."
  type        = string
  default     = ""
}

variable "worker_source_zip_path" {
  description = "Path to the packaged ZIP archive for the research-worker 2nd-gen Cloud Function. Defaults to infra/terraform/build/research-worker.zip."
  type        = string
  default     = ""
}

variable "worker_source_sha256" {
  description = "Optional precomputed SHA-256 hash of the research-worker source archive to trigger Cloud Function redeploys."
  type        = string
  default     = ""
}

variable "worker_timeout_seconds" {
  description = "Maximum execution timeout (seconds) for the research-worker 2nd-gen Cloud Function (recommended 900s, supports up to 3600s for HTTP)."
  type        = number
  default     = 900
}

variable "firebase_hosting_site_id" {
  description = "Custom Firebase Hosting site ID. Defaults to '<project_id>-research' when empty."
  type        = string
  default     = ""
}

variable "create_default_firestore_db" {
  description = "Whether Terraform should create/manage the '(default)' Firestore Native database. Set false if '(default)' already exists outside Terraform state."
  type        = bool
  default     = true
}

variable "labels" {
  description = "Common labels applied to supported GCP resources."
  type        = map(string)
  default = {
    app        = "aiin5days-research-assistant"
    managed_by = "terraform"
  }
}
