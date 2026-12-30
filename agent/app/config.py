"""Configuration and Gemini model factory for the ADK v2 research agent."""

from __future__ import annotations

import os
from dataclasses import dataclass

from google.adk.models import Gemini
from google.genai import types


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AgentSettings:
    """Runtime settings loaded from environment variables."""

    gcp_project_id: str
    gcp_region: str
    gemini_model_id: str
    gemini_model_location: str
    use_vertexai: bool
    agent_engine_id: str
    reports_bucket_name: str
    firestore_database: str
    enable_telemetry: bool
    disable_gcp_storage: bool
    local_artifacts_dir: str
    max_review_iterations: int
    max_parallel_subtopics: int
    max_citations: int = 35
    max_review_elapsed_seconds: int = 360
    enable_context_cache: bool = False
    enable_cloud_dlp: bool = False

    @classmethod
    def from_env(cls) -> AgentSettings:
        model_id = (os.getenv("GEMINI_MODEL_ID") or "gemini-helium").strip()
        default_cache = "helium" not in model_id.lower()
        return cls(
            gcp_project_id=(
                os.getenv("GCP_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or ""
            ).strip(),
            gcp_region=(
                os.getenv("GCP_REGION") or os.getenv("GOOGLE_CLOUD_LOCATION") or "us-central1"
            ).strip(),
            gemini_model_id=model_id,
            gemini_model_location=(os.getenv("GEMINI_MODEL_LOCATION") or "global").strip(),
            use_vertexai=_env_bool("GOOGLE_GENAI_USE_VERTEXAI", default=True),
            agent_engine_id=(os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_ID") or "").strip(),
            reports_bucket_name=(os.getenv("REPORTS_BUCKET_NAME") or "").strip(),
            firestore_database=(os.getenv("FIRESTORE_DATABASE") or "(default)").strip(),
            enable_telemetry=(
                _env_bool("GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY", default=False)
                or _env_bool("OTEL_TO_CLOUD", default=False)
            ),
            disable_gcp_storage=_env_bool("DISABLE_GCP_STORAGE", default=False),
            local_artifacts_dir=(
                os.getenv("LOCAL_ARTIFACTS_DIR") or "/tmp/research-assistant-artifacts"
            ).strip(),
            max_review_iterations=max(1, int(os.getenv("MAX_REVIEW_ITERATIONS", "2"))),
            max_parallel_subtopics=max(1, int(os.getenv("MAX_PARALLEL_SUBTOPICS", "5"))),
            max_citations=max(5, int(os.getenv("MAX_CITATIONS", "35"))),
            max_review_elapsed_seconds=max(
                30, int(os.getenv("MAX_REVIEW_ELAPSED_SECONDS", "360"))
            ),
            enable_context_cache=_env_bool("ENABLE_CONTEXT_CACHE", default=default_cache),
            enable_cloud_dlp=_env_bool("ENABLE_CLOUD_DLP", default=False),
        )

    @property
    def agent_engine_resource_name(self) -> str:
        """Full Vertex AI Agent Engine resource name when configured."""
        if not self.agent_engine_id:
            return ""
        if self.agent_engine_id.startswith("projects/"):
            return self.agent_engine_id
        if self.gcp_project_id:
            return (
                f"projects/{self.gcp_project_id}/locations/{self.gcp_region}"
                f"/reasoningEngines/{self.agent_engine_id}"
            )
        return self.agent_engine_id

    @property
    def has_vertex_agent_engine(self) -> bool:
        return bool(self.agent_engine_resource_name)

    @property
    def has_firestore(self) -> bool:
        return bool(self.gcp_project_id and self.firestore_database and not self.disable_gcp_storage)

    @property
    def has_gcs_bucket(self) -> bool:
        return bool(self.reports_bucket_name and not self.disable_gcp_storage)


def build_gemini_model(settings: AgentSettings | None = None) -> Gemini:
    """Create a Gemini model pinned to the configured Vertex AI model location.

    Using ``client_kwargs`` keeps the GenAI model client pointed at
    ``GEMINI_MODEL_LOCATION`` (``global`` for Gemini 4 Helium) even while
    ``GOOGLE_CLOUD_LOCATION`` remains ``us-central1`` for Agent Runtime,
    Vertex AI Sessions, and Memory Bank.
    """
    cfg = settings or AgentSettings.from_env()
    client_kwargs: dict[str, object] = {}
    if cfg.use_vertexai:
        client_kwargs["vertexai"] = True
        if cfg.gemini_model_location:
            client_kwargs["location"] = cfg.gemini_model_location
        if cfg.gcp_project_id:
            client_kwargs["project"] = cfg.gcp_project_id
    retry_options = types.HttpRetryOptions(
        attempts=6,
        initial_delay=5.0,
        max_delay=60.0,
        exp_base=2.0,
        jitter=0.5,
        http_status_codes=[429, 500, 502, 503, 504],
    )
    return Gemini(
        model=cfg.gemini_model_id,
        client_kwargs=client_kwargs or None,
        retry_options=retry_options,
    )
