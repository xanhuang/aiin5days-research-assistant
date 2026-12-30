"""Shared pytest fixtures for API, Observability, Worker, and Dev Server tests."""

from __future__ import annotations

import pytest

from api.config import ApiConfig
from api.main import create_app
from api.storage import LocalResearchStore
from api.telemetry import clear_local_logs


@pytest.fixture
def local_config() -> ApiConfig:
    return ApiConfig(
        project_id="example-gcp-project",
        region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        agent_runtime_resource_name="",
        agent_runtime_local_url="",
        reports_bucket_name="example-gcp-project-research-reports",
        firestore_database="(default)",
        cloud_tasks_queue="research-jobs-queue",
        worker_function_url="",
        worker_invoker_sa="",
        cors_allow_origins="*",
        local_dev_mode=True,
        enable_cloud_trace=False,
    )


@pytest.fixture
def local_store() -> LocalResearchStore:
    clear_local_logs()
    return LocalResearchStore(seed=True)


@pytest.fixture
def api_client(local_config: ApiConfig, local_store: LocalResearchStore):
    flask_app = create_app(config=local_config, store=local_store)
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as client:
        yield client
