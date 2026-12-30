"""Configuration management for the Research Assistant REST API Cloud Function."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _parse_bool(value: str | None) -> bool | None:
    if value is None or value.strip() == "":
        return None
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return None


@dataclass(frozen=True)
class ApiConfig:
    project_id: str
    region: str
    gemini_model_id: str
    gemini_model_location: str
    agent_runtime_resource_name: str
    agent_runtime_local_url: str
    reports_bucket_name: str
    firestore_database: str
    cloud_tasks_queue: str
    worker_function_url: str
    worker_invoker_sa: str
    cors_allow_origins: str
    local_dev_mode: bool
    enable_cloud_trace: bool
    enable_cloud_dlp: bool = False

    @property
    def agent_runtime_configured(self) -> bool:
        return bool(self.agent_runtime_resource_name or self.agent_runtime_local_url)

    @property
    def mode(self) -> str:
        return "local" if self.local_dev_mode else "gcp"

    def full_cloud_tasks_queue_path(self) -> str:
        q = self.cloud_tasks_queue.strip()
        if q.startswith("projects/"):
            return q
        return f"projects/{self.project_id}/locations/{self.region}/queues/{q}"

    def parsed_agent_runtime(self) -> tuple[str, str]:
        """Return (location, full_resource_name) for the Vertex AI Reasoning Engine."""
        raw = self.agent_runtime_resource_name.strip()
        if not raw:
            return (self.region, "")
        if raw.startswith("projects/"):
            parts = raw.split("/")
            location = self.region
            if len(parts) >= 4 and parts[2] == "locations":
                location = parts[3]
            return (location, raw)
        # Bare numeric engine ID
        return (
            self.region,
            f"projects/{self.project_id}/locations/{self.region}/reasoningEngines/{raw}",
        )

    @classmethod
    def from_env(cls) -> ApiConfig:
        project_id = (
            os.getenv("GCP_PROJECT_ID")
            or os.getenv("GOOGLE_CLOUD_PROJECT")
            or "local-dev-project"
        ).strip()
        region = (
            os.getenv("GCP_REGION")
            or os.getenv("GOOGLE_CLOUD_LOCATION")
            or "us-central1"
        ).strip()
        gemini_model_id = os.getenv("GEMINI_MODEL_ID", "gemini-helium").strip()
        gemini_model_location = os.getenv("GEMINI_MODEL_LOCATION", "global").strip()
        agent_runtime_resource_name = os.getenv("AGENT_RUNTIME_RESOURCE_NAME", "").strip()
        agent_runtime_local_url = os.getenv("AGENT_RUNTIME_LOCAL_URL", "").strip()
        reports_bucket_name = os.getenv("REPORTS_BUCKET_NAME", "").strip()
        firestore_database = os.getenv("FIRESTORE_DATABASE", "(default)").strip() or "(default)"
        cloud_tasks_queue = os.getenv("CLOUD_TASKS_QUEUE", "research-jobs-queue").strip()
        worker_function_url = os.getenv("WORKER_FUNCTION_URL", "").strip()
        worker_invoker_sa = os.getenv("WORKER_INVOKER_SA", "").strip()
        cors_allow_origins = os.getenv("CORS_ALLOW_ORIGINS", "*").strip() or "*"

        explicit_local = _parse_bool(os.getenv("LOCAL_DEV_MODE"))
        running_on_gcp = bool(os.getenv("K_SERVICE"))
        if explicit_local is not None:
            local_dev_mode = explicit_local
        elif running_on_gcp:
            local_dev_mode = False
        else:
            # Default to local mode outside Cloud Run/Functions unless explicitly forced to GCP
            local_dev_mode = True

        explicit_trace = _parse_bool(os.getenv("ENABLE_CLOUD_TRACE"))
        if explicit_trace is not None:
            enable_cloud_trace = explicit_trace
        else:
            enable_cloud_trace = running_on_gcp and not local_dev_mode

        explicit_dlp = _parse_bool(os.getenv("ENABLE_CLOUD_DLP"))
        if explicit_dlp is not None:
            enable_cloud_dlp = explicit_dlp and not local_dev_mode
        else:
            enable_cloud_dlp = running_on_gcp and not local_dev_mode

        return cls(
            project_id=project_id,
            region=region,
            gemini_model_id=gemini_model_id,
            gemini_model_location=gemini_model_location,
            agent_runtime_resource_name=agent_runtime_resource_name,
            agent_runtime_local_url=agent_runtime_local_url,
            reports_bucket_name=reports_bucket_name,
            firestore_database=firestore_database,
            cloud_tasks_queue=cloud_tasks_queue,
            worker_function_url=worker_function_url,
            worker_invoker_sa=worker_invoker_sa,
            cors_allow_origins=cors_allow_origins,
            local_dev_mode=local_dev_mode,
            enable_cloud_trace=enable_cloud_trace,
            enable_cloud_dlp=enable_cloud_dlp,
        )
