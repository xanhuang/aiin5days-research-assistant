"""Configuration for the Research Worker Cloud Function."""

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
class WorkerConfig:
    project_id: str
    region: str
    gemini_model_id: str
    gemini_model_location: str
    agent_runtime_resource_name: str
    agent_runtime_local_url: str
    agent_invocation_mode: str  # "passthrough" (default /api/research/run) | "stream_query"
    reports_bucket_name: str
    firestore_database: str
    agent_timeout_seconds: float
    enable_cloud_trace: bool
    enable_cloud_dlp: bool = False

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
        return (
            self.region,
            f"projects/{self.project_id}/locations/{self.region}/reasoningEngines/{raw}",
        )

    def build_research_run_url(self, *, stream: bool = True) -> str:
        """Build the /research/run URL (local override or Vertex AI /api passthrough)."""
        qs = "stream=true" if stream else "stream=false"
        if self.agent_runtime_local_url:
            base = self.agent_runtime_local_url.rstrip("/")
            return f"{base}/research/run?{qs}"

        location, resource_name = self.parsed_agent_runtime()
        if not resource_name:
            raise ValueError(
                "AGENT_RUNTIME_RESOURCE_NAME or AGENT_RUNTIME_LOCAL_URL must be configured"
            )
        return (
            f"https://{location}-aiplatform.googleapis.com"
            f"/reasoningEngines/v1/{resource_name}/api/research/run?{qs}"
        )

    def build_stream_query_url(self) -> str:
        """Build the native Vertex AI Reasoning Engine :streamQuery URL."""
        if self.agent_runtime_local_url:
            base = self.agent_runtime_local_url.rstrip("/")
            return f"{base}/api/stream_reasoning_engine"

        location, resource_name = self.parsed_agent_runtime()
        if not resource_name:
            raise ValueError(
                "AGENT_RUNTIME_RESOURCE_NAME or AGENT_RUNTIME_LOCAL_URL must be configured"
            )
        return (
            f"https://{location}-aiplatform.googleapis.com"
            f"/v1/{resource_name}:streamQuery"
        )

    @classmethod
    def from_env(cls) -> WorkerConfig:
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
        agent_invocation_mode = os.getenv("AGENT_INVOCATION_MODE", "passthrough").strip().lower()
        reports_bucket_name = os.getenv("REPORTS_BUCKET_NAME", "").strip()
        firestore_database = os.getenv("FIRESTORE_DATABASE", "(default)").strip() or "(default)"
        agent_timeout_seconds = float(os.getenv("AGENT_TIMEOUT_SECONDS", "900"))

        running_on_gcp = bool(os.getenv("K_SERVICE"))
        explicit_trace = _parse_bool(os.getenv("ENABLE_CLOUD_TRACE"))
        enable_cloud_trace = explicit_trace if explicit_trace is not None else running_on_gcp
        explicit_dlp = _parse_bool(os.getenv("ENABLE_CLOUD_DLP"))
        enable_cloud_dlp = explicit_dlp if explicit_dlp is not None else running_on_gcp

        return cls(
            project_id=project_id,
            region=region,
            gemini_model_id=gemini_model_id,
            gemini_model_location=gemini_model_location,
            agent_runtime_resource_name=agent_runtime_resource_name,
            agent_runtime_local_url=agent_runtime_local_url,
            agent_invocation_mode=agent_invocation_mode,
            reports_bucket_name=reports_bucket_name,
            firestore_database=firestore_database,
            agent_timeout_seconds=agent_timeout_seconds,
            enable_cloud_trace=enable_cloud_trace,
            enable_cloud_dlp=enable_cloud_dlp,
        )
