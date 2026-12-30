"""ADK session, memory, and artifact service factories for Vertex AI and local dev."""

from __future__ import annotations

import logging
from typing import Any

from google.adk.artifacts import BaseArtifactService, GcsArtifactService, InMemoryArtifactService
from google.adk.memory import BaseMemoryService, InMemoryMemoryService, VertexAiMemoryBankService
from google.adk.sessions import BaseSessionService, InMemorySessionService, VertexAiSessionService

from .config import AgentSettings

logger = logging.getLogger("research_agent.services")


def resolve_service_uris(settings: AgentSettings | None = None) -> dict[str, str | None]:
    """Resolve ADK service registry URIs for ``get_fast_api_app``."""
    cfg = settings or AgentSettings.from_env()
    session_uri: str | None = None
    memory_uri: str | None = None
    artifact_uri: str | None = None

    if cfg.has_vertex_agent_engine and not cfg.disable_gcp_storage:
        resource = cfg.agent_engine_resource_name
        session_uri = f"agentengine://{resource}"
        memory_uri = f"agentengine://{resource}"

    if cfg.has_gcs_bucket:
        artifact_uri = f"gs://{cfg.reports_bucket_name}"

    return {
        "session_service_uri": session_uri,
        "memory_service_uri": memory_uri,
        "artifact_service_uri": artifact_uri,
    }


def build_session_service(settings: AgentSettings | None = None) -> tuple[BaseSessionService, str]:
    """Build VertexAiSessionService when Agent Engine is configured, else InMemorySessionService."""
    cfg = settings or AgentSettings.from_env()
    if cfg.has_vertex_agent_engine and not cfg.disable_gcp_storage:
        try:
            engine_id = cfg.agent_engine_id.rsplit("/", 1)[-1]
            svc = VertexAiSessionService(
                project=cfg.gcp_project_id or None,
                location=cfg.gcp_region or None,
                agent_engine_id=engine_id,
            )
            return svc, "vertex_ai"
        except Exception as exc:
            logger.warning("Falling back to InMemorySessionService: %s", exc)
    return InMemorySessionService(), "in_memory"


def build_memory_service(settings: AgentSettings | None = None) -> tuple[BaseMemoryService, str]:
    """Build VertexAiMemoryBankService when Agent Engine is configured, else InMemoryMemoryService."""
    cfg = settings or AgentSettings.from_env()
    if cfg.has_vertex_agent_engine and not cfg.disable_gcp_storage:
        try:
            engine_id = cfg.agent_engine_id.rsplit("/", 1)[-1]
            svc = VertexAiMemoryBankService(
                project=cfg.gcp_project_id or None,
                location=cfg.gcp_region or None,
                agent_engine_id=engine_id,
            )
            return svc, "vertex_ai"
        except Exception as exc:
            logger.warning("Falling back to InMemoryMemoryService: %s", exc)
    return InMemoryMemoryService(), "in_memory"


def build_artifact_service(settings: AgentSettings | None = None) -> tuple[BaseArtifactService, str]:
    """Build GcsArtifactService when REPORTS_BUCKET_NAME is configured, else InMemoryArtifactService."""
    cfg = settings or AgentSettings.from_env()
    if cfg.has_gcs_bucket:
        try:
            return GcsArtifactService(bucket_name=cfg.reports_bucket_name), "gcs"
        except Exception as exc:
            logger.warning("Falling back to InMemoryArtifactService: %s", exc)
    return InMemoryArtifactService(), "in_memory"


def describe_service_backends(settings: AgentSettings | None = None) -> dict[str, Any]:
    cfg = settings or AgentSettings.from_env()
    uris = resolve_service_uris(cfg)
    return {
        "sessions_backend": "vertex_ai" if uris["session_service_uri"] else "in_memory",
        "memory_backend": "vertex_ai" if uris["memory_service_uri"] else "in_memory",
        "artifacts_backend": "gcs" if uris["artifact_service_uri"] else "in_memory",
        "agent_engine_resource_name": cfg.agent_engine_resource_name or None,
    }
