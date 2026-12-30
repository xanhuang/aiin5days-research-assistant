# AI Research Assistant

An end-to-end, cloud-native **Deep Research & Interactive Infographic Platform** built on **Google Agent Development Kit (ADK v2)**, **Vertex AI Gemini 4 Helium** (`gemini-helium`), **Vertex AI Agent Runtime** (with Sessions & Memory Bank), **2nd-Gen Cloud Functions**, **Cloud Tasks**, **Firestore**, **Cloud Storage**, **Firebase Hosting**, and **Cloud Observability** (Cloud Trace, Cloud Logging, and Cloud Monitoring — **no BigQuery**).

Submit any complex research question — from corporate fundamental analysis to historical deep-dives or emerging technology reviews — and watch a multi-agent workflow autonomously plan sub-topics, run parallel Google Search–grounded investigations with a **live right-side Multi-Agent Delegation Visualizer**, synthesize interactive charts and tables, perform holistic self-review with bounded refinement loops, render a publication-grade WeasyPrint PDF report with embedded vector charts, and stream live telemetry and trace waterfalls directly to the web UI.

---

## Key Features

- **Autonomous Parallel Deep Research & Live Agent Delegation Visualizer**: Decomposes complex prompts into 3–5 focused sub-topics investigated concurrently by isolated Google Search–grounded sub-agents (`max_concurrency=5`, retry-protected). While research runs, a sticky right-side **Multi-Agent Orchestration & Delegation Visualizer** (`AgentDelegationGraph.tsx` + `AgentDelegationPanel.tsx`) renders an animated ADK v2 SVG delegation graph (curved animated fan-out arrows to parallel sub-agents, active pulse rings, emerald completion checks, amber `revise` → `Refiner` loop), an interactive Node Inspector, and a real-time chronological delegation feed (`active_nodes`, `review_iteration`, `agent_events`).
- **Interactive Infographic Reports**: Editorial light-theme reports featuring executive summaries, impact-coded key takeaways, KPI stat cards with deltas/trends, interactive **Recharts** visualizations (`bar`, `line`, `area`, `pie`, `composed`), chronological milestone timelines, sortable/filterable comparison tables, sticky table of contents, and clickable inline `[n]` citation drawers linking back to real grounded Google Search sources.
- **Publication-Quality PDF Export**: Server-side **WeasyPrint** generator renders multi-page editorial PDFs with sharp inline SVG vector charts generated directly from the report's quantitative data, stored in GCS and served via direct stream or V4 signed URL.
- **Versioned History & Iterative Amendments**: Every research report is persisted in Firestore with full version history (`v1`, `v2`, …). Submit follow-up instructions (e.g., *"Add a 5-year valuation DCF sensitivity table"*) from the docked **Amend This Report** bar to create new grounded versions while keeping earlier versions switchable.
- **Cross-Session Memory Bank**: Powered by **Vertex AI Agent Engine Memory Bank** (`memory_bank_config`), remembering each researcher profile's domain preferences, formatting choices, and recurring interests across sessions — inspectable live via the **Memory Bank** slide-over drawer.
- **Built-In Observability Console**: Full-stack **Cloud Trace + Cloud Logging + Cloud Monitoring** visibility directly inside the app: live KPI metrics, latency & token time-series, interactive **Gantt Trace Waterfall / Flamegraph** color-coded by span kind (`agent`, `llm`, `tool`, `node`), and a filterable Cloud Logs explorer.

---

## Screenshots (Live Production UI)

### 1. Live Ongoing Research & Right-Side Multi-Agent Delegation Graph
Watch the ADK v2 orchestrator fan out dynamically across parallel sub-topic researchers in real time, with animated delegation edges, active pulse indicators, an interactive Node Inspector, and a chronological Live Delegation Feed:

![Live Ongoing Research with Right-Side Multi-Agent Delegation Graph](docs/screenshots/02-live-agent-delegation.png)

*Mid-flight fan-in at `1280×800` as parallel sub-agents converge into `JoinNode` → `Consolidator`:*

![Live Delegation Fan-In and Consolidation View](docs/screenshots/03-delegation-consolidation.png)

### 2. Minimal Search Home & Persistent Research History
![Search Home View with Persistent History Sidebar](docs/screenshots/01-search-home.png)

### 3. Interactive Infographic Report, Versioned Amendments & Grounded Charts
Full editorial infographic report with `v1`/`v2` version switcher, holistic review score badge, sticky table of contents, GCS WeasyPrint PDF export, and docked **Amend This Report** bar:

![Interactive Infographic Report with v2 Amendment and Version Switcher](docs/screenshots/04-infographic-report.png)

Interactive Recharts visualizations, analytical insights, and clickable `[n]` inline grounded citation badges:

![Interactive Charts and Clickable Citation Badges](docs/screenshots/05-interactive-charts-citations.png)

### 4. Vertex AI Memory Bank & Cloud Observability Console
Cross-session researcher memories retrieved live from **Vertex AI Agent Engine Memory Bank**:

![Vertex AI Memory Bank Slide-Over Drawer](docs/screenshots/06-vertex-memory-bank.png)

Merged **Cloud Trace + ADK Gantt Trace Waterfall** (111+ spans across Agent Runtime, Firestore, and Gemini 4 Helium) alongside live formatted Cloud Logs:

![Observability Console with Cloud Trace Waterfall and Cloud Logs](docs/screenshots/07-observability-trace-waterfall.png)

---

## Architecture Overview

```mermaid
flowchart TB
    User["Researcher Browser (React 19 + Recharts + Tailwind)"]
    Hosting["Firebase Hosting (Static SPA + /api/** Rewrite)"]
    API["Cloud Function 2nd Gen: research-api (Public HTTP BFF)"]
    Queue["Cloud Tasks: research-jobs-queue (OIDC via worker_invoker_sa)"]
    Worker["Cloud Function 2nd Gen: research-worker (Private HTTP)"]
    Agent["Vertex AI Agent Runtime (ADK v2 Graph Workflow Container)"]
    Gemini["Vertex AI Gemini 4 Helium (gemini-helium @ global + Google Search)"]
    Memory["Vertex AI Sessions & Memory Bank (us-central1)"]
    FS["Cloud Firestore (Reports, Versions, Live Progress, Delegation Events)"]
    GCS["Cloud Storage (PDF Reports & ADK Artifacts)"]
    Obs["Cloud Observability (Cloud Trace + Cloud Logging + Cloud Monitoring)"]

    User --> Hosting
    Hosting -->|"/api/**"| API
    API -->|"202 Accepted + Enqueue (W3C traceparent)"| Queue
    API -->|"Read / List / Signed PDF URL / Telemetry"| FS
    API -->|"PDF Stream / V4 Signed URL"| GCS
    API -->|"Read Memories"| Memory
    API -->|"Query Traces, Logs, Metrics"| Obs
    Queue -->|"Authenticated OIDC POST"| Worker
    Worker -->|"POST /api/research/run?stream=true (NDJSON)"| Agent
    Agent -->|"Grounded Reasoning & Structured JSON"| Gemini
    Agent -->|"Short-Term Sessions & Long-Term Memories"| Memory
    Agent -->|"Live Progress + Delegation Feed + Final Report + Trace"| FS
    Agent -->|"WeasyPrint PDF + Inline SVG Charts"| GCS
    API -.->|"OTel Spans & Structured Logs"| Obs
    Worker -.->|"OTel Spans & Structured Logs"| Obs
    Agent -.->|"OTel Cloud Trace + Agent Telemetry"| Obs
```

### Google Cloud Stack

| Layer | GCP / Firebase Service | Region / Location | Access & Identity Model |
| :--- | :--- | :--- | :--- |
| **Web Frontend** | Firebase Hosting (`<project>-research.web.app`) | Global CDN | Public HTTPS SPA; rewrites `/api/**` to `research-api` |
| **Public REST API** | Cloud Functions 2nd Gen (`research-api`, Python 3.12, 1 GiB, 60s) | `us-central1` | Public (`allUsers` `roles/run.invoker`); runs as `api_fn_sa` |
| **Async Job Queue** | Cloud Tasks (`research-jobs-queue`, max 2 attempts) | `us-central1` | Enqueued by `api_fn_sa`; mints OIDC token as `worker_invoker_sa` |
| **Async Worker** | Cloud Functions 2nd Gen (`research-worker`, Python 3.12, 2 GiB, 900s) | `us-central1` | **Private** (`roles/run.invoker` granted ONLY to `worker_invoker_sa`); runs as `worker_fn_sa` |
| **Multi-Agent Engine** | Vertex AI Agent Runtime (`google_vertex_ai_reasoning_engine`, 2 vCPU, 4 GiB) | `us-central1` | Runs as `agent_runtime_sa`; container image pulled from Artifact Registry |
| **Foundation Model** | Vertex AI Gemini 4 Helium (`gemini-helium`) + Google Search Grounding | `global` | Invoked via `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GEMINI_MODEL_LOCATION=global` |
| **Session & Memory** | Vertex AI Sessions + Vertex AI Memory Bank (`text-embedding-005`) | `us-central1` | Managed via `roles/aiplatform.sessionUser` & `roles/aiplatform.memoryUser` |
| **Database** | Cloud Firestore (Native Mode, `(default)`) | `us-central1` | Direct client SDK denied (`firestore.rules`); server-side IAM only |
| **Object Storage** | Cloud Storage (`-research-reports`, `-functions-source`, `-agent-staging`) | `us-central1` | Uniform bucket-level access, `public_access_prevention = enforced`, `force_destroy = true` |
| **Container Registry** | Artifact Registry (`research-assistant` Docker repo) | `us-central1` | Cloud Build pushes immutable tagged images (+ `:latest`); last 10 retained |
| **Observability** | Cloud Trace + Cloud Logging + Cloud Monitoring (**No BigQuery**) | Project-wide | Native OTel export, log-based metrics, custom 8-tile Monitoring dashboard |

---

## Five Architectural Pillars

### 1. Tool & Interface Design
- **Isolated Grounded Search Agents**: ADK's native `google_search` grounding tool runs inside dedicated search-only `LlmAgent` nodes (`prelim_researcher`, per-subtopic researchers, and `refiner`) and is never mixed with custom `FunctionTool`s or Pydantic `output_schema` on the same agent, preserving automatic function calling and Vertex AI grounding metadata.
- **Deterministic Citation Extraction & Ranking**: An `after_model_callback` (`agent/app/citations.py`) extracts real titles, URLs, domains, and snippets from Gemini `grounding_metadata`, deduplicates URLs, and ranks the top 35 highest-signal unique citations (`select_top_citations`, max 3 per domain) into sequential `[1]`, `[2]`, … citations wired across KPIs, charts, timelines, tables, and prose.
- **Strict Typed Contracts**: Every stage boundary is enforced via Pydantic v2 schemas (`ResearchPlan`, `SubTopicFindings`, `InfographicReport`, `ReviewDecision`, `AgentDelegationEvent`) mirrored in TypeScript (`web/src/types/research.ts`).
- **Dual-Mode Agent Runtime HTTP Interface**: `agent/app/fast_api_app.py` serves both the native ADK / Reasoning Engine surface (`/run_sse`, `/api/reasoning_engine`, `/api/stream_reasoning_engine`) and a streaming `POST /research/run?stream=true` NDJSON endpoint reachable through Agent Runtime's `/api` passthrough.
- **Decoupled REST BFF (13 Endpoints)**: `functions/api` serves `/api/health`, `POST /api/research` (`202 Accepted` in <300 ms), `POST /api/reports/{id}/amend`, `GET /api/reports`, `GET /api/reports/{id}`, `GET /api/reports/{id}/versions/{v}`, `GET /api/reports/{id}/pdf?version={n}&mode=stream|url`, `DELETE /api/reports/{id}`, `GET /api/memory`, and `GET /api/observability/{metrics,traces,traces/{trace_id},logs}`.

### 2. Context & Memory
- **Short-Term Conversational & Workflow Context**: Runs on `VertexAiSessionService` in GCP (automatic fallback to `InMemorySessionService` locally) using Vertex AI–compliant hyphenated session IDs (`sess-...`), paired with `EventsCompactionConfig` (plus optional `ContextCacheConfig` via `ENABLE_CONTEXT_CACHE=true`).
- **Long-Term Researcher Memory (Vertex AI Memory Bank)**: Terraform provisions `context_spec.memory_bank_config` on the Reasoning Engine (`gemini-helium` @ `global`, `text-embedding-005`, 90-day TTL). At runtime, `VertexAiMemoryBankService` + `PreloadMemoryTool` recalls user preferences during `memory_recaller`, and an `after_agent_callback` persists newly learned preferences via `add_session_to_memory()`.
- **Multi-Version Document State**: Firestore stores both the live `research_reports/{report_id}` summary/progress document (using `pending_version` during amendments so failed runs never overwrite `current_version`) and immutable snapshots under `research_reports/{report_id}/versions/v{n}`.

### 3. Orchestration & Logic (ADK v2 Graph Workflow)
The core research engine (`agent/app/agent.py`) is built with the **Google ADK v2 Graph `Workflow` API** (`Workflow`, `@node`, `JoinNode`, `parallel_worker=True`, `Event(output=..., route=..., state=...)`, and `RetryConfig`):

```mermaid
flowchart LR
    A["1. context_loader (@node)"] --> B1["2a. prelim_researcher (google_search)"]
    A --> B2["2b. memory_recaller (PreloadMemoryTool)"]
    B1 --> J["JoinNode: initial_context_join"]
    B2 --> J
    J --> P["3. prepare_plan & planner (ResearchPlan)"]
    P --> D["4. split_subtopics (@node)"]
    D --> E["5. subtopic_researcher_worker (parallel_worker=True, x3-5, RetryConfig=3)"]
    E --> F["6. collect_findings (Fan-In & Citation Ranking)"]
    F --> G["7. consolidator & normalize_report (InfographicReport)"]
    G --> H["8. reviewer (ReviewDecision 0-10)"]
    H --> I{"9. route_review"}
    I -->|"revise & within budget"| R["10. refiner (Targeted google_search)"]
    R --> G
    I -->|"approve or cap reached"| K["11. publisher (SVG + WeasyPrint PDF + GCS + Firestore)"]
```

- **Real-Time Multi-Agent Delegation Telemetry**: `agent/app/progress_store.py` emits thread-safe `active_nodes`, `review_iteration`, and chronological `agent_events` (capped to the latest 40 handoffs across `delegate`, `search`, `memory`, `join`, `synthesize`, `review`, `refine`, `publish`) over both NDJSON streaming and Firestore so the sticky right-side `AgentDelegationPanel` animates live delegation handoffs and parallel sub-agent progress in real time.
- **Bounded Quality Loop & Latency Controls**: Search, planning, extraction, and review agents use `ThinkingConfig(thinking_level=LOW)` while `consolidator` uses full reasoning. `route_review` caps `standard` depth at 1 revision loop (`comprehensive` at 2) plus a 360s wall-clock deadline guard (`MAX_REVIEW_ELAPSED_SECONDS=360`), guaranteeing completion well inside the 900s Agent Runtime gateway timeout.
- **Resilient Gemini 4 Helium Configuration**: Agent Runtime, Sessions, and Memory Bank run in `us-central1` (`GCP_REGION` / `GOOGLE_CLOUD_LOCATION`), while `build_gemini_model()` pins Vertex AI Gemini 4 Helium calls to `global` (`GEMINI_MODEL_LOCATION=global`) with `HttpRetryOptions` exponential backoff (`attempts=6`, `429`/`5xx`).

### 4. Observability & Tracing (No BigQuery)
Observability relies strictly on **Cloud Trace, Cloud Logging, and Cloud Monitoring** (zero BigQuery datasets or log sinks):
- **ADK `ObservabilityPlugin(BasePlugin)`**: Captures start/end timestamps, durations, models, input/output token usage (`usage_metadata`), search query counts, errors, and OTel `trace_id` for every agent, LLM call, and tool execution, emitting structured JSON `INFO`/`ERROR` logs to stdout for Cloud Logging and persisting run span trees to Firestore.
- **Distributed W3C Trace Propagation**: `research-api` creates a root trace span and forwards the W3C `traceparent` header through Cloud Tasks into `research-worker` and onward into Agent Runtime (`get_fast_api_app(otel_to_cloud=True)` + `GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true`).
- **Cloud Monitoring & Logging IaC**: `infra/terraform/observability.tf` creates log-based metrics (`research_assistant_runs_completed`, `research_assistant_errors`) and a custom 8-tile **Cloud Monitoring Dashboard** tracking Agent Runtime throughput/latency, Memory Bank retrievals/mutations, Cloud Functions latency/memory, and Cloud Tasks dispatch health.
- **In-App Observability Console**: `GET /api/observability/metrics`, `/traces`, `/traces/{trace_id}`, and `/logs` merge live GCP Cloud Trace / Cloud Logging / Cloud Monitoring API data with rich ADK span attributes directly in the UI.

### 5. Infrastructure & Deployment Lifecycle
- **Modular Terraform (`infra/terraform/`)**: Uses `hashicorp/google` (`~> 8.0`) and `hashicorp/google-beta` (`~> 8.0`) to provision all 17 GCP APIs, 4 least-privilege service accounts (+ Vertex AI Reasoning Engine service agent bindings), 3 GCS buckets (`force_destroy = true`), Firestore database + composite index, Artifact Registry Docker repo, Vertex AI Agent Runtime (`deletion_policy = "FORCE"`, `memory_bank_config`, `lifecycle.ignore_changes` on container/source/deployment/agent_card specs to avoid drift), Cloud Tasks queue, both 2nd-gen Cloud Functions, Firebase Hosting site, and Cloud Monitoring/Logging resources.
- **Idempotent Lifecycle Scripts (`./deploy.sh` & `./destroy.sh`)**: Powered purely by Application Default Credentials (ADC — zero interactive `gcloud auth login` or `firebase login` required). `./deploy.sh` handles end-to-end Cloud Functions packaging, Cloud Build container builds, Terraform apply, Agent Runtime container rollouts, Firebase Hosting & Firestore Rules REST API deployment, and `/api/health` verification; `./destroy.sh` tears everything down cleanly including Cloud Tasks purges, bucket emptying, force-deleting Agent Runtime engines, and teardown verification.

---

## Repository Structure

```text
aiin5days-research-assistant/
├── agent/                          # ADK v2 Python multi-agent system & PDF generator
│   ├── app/
│   │   ├── agent.py                # ADK v2 Graph Workflow (11 nodes + parallel workers)
│   │   ├── fast_api_app.py         # FastAPI entrypoint (port 8080, /research/run, ADK routes)
│   │   ├── config.py               # Env config + Gemini 4 Helium (global) + HttpRetryOptions
│   │   ├── services.py             # Vertex AI Sessions, Memory Bank & GCS Artifact wiring
│   │   ├── schemas.py              # Canonical Pydantic v2 schemas (InfographicReport, etc.)
│   │   ├── citations.py            # Grounding metadata extraction & top-35 citation ranking
│   │   ├── progress_store.py       # Live Firestore progress, active_nodes & agent_events stream
│   │   ├── svg_charts.py           # Vector SVG chart generator (bar, line, area, pie, composed)
│   │   ├── pdf_generator.py        # Editorial HTML/CSS + WeasyPrint PDF renderer
│   │   └── observability.py        # ADK BasePlugin span recorder & structured JSON logger
│   ├── Dockerfile                  # Python 3.13 slim + WeasyPrint Pango/Cairo libs + uvicorn
│   ├── pyproject.toml
│   └── tests/                      # 20 unit tests (pytest)
├── functions/                      # 2nd-Gen Python Cloud Functions backend
│   ├── api/                        # Public REST BFF (entrypoint: api, 13 endpoints)
│   ├── worker/                     # Private Cloud Tasks async worker (entrypoint: worker)
│   ├── dev_server.py               # Local full-stack API + worker + animated demo server (:8081)
│   ├── pyproject.toml
│   └── tests/                      # 26 unit tests (pytest)
├── web/                            # React 19 + TypeScript + Tailwind v4 + Recharts SPA
│   ├── src/
│   │   ├── api/client.ts           # Typed /api/** client
│   │   ├── types/research.ts       # Canonical TypeScript report/delegation/trace/metrics types
│   │   └── components/             # SearchHome, LiveProgressView, AgentDelegationGraph,
│   │                               # AgentDelegationPanel, ReportView, ReportChart, ReportTimeline,
│   │                               # ComparisonTableView, CitationDrawer, HistorySidebar,
│   │                               # MemoryDrawer, ObservabilityView, TraceWaterfall, TopNav
│   ├── vite.config.ts              # Builds to web/dist; dev proxy /api -> :8081
│   └── package.json
├── infra/
│   ├── terraform/                  # Complete GCP & Firebase IaC (13 modular .tf files)
│   │   ├── providers.tf, variables.tf, outputs.tf, terraform.tfvars.example
│   │   ├── apis.tf, iam.tf, storage.tf, firestore.tf, artifact_registry.tf
│   │   ├── agent_runtime.tf, cloud_tasks.tf, cloud_functions.tf
│   │   ├── firebase_hosting.tf, observability.tf
│   └── firebase/                   # Firebase Hosting rewrites & Firestore rules/indexes
│       ├── firebase.json           # public: ../../web/dist, /api/** -> research-api
│       ├── .firebaserc.example
│       ├── firestore.rules
│       └── firestore.indexes.json
├── docs/
│   └── screenshots/                # Live production UI screenshots referenced in README
├── deploy.sh                       # One-command full-stack GCP + Firebase deployment
├── destroy.sh                      # One-command clean resource teardown & verification
└── README.md
```

---

## Local Development

### Prerequisites
- **Python 3.12+** (3.13 recommended) & **[uv](https://docs.astral.sh/uv/)**
- **Node.js 22+** & **npm**
- **Terraform 1.11+** (for infrastructure validation/deployment)
- **Google Cloud SDK (`gcloud`)** (for GCP deployment)
- *(Optional for local WeasyPrint PDF rendering on macOS)*: `brew install pango cairo gdk-pixbuf libffi` (automatically falls back to ReportLab if native Pango/GLib libs are absent locally; full WeasyPrint libs are bundled in `agent/Dockerfile`)

### 1. Run the Local Backend + Frontend (Zero GCP Setup Required)
`functions/dev_server.py` runs the full REST API + in-process async worker with pre-seeded demo reports, realistic parallel trace waterfalls, and an animated multi-agent delegation simulator (exercising `active_nodes`, `review_iteration`, and all 8 `agent_events` kinds):

```bash
# Terminal 1 — Start local REST API & async worker on http://localhost:8081
cd functions
uv sync
uv run python dev_server.py

# Terminal 2 — Start React Vite dev server on http://localhost:5173 (proxies /api -> :8081)
cd web
npm install
npm run dev
```

Open **http://localhost:5173** in your browser.

### 2. Run the ADK v2 Agent Server Locally (Optional Live Vertex AI Mode)
To connect the local backend to a real local ADK v2 Agent Runtime server calling live Vertex AI Gemini 4 Helium:

```bash
# Authenticate ADC once
gcloud auth application-default login
gcloud auth application-default set-quota-project your-gcp-project-id

# Terminal 1 — Run the ADK v2 FastAPI server on http://localhost:8080
cd agent
uv sync
GCP_PROJECT_ID=your-gcp-project-id \
GCP_REGION=us-central1 \
GEMINI_MODEL_ID=gemini-helium \
GEMINI_MODEL_LOCATION=global \
GOOGLE_GENAI_USE_VERTEXAI=TRUE \
uv run uvicorn app.fast_api_app:app --host 0.0.0.0 --port 8080

# Terminal 2 — Point functions/dev_server.py at the local agent
cd functions
AGENT_RUNTIME_LOCAL_URL=http://localhost:8080 uv run python dev_server.py
```

### 3. Run All Automated Checks Locally

```bash
# Agent unit tests (20 tests: schemas, ADK v2 graph, delegation events, SVG + PDF)
(cd agent && uv sync && uv run pytest -v)

# Cloud Functions unit tests (26 tests: 13 REST endpoints, worker NDJSON streaming, dev server)
(cd functions && uv sync && uv run pytest -v)

# Frontend TypeScript check & production bundle
(cd web && npm install && npx tsc --noEmit && npm run build)

# Infrastructure validation & lifecycle script syntax checks
(cd infra/terraform && terraform init -backend=false && terraform validate && terraform fmt -check)
bash -n deploy.sh && bash -n destroy.sh
```

---

## Deployment to Google Cloud & Firebase

### Step 1: Authenticate with Google Cloud (ADC)
`./deploy.sh` and `./destroy.sh` run cleanly using **Application Default Credentials (ADC)** alone — no separate `gcloud auth login` or interactive `firebase login` is required:

```bash
gcloud auth application-default login
gcloud auth application-default set-quota-project your-gcp-project-id
```

*(First-time Firebase project prerequisite: if Firebase has never been enabled on the target GCP project, open [Firebase Console](https://console.firebase.google.com/) once and add the project to accept Firebase Terms of Service.)*

### Step 2: Deploy Everything with `./deploy.sh`

```bash
./deploy.sh --project your-gcp-project-id --region us-central1
```

What `./deploy.sh` does automatically:
1. Runs preflight CLI & ADC checks (wires ADC token into `CLOUDSDK_AUTH_ACCESS_TOKEN` and prints exact login commands if expired).
2. Packages `functions/api` and `functions/worker` into content-hashed ZIP archives.
3. Bootstraps GCP APIs, IAM service accounts (+ `gcp-sa-aiplatform-re` Reasoning Engine bindings), GCS buckets, and Artifact Registry via Terraform.
4. Builds and pushes the `agent/` Docker image (`uvicorn app.fast_api_app:app --host 0.0.0.0 --port 8080`) via **Cloud Build** to Artifact Registry with an immutable timestamped tag plus `:latest`.
5. Applies full Terraform IaC (idempotently importing pre-enabled Firebase projects/sites and detecting existing `(default)` Firestore DBs): **Vertex AI Agent Runtime** (with **Memory Bank**), **Cloud Tasks**, **2nd-Gen Cloud Functions** (`research-api` public, `research-worker` private OIDC), **Firestore** database & composite index, **Firebase Hosting** site, and **Cloud Monitoring / Logging** observability.
6. Rolls out the newly built container image to an existing Agent Runtime engine via Vertex AI REST PATCH (respecting `lifecycle.ignore_changes`).
7. Builds the React SPA (`web/dist`) and deploys Hosting + Firestore security rules directly via the **Firebase Hosting & Firebase Rules REST APIs** authenticated with ADC.
8. Verifies `GET /api/health` and prints your live **Web App URL**, **API URL**, **Agent Runtime Resource Name**, **Cloud Trace URL**, and **Cloud Monitoring Dashboard URL**.

Useful flags:
- `--project <ID>` / `--region <REGION>` — Target any GCP project/region (also reads `GCP_PROJECT_ID` / `GCP_REGION`).
- `--skip-agent-build` — Skip Docker build when only updating Functions, Terraform, or Web UI.
- `--skip-web` — Deploy backend & infrastructure only.
- `--skip-adc-check` — Skip interactive ADC check when authenticating via `GOOGLE_APPLICATION_CREDENTIALS` / service account.

### Step 3: Clean Teardown with `./destroy.sh`

To cleanly delete all provisioned cloud resources and avoid ongoing charges:

```bash
# Interactive (prompts for project ID confirmation)
./destroy.sh --project your-gcp-project-id --region us-central1

# Non-interactive
./destroy.sh --project your-gcp-project-id --region us-central1 --yes
```

`./destroy.sh` purges queued Cloud Tasks, empties all GCS buckets, runs `terraform destroy -auto-approve` (with `deletion_policy = "FORCE"` on Agent Runtime so sessions & Memory Bank entries don't block deletion), cleans up any out-of-band Agent Runtime engines, removes generated local build/rc files, and verifies zero residual application resources remain.

---

## Troubleshooting

| Symptom | Cause & Fix |
| :--- | :--- |
| **`ADC missing or expired`** during `./deploy.sh` | Refresh local credentials: `gcloud auth application-default login && gcloud auth application-default set-quota-project <PROJECT_ID>`. |
| **`Firebase Tos Not Accepted`** on first deploy | Open `https://console.firebase.google.com/`, add your GCP project once to accept Firebase Terms of Service, then re-run `./deploy.sh` (it auto-imports the enabled Firebase project into Terraform state). |
| **`Firestore database (default) already exists`** | `./deploy.sh` auto-detects existing `(default)` databases and sets `create_default_firestore_db=false`. When running `terraform apply` manually, pass `-var="create_default_firestore_db=false"` or import the existing database into Terraform state. |
| **`403 PERMISSION_DENIED` on Sessions or Memory Bank** | Vertex AI Agent Engine uses dedicated predefined roles (`roles/aiplatform.sessionUser`, `roles/aiplatform.memoryUser`, `roles/aiplatform.memoryViewer`) in addition to `roles/aiplatform.user`. All are provisioned in `infra/terraform/iam.tf`; wait 1–2 minutes after initial apply for IAM propagation. |
| **Cloud Tasks → `research-worker` returns `401` / `403`** | Verify `WORKER_FUNCTION_URL` on `research-api` matches the exact Cloud Run `.run.app` URI (`service_config[0].uri`, used as the OIDC audience) and `worker_invoker_sa` has `roles/run.invoker` on `research-worker` (automatically wired in `infra/terraform/cloud_functions.tf`). |
| **Firebase Hosting `/api/**` returns `403 Forbidden`** | On Google Cloud organizations enforcing **`constraints/iam.managed.allowedPolicyMembers`** (managed Domain Restricted Sharing), granting `allUsers` `roles/run.invoker` on `research-api` is blocked until that constraint is set to **Not enforced** for the target project (distinct from legacy `constraints/iam.allowedPolicyMemberDomains`). |
| **Firebase Hosting `/api/**` returns `404`** | Ensure `research-api` deployed cleanly in the same region configured in `infra/firebase/firebase.json` (`us-central1`) and re-run `./deploy.sh --skip-agent-build`. |
| **WeasyPrint `OSError: cannot load library 'gobject-2.0'`** locally | On macOS, install native graphics libs (`brew install pango cairo gdk-pixbuf libffi`) and export `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`. Inside Docker (`agent/Dockerfile`), all system libraries are pre-installed. |
| **Agent Runtime container fails to pull image** | Confirm `service-<PROJECT_NUMBER>@gcp-sa-aiplatform-re.iam.gserviceaccount.com`, `google_project_service_identity.vertex_sa`, and `agent_runtime_sa` all hold `roles/artifactregistry.reader` on the `research-assistant` Docker repository (managed in `infra/terraform/artifact_registry.tf` & `iam.tf`). |
