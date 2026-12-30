import type {
  AgentEvent,
  AmendReportRequest,
  AmendReportResponse,
  ApprovalDecision,
  ApprovePlanRequest,
  ApprovePlanResponse,
  ChartSeries,
  ChartSpec,
  HealthResponse,
  InfographicReport,
  LogEntry,
  LogsResponse,
  MemoryResponse,
  ObservabilityMetrics,
  PendingPlanSubtopic,
  PendingResearchPlan,
  PipelineStage,
  ReportVersionDoc,
  ReportVersionSummary,
  ResearchReportRecord,
  ResearchReportSummary,
  StartResearchRequest,
  StartResearchResponse,
  SubTopicProgress,
  TraceDetail,
  TraceSpan,
  TracesResponse,
} from '@/types/research';
import { CHART_PALETTE, extractDomain } from '@/utils/format';

export class ApiError extends Error {
  status: number;
  body?: unknown;

  constructor(message: string, status: number, body?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let errBody: unknown = undefined;
    let errMsg = `Request failed (${response.status})`;
    try {
      errBody = await response.json();
      if (errBody && typeof errBody === 'object') {
        const obj = errBody as Record<string, unknown>;
        if (typeof obj.error === 'string') errMsg = obj.error;
        else if (typeof obj.detail === 'string') errMsg = obj.detail;
        else if (typeof obj.message === 'string') errMsg = obj.message;
      }
    } catch {
      const text = await response.text().catch(() => '');
      if (text) errMsg = text.slice(0, 200);
    }
    throw new ApiError(errMsg, response.status, errBody);
  }

  return (await response.json()) as T;
}

const DEFAULT_STAGES: PipelineStage[] = [
  { id: 'planning', label: 'Planning', status: 'pending' },
  { id: 'researching', label: 'Parallel Research', status: 'pending' },
  { id: 'consolidating', label: 'Consolidation', status: 'pending' },
  { id: 'reviewing', label: 'Holistic Review', status: 'pending' },
  { id: 'publishing', label: 'PDF & Publishing', status: 'pending' },
];

function normalizeChart(raw: Record<string, unknown>, idx: number): ChartSpec {
  const rawSeries = Array.isArray(raw.series) ? raw.series : [];
  const data = Array.isArray(raw.data)
    ? (raw.data as Record<string, string | number | null>[])
    : [];

  let xKey = typeof raw.x_key === 'string' && raw.x_key ? raw.x_key : 'name';
  if (data.length > 0 && !(xKey in data[0])) {
    const firstKey = Object.keys(data[0])[0];
    if (firstKey) xKey = firstKey;
  }

  const series: ChartSeries[] = rawSeries.map((s, sIdx) => {
    const item = s as Record<string, unknown>;
    const seriesType: ChartSeries['type'] =
      item.type === 'bar' || item.type === 'line' || item.type === 'area'
        ? item.type
        : undefined;
    return {
      key: String(item.key ?? item.dataKey ?? `series_${sIdx}`),
      label: String(item.label ?? item.name ?? item.key ?? `Series ${sIdx + 1}`),
      color:
        typeof item.color === 'string' && item.color
          ? item.color
          : CHART_PALETTE[sIdx % CHART_PALETTE.length],
      type: seriesType,
    };
  });

  // Fallback series inference if pie or missing series
  if (series.length === 0 && data.length > 0) {
    const numericKeys = Object.keys(data[0]).filter(
      (k) => k !== xKey && typeof data[0][k] === 'number',
    );
    numericKeys.forEach((k, kIdx) => {
      series.push({
        key: k,
        label: k.replace(/_/g, ' '),
        color: CHART_PALETTE[kIdx % CHART_PALETTE.length],
        type: undefined,
      });
    });
  }

  const rawType = String(raw.chart_type ?? raw.type ?? 'bar').toLowerCase();
  const chart_type = (
    ['bar', 'line', 'area', 'pie', 'composed'].includes(rawType) ? rawType : 'bar'
  ) as ChartSpec['chart_type'];

  return {
    id: String(raw.id ?? `chart_${idx + 1}`),
    title: String(raw.title ?? `Chart ${idx + 1}`),
    subtitle: typeof raw.subtitle === 'string' ? raw.subtitle : undefined,
    chart_type,
    x_key: xKey,
    series,
    data,
    unit: typeof raw.unit === 'string' ? raw.unit : undefined,
    insight: typeof raw.insight === 'string' ? raw.insight : undefined,
    citation_ids: Array.isArray(raw.citation_ids)
      ? raw.citation_ids.map((n) => Number(n)).filter((n) => !Number.isNaN(n))
      : [],
  };
}

export function normalizeInfographicReport(raw: unknown): InfographicReport | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  if (!obj.title && !obj.executive_summary && !Array.isArray(obj.sections)) {
    return null;
  }

  const sourcesRaw = Array.isArray(obj.sources) ? obj.sources : [];
  const sources = sourcesRaw.map((s, idx) => {
    const item = s as Record<string, unknown>;
    const url = String(item.url ?? '');
    return {
      id: typeof item.id === 'number' ? item.id : Number(item.id) || idx + 1,
      title: String(item.title ?? extractDomain(url)),
      url,
      domain: extractDomain(url, typeof item.domain === 'string' ? item.domain : undefined),
      snippet: typeof item.snippet === 'string' ? item.snippet : undefined,
      accessed_at: typeof item.accessed_at === 'string' ? item.accessed_at : undefined,
    };
  });

  const kpisRaw = Array.isArray(obj.kpis) ? obj.kpis : [];
  const kpis = kpisRaw.map((k) => {
    const item = k as Record<string, unknown>;
    const trendRaw = String(item.trend ?? 'flat').toLowerCase();
    return {
      label: String(item.label ?? ''),
      value: String(item.value ?? '—'),
      delta: item.delta !== undefined && item.delta !== null ? String(item.delta) : null,
      trend: (trendRaw === 'up' || trendRaw === 'down' ? trendRaw : 'flat') as
        | 'up'
        | 'down'
        | 'flat',
      context: typeof item.context === 'string' ? item.context : undefined,
      citation_ids: Array.isArray(item.citation_ids)
        ? item.citation_ids.map(Number).filter((n) => !Number.isNaN(n))
        : [],
    };
  });

  const takeawaysRaw = Array.isArray(obj.key_takeaways) ? obj.key_takeaways : [];
  const key_takeaways = takeawaysRaw.map((t) => {
    const item = t as Record<string, unknown>;
    const impactRaw = String(item.impact ?? 'neutral').toLowerCase();
    return {
      title: String(item.title ?? ''),
      detail: String(item.detail ?? ''),
      impact: (
        impactRaw === 'positive' || impactRaw === 'risk' ? impactRaw : 'neutral'
      ) as 'positive' | 'neutral' | 'risk',
    };
  });

  const chartsRaw = Array.isArray(obj.charts) ? obj.charts : [];
  const charts = chartsRaw.map((c, idx) => normalizeChart(c as Record<string, unknown>, idx));

  const timelineRaw = Array.isArray(obj.timeline) ? obj.timeline : [];
  const timeline = timelineRaw.map((e) => {
    const item = e as Record<string, unknown>;
    return {
      date: String(item.date ?? ''),
      title: String(item.title ?? ''),
      description: String(item.description ?? ''),
      significance: (String(item.significance ?? 'medium').toLowerCase() === 'high'
        ? 'high'
        : 'medium') as 'high' | 'medium',
      citation_ids: Array.isArray(item.citation_ids)
        ? item.citation_ids.map(Number).filter((n) => !Number.isNaN(n))
        : [],
    };
  });

  const tablesRaw = Array.isArray(obj.comparison_tables) ? obj.comparison_tables : [];
  const comparison_tables = tablesRaw.map((tb, idx) => {
    const item = tb as Record<string, unknown>;
    return {
      id: String(item.id ?? `table_${idx + 1}`),
      title: String(item.title ?? `Comparison Table ${idx + 1}`),
      columns: Array.isArray(item.columns) ? item.columns.map(String) : [],
      rows: Array.isArray(item.rows)
        ? (item.rows as unknown[]).map((r) => (Array.isArray(r) ? r.map((c) => (typeof c === 'number' ? c : String(c ?? ''))) : []))
        : [],
      citation_ids: Array.isArray(item.citation_ids)
        ? item.citation_ids.map(Number).filter((n) => !Number.isNaN(n))
        : [],
    };
  });

  const sectionsRaw = Array.isArray(obj.sections) ? obj.sections : [];
  const sections = sectionsRaw.map((sec, idx) => {
    const item = sec as Record<string, unknown>;
    const rawCallout = item.callout as Record<string, unknown> | null | undefined;
    const callout =
      rawCallout && (rawCallout.text || rawCallout.title)
        ? {
            type: (['insight', 'warning', 'quote', 'stat'].includes(String(rawCallout.type))
              ? String(rawCallout.type)
              : 'insight') as 'insight' | 'warning' | 'quote' | 'stat',
            title: String(rawCallout.title ?? ''),
            text: String(rawCallout.text ?? ''),
          }
        : null;

    return {
      id: String(item.id ?? `section_${idx + 1}`),
      heading: String(item.heading ?? item.title ?? `Section ${idx + 1}`),
      summary: typeof item.summary === 'string' ? item.summary : undefined,
      body_markdown: String(item.body_markdown ?? item.body ?? ''),
      callout,
      chart_ids: Array.isArray(item.chart_ids) ? item.chart_ids.map(String) : [],
      table_ids: Array.isArray(item.table_ids) ? item.table_ids.map(String) : [],
      citation_ids: Array.isArray(item.citation_ids)
        ? item.citation_ids.map(Number).filter((n) => !Number.isNaN(n))
        : [],
    };
  });

  return {
    title: String(obj.title ?? 'Research Report'),
    subtitle: String(obj.subtitle ?? ''),
    category: String(obj.category ?? 'Deep Research'),
    generated_date: String(obj.generated_date ?? new Date().toISOString()),
    reading_time_minutes: Number(obj.reading_time_minutes) || 6,
    executive_summary: String(obj.executive_summary ?? ''),
    key_takeaways,
    kpis,
    charts,
    timeline,
    comparison_tables,
    sections,
    methodology_and_limitations:
      typeof obj.methodology_and_limitations === 'string'
        ? obj.methodology_and_limitations
        : undefined,
    sources,
  };
}

function normalizeStages(raw: unknown): PipelineStage[] {
  if (!Array.isArray(raw) || raw.length === 0) return DEFAULT_STAGES;
  return raw.map((st, idx) => {
    const item = st as Record<string, unknown>;
    const id = String(item.id ?? item.stage ?? item.name ?? DEFAULT_STAGES[idx]?.id ?? `stage_${idx}`);
    const defaultLabel = DEFAULT_STAGES.find((d) => d.id === id)?.label ?? id;
    const statusRaw = String(item.status ?? 'pending').toLowerCase();
    const status = (
      ['pending', 'running', 'completed', 'failed', 'skipped'].includes(statusRaw)
        ? statusRaw
        : statusRaw === 'in_progress' || statusRaw === 'active'
          ? 'running'
          : statusRaw === 'done'
            ? 'completed'
            : 'pending'
    ) as PipelineStage['status'];

    return {
      id,
      label: String(item.label ?? item.name ?? defaultLabel),
      status,
      started_at: typeof item.started_at === 'string' ? item.started_at : null,
      completed_at: typeof item.completed_at === 'string' ? item.completed_at : null,
      duration_ms: typeof item.duration_ms === 'number' ? item.duration_ms : null,
      detail: typeof item.detail === 'string' ? item.detail : null,
    };
  });
}

function normalizeSubtopics(raw: unknown): SubTopicProgress[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((st, idx) => {
    const item = st as Record<string, unknown>;
    const rawStatus = String(item.status ?? 'queued').toLowerCase();
    const status = (
      ['queued', 'pending', 'running', 'searching', 'completed', 'failed'].includes(rawStatus)
        ? rawStatus
        : rawStatus === 'done'
          ? 'completed'
          : rawStatus === 'in_progress'
            ? 'running'
            : 'queued'
    ) as SubTopicProgress['status'];

    const queriesRaw = item.queries ?? item.search_queries ?? [];
    const queries = Array.isArray(queriesRaw) ? queriesRaw.map(String) : [];

    return {
      id: String(item.id ?? `subtopic_${idx + 1}`),
      title: String(item.title ?? item.name ?? `Sub-topic ${idx + 1}`),
      status,
      queries,
      sources_found: Number(item.sources_found ?? item.sources_count ?? 0) || 0,
      summary: typeof item.summary === 'string' ? item.summary : undefined,
      duration_ms: typeof item.duration_ms === 'number' ? item.duration_ms : null,
    };
  });
}

function normalizeAgentEvents(raw: unknown): AgentEvent[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((ev, idx) => {
      if (!ev || typeof ev !== 'object') return null;
      const item = ev as Record<string, unknown>;
      return {
        id: String(item.id ?? `evt_${idx + 1}`),
        timestamp: String(item.timestamp ?? ''),
        from_agent: String(item.from_agent ?? 'orchestrator'),
        to_agent: String(item.to_agent ?? item.node_id ?? 'agent'),
        node_id: String(item.node_id ?? item.to_agent ?? ''),
        kind: String(item.kind ?? 'delegate'),
        label: String(item.label ?? ''),
        detail: String(item.detail ?? ''),
        status: String(item.status ?? 'running'),
      };
    })
    .filter((ev): ev is AgentEvent => ev !== null && Boolean(ev.label || ev.detail));
}

function normalizePendingPlan(raw: unknown): PendingResearchPlan | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  const rawSubs = Array.isArray(obj.subtopics) ? obj.subtopics : [];
  const subtopics: PendingPlanSubtopic[] = rawSubs.map((st, idx) => {
    const item = st as Record<string, unknown>;
    const rawQs = item.research_questions ?? item.questions ?? [];
    const rawMetrics = item.key_metrics_to_find ?? item.key_metrics ?? [];
    return {
      id: String(item.id ?? `sub_${idx + 1}`),
      title: String(item.title ?? `Sub-topic ${idx + 1}`),
      research_questions: Array.isArray(rawQs) ? rawQs.map(String).filter(Boolean) : [],
      suggested_visual_type:
        typeof item.suggested_visual_type === 'string' ? item.suggested_visual_type : undefined,
      key_metrics_to_find: Array.isArray(rawMetrics) ? rawMetrics.map(String).filter(Boolean) : [],
    };
  });
  return {
    title_idea: typeof obj.title_idea === 'string' ? obj.title_idea : undefined,
    research_angle: typeof obj.research_angle === 'string' ? obj.research_angle : undefined,
    category: typeof obj.category === 'string' ? obj.category : undefined,
    subtopics,
  };
}

function normalizeApprovalDecision(raw: unknown): ApprovalDecision | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.approved !== 'boolean') return null;
  return {
    approved: obj.approved,
    notes: typeof obj.notes === 'string' ? obj.notes : null,
    edited: Boolean(obj.edited),
    decided_at: typeof obj.decided_at === 'string' ? obj.decided_at : undefined,
  };
}

function normalizeReportRecord(raw: Record<string, unknown>): ResearchReportRecord {
  const reportObj = normalizeInfographicReport(raw.report ?? raw.infographic_report);
  const stages = normalizeStages(raw.stages ?? raw.pipeline_stages);
  const subtopics = normalizeSubtopics(raw.subtopics ?? raw.sub_topics);
  const active_nodes = Array.isArray(raw.active_nodes)
    ? raw.active_nodes.map(String).filter(Boolean)
    : [];
  const review_iteration =
    Number(
      raw.review_iteration ??
        (raw.review_summary as Record<string, unknown> | undefined)?.iterations ??
        0,
    ) || 0;
  const agent_events = normalizeAgentEvents(raw.agent_events);

  const rawMemories = raw.recalled_memories ?? raw.memory_context ?? [];
  const recalled_memories = Array.isArray(rawMemories)
    ? rawMemories.map((m) =>
        typeof m === 'string' ? m : String((m as Record<string, unknown>).fact ?? ''),
      ).filter(Boolean)
    : [];

  const versionsRaw = Array.isArray(raw.versions) ? raw.versions : [];
  const versions: ReportVersionSummary[] = versionsRaw.map((v, idx) => {
    const item = v as Record<string, unknown>;
    return {
      version: Number(item.version) || idx + 1,
      amendment_prompt:
        typeof item.amendment_prompt === 'string'
          ? item.amendment_prompt
          : typeof item.instruction === 'string'
            ? item.instruction
            : null,
      created_at: String(item.created_at ?? raw.created_at ?? ''),
      pdf_available: Boolean(item.pdf_available),
      review_summary: (item.review_summary as ResearchReportRecord['review_summary']) ?? null,
    };
  });

  const currentVersion = Number(raw.current_version) || Math.max(versions.length, 1);

  return {
    report_id: String(raw.report_id ?? raw.id ?? ''),
    user_id: String(raw.user_id ?? 'default-researcher'),
    session_id: typeof raw.session_id === 'string' ? raw.session_id : undefined,
    topic: String(raw.topic ?? reportObj?.title ?? 'Untitled Research'),
    title: typeof raw.title === 'string' && raw.title ? raw.title : reportObj?.title,
    category: typeof raw.category === 'string' && raw.category ? raw.category : reportObj?.category,
    depth: raw.depth === 'comprehensive' ? 'comprehensive' : 'standard',
    focus_areas: Array.isArray(raw.focus_areas) ? raw.focus_areas.map(String) : undefined,
    status: (
      [
        'queued',
        'running',
        'researching',
        'awaiting_approval',
        'completed',
        'failed',
        'cancelled',
      ].includes(String(raw.status))
        ? String(raw.status)
        : 'running'
    ) as ResearchReportRecord['status'],
    progress_pct: Number(raw.progress_pct ?? 0) || 0,
    current_stage: typeof raw.current_stage === 'string' ? raw.current_stage : undefined,
    current_version: currentVersion,
    pending_version:
      typeof raw.pending_version === 'number' ? raw.pending_version : null,
    trace_id:
      typeof raw.trace_id === 'string'
        ? raw.trace_id
        : typeof (raw.telemetry as Record<string, unknown> | undefined)?.trace_id === 'string'
          ? String((raw.telemetry as Record<string, unknown>).trace_id)
          : null,
    amendment_instruction:
      typeof raw.amendment_instruction === 'string' ? raw.amendment_instruction : null,
    require_plan_approval:
      typeof raw.require_plan_approval === 'boolean' ? raw.require_plan_approval : undefined,
    hitl_interrupt_id:
      typeof raw.hitl_interrupt_id === 'string' ? raw.hitl_interrupt_id : null,
    pending_plan: normalizePendingPlan(raw.pending_plan),
    approval_decision: normalizeApprovalDecision(raw.approval_decision),
    pdf_available: Boolean(raw.pdf_available || raw.pdf_gcs_uri),
    pdf_gcs_uri: typeof raw.pdf_gcs_uri === 'string' ? raw.pdf_gcs_uri : null,
    created_at: String(raw.created_at ?? new Date().toISOString()),
    updated_at: typeof raw.updated_at === 'string' ? raw.updated_at : undefined,
    total_tokens:
      Number(
        raw.total_tokens ??
          (raw.telemetry as Record<string, unknown> | undefined)?.total_tokens ??
          0,
      ) || undefined,
    total_duration_ms:
      Number(
        raw.total_duration_ms ??
          (raw.telemetry as Record<string, unknown> | undefined)?.total_duration_ms ??
          0,
      ) || undefined,
    sources_count:
      Number(raw.sources_count ?? reportObj?.sources.length ?? 0) || undefined,
    error: typeof raw.error === 'string' ? raw.error : null,
    stages,
    subtopics,
    recalled_memories,
    active_nodes,
    review_iteration,
    agent_events,
    report: reportObj,
    review_summary: (raw.review_summary as ResearchReportRecord['review_summary']) ?? null,
    telemetry: (raw.telemetry as ResearchReportRecord['telemetry']) ?? null,
    versions,
  };
}

function normalizeSpan(raw: Record<string, unknown>, idx: number): TraceSpan {
  const attrs =
    raw.attributes && typeof raw.attributes === 'object'
      ? (raw.attributes as Record<string, unknown>)
      : undefined;

  const model =
    typeof raw.model === 'string'
      ? raw.model
      : typeof attrs?.model === 'string'
        ? attrs.model
        : typeof attrs?.['gen_ai.request.model'] === 'string'
          ? String(attrs['gen_ai.request.model'])
          : null;

  const rawIn = raw.input_tokens ?? attrs?.input_tokens ?? attrs?.['gen_ai.usage.input_tokens'];
  const rawOut = raw.output_tokens ?? attrs?.output_tokens ?? attrs?.['gen_ai.usage.output_tokens'];
  const rawTotal = raw.total_tokens ?? attrs?.total_tokens;

  const inputTokens = typeof rawIn === 'number' ? rawIn : rawIn !== undefined ? Number(rawIn) || null : null;
  const outputTokens = typeof rawOut === 'number' ? rawOut : rawOut !== undefined ? Number(rawOut) || null : null;
  const totalTokens =
    typeof rawTotal === 'number'
      ? rawTotal
      : inputTokens !== null || outputTokens !== null
        ? (inputTokens ?? 0) + (outputTokens ?? 0)
        : null;

  return {
    span_id: String(raw.span_id ?? raw.id ?? `span_${idx}`),
    parent_span_id:
      typeof raw.parent_span_id === 'string' && raw.parent_span_id ? raw.parent_span_id : null,
    name: String(raw.name ?? 'span'),
    service: typeof raw.service === 'string' ? raw.service : undefined,
    kind: String(raw.kind ?? raw.span_kind ?? 'node').toLowerCase(),
    start_offset_ms: Number(raw.start_offset_ms ?? raw.offset_ms ?? 0) || 0,
    duration_ms: Math.max(1, Number(raw.duration_ms ?? 0) || 0),
    status: String(raw.status ?? 'ok').toLowerCase(),
    model,
    input_tokens: inputTokens,
    output_tokens: outputTokens,
    total_tokens: totalTokens,
    attributes: attrs,
  };
}

export const apiClient = {
  async getHealth(): Promise<HealthResponse> {
    return requestJson<HealthResponse>('/api/health');
  },

  async startResearch(payload: StartResearchRequest): Promise<StartResearchResponse> {
    return requestJson<StartResearchResponse>('/api/research', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async amendReport(
    reportId: string,
    payload: AmendReportRequest,
  ): Promise<AmendReportResponse> {
    return requestJson<AmendReportResponse>(`/api/reports/${encodeURIComponent(reportId)}/amend`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async approvePlan(
    reportId: string,
    payload: ApprovePlanRequest,
  ): Promise<ApprovePlanResponse> {
    return requestJson<ApprovePlanResponse>(
      `/api/reports/${encodeURIComponent(reportId)}/approve`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  },

  async listReports(userId: string, limit = 30): Promise<ResearchReportSummary[]> {
    const params = new URLSearchParams({ user_id: userId, limit: String(limit) });
    const data = await requestJson<
      ResearchReportSummary[] | { reports: ResearchReportSummary[] }
    >(`/api/reports?${params.toString()}`);
    const list = Array.isArray(data) ? data : Array.isArray(data.reports) ? data.reports : [];
    return list.map((item) => ({
      ...item,
      progress_pct: Number(item.progress_pct ?? 0) || 0,
      current_version: Number(item.current_version ?? 1) || 1,
      pdf_available: Boolean(item.pdf_available),
    }));
  },

  async getReport(reportId: string): Promise<ResearchReportRecord> {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/reports/${encodeURIComponent(reportId)}`,
    );
    return normalizeReportRecord(raw);
  },

  async getReportVersion(reportId: string, version: number): Promise<ReportVersionDoc> {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/reports/${encodeURIComponent(reportId)}/versions/${version}`,
    );
    const report = normalizeInfographicReport(raw.report ?? raw.infographic_report);
    if (!report) {
      throw new ApiError('Report version payload is missing report content', 500);
    }
    return {
      report_id: String(raw.report_id ?? reportId),
      version: Number(raw.version ?? version),
      amendment_prompt:
        typeof raw.amendment_prompt === 'string' ? raw.amendment_prompt : null,
      created_at: String(raw.created_at ?? ''),
      pdf_available: Boolean(raw.pdf_available ?? raw.pdf_gcs_uri),
      pdf_gcs_uri: typeof raw.pdf_gcs_uri === 'string' ? raw.pdf_gcs_uri : null,
      report,
      review_summary: (raw.review_summary as ReportVersionDoc['review_summary']) ?? null,
      telemetry: (raw.telemetry as ReportVersionDoc['telemetry']) ?? null,
    };
  },

  getPdfDownloadUrl(reportId: string, version?: number): string {
    const params = new URLSearchParams();
    if (version !== undefined) params.set('version', String(version));
    const qs = params.toString();
    return `/api/reports/${encodeURIComponent(reportId)}/pdf${qs ? `?${qs}` : ''}`;
  },

  async downloadReportPdf(reportId: string, version?: number, filenameHint?: string): Promise<void> {
    const url = this.getPdfDownloadUrl(reportId, version);
    const response = await fetch(url);
    if (!response.ok) {
      throw new ApiError(`Failed to download PDF (${response.status})`, response.status);
    }
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename\*?=(?:UTF-8''|")?([^";\n]+)/i);
    const safeSlug = (filenameHint || reportId)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 60);
    const filename = match?.[1]?.replace(/"/g, '') || `${safeSlug || 'research-report'}-v${version ?? 1}.pdf`;

    const blobUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = blobUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 4000);
  },

  async deleteReport(reportId: string): Promise<void> {
    await requestJson<unknown>(`/api/reports/${encodeURIComponent(reportId)}`, {
      method: 'DELETE',
    });
  },

  async getMemories(userId: string): Promise<MemoryResponse> {
    const params = new URLSearchParams({ user_id: userId });
    const raw = await requestJson<
      MemoryResponse & { pii_redaction?: { enabled?: boolean; engine?: string } }
    >(`/api/memory?${params.toString()}`);
    return {
      user_id: raw.user_id || userId,
      source: raw.source || 'local_store',
      memories: Array.isArray(raw.memories) ? raw.memories : [],
      pii_redacted: raw.pii_redacted ?? raw.pii_redaction?.enabled,
      dlp_engine: raw.dlp_engine ?? raw.pii_redaction?.engine,
    };
  },

  async getTraces(limit = 25, reportId?: string): Promise<TracesResponse> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (reportId) params.set('report_id', reportId);
    const raw = await requestJson<Record<string, unknown>>(
      `/api/observability/traces?${params.toString()}`,
    );
    const rawTraces = Array.isArray(raw.traces) ? raw.traces : [];
    const traces = rawTraces.map((item) => {
      const tr = item as Record<string, unknown>;
      const title =
        typeof tr.report_title === 'string' && tr.report_title
          ? tr.report_title
          : typeof tr.topic === 'string' && tr.topic
            ? tr.topic
            : typeof tr.name === 'string' && tr.name
              ? tr.name
              : `Trace ${String(tr.trace_id ?? '').slice(0, 8)}`;
      return {
        trace_id: String(tr.trace_id ?? ''),
        report_id: typeof tr.report_id === 'string' ? tr.report_id : null,
        name: String(tr.name ?? title),
        report_title: title,
        topic: title,
        service: typeof tr.service === 'string' ? tr.service : undefined,
        model: typeof tr.model === 'string' ? tr.model : undefined,
        status: String(tr.status ?? 'ok'),
        start_time: String(tr.start_time ?? new Date().toISOString()),
        duration_ms: Number(tr.duration_ms ?? tr.total_duration_ms ?? 0) || 0,
        span_count: Number(tr.span_count ?? 0) || 0,
        total_tokens: typeof tr.total_tokens === 'number' ? tr.total_tokens : undefined,
        source: typeof tr.source === 'string' ? tr.source : undefined,
      };
    });
    return {
      traces,
      console_base_url:
        typeof raw.console_base_url === 'string'
          ? raw.console_base_url
          : typeof raw.console_url === 'string'
            ? raw.console_url
            : undefined,
    };
  },

  async getTraceDetail(traceId: string): Promise<TraceDetail> {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/observability/traces/${encodeURIComponent(traceId)}`,
    );
    const spansRaw = Array.isArray(raw.spans) ? raw.spans : [];
    const spans = spansRaw.map((s, idx) => normalizeSpan(s as Record<string, unknown>, idx));
    const duration =
      Number(raw.total_duration_ms ?? raw.duration_ms) ||
      spans.reduce((max, s) => Math.max(max, s.start_offset_ms + s.duration_ms), 1);
    const reportTitle =
      typeof raw.report_title === 'string'
        ? raw.report_title
        : typeof raw.topic === 'string'
          ? raw.topic
          : undefined;
    return {
      trace_id: String(raw.trace_id ?? traceId),
      report_id: typeof raw.report_id === 'string' ? raw.report_id : null,
      name: String(raw.name ?? reportTitle ?? 'Research Workflow'),
      report_title: reportTitle,
      topic: reportTitle,
      model: typeof raw.model === 'string' ? raw.model : undefined,
      status: String(raw.status ?? 'ok'),
      start_time: String(raw.start_time ?? new Date().toISOString()),
      duration_ms: duration,
      total_duration_ms: duration,
      total_input_tokens:
        typeof raw.total_input_tokens === 'number' ? raw.total_input_tokens : undefined,
      total_output_tokens:
        typeof raw.total_output_tokens === 'number' ? raw.total_output_tokens : undefined,
      total_tokens: typeof raw.total_tokens === 'number' ? raw.total_tokens : undefined,
      spans,
      console_url: typeof raw.console_url === 'string' ? raw.console_url : undefined,
    };
  },

  async getLogs(opts: {
    severity?: string;
    service?: string;
    q?: string;
    limit?: number;
  }): Promise<LogsResponse> {
    const params = new URLSearchParams();
    if (opts.severity && opts.severity !== 'ALL') params.set('severity', opts.severity);
    else params.set('severity', 'ALL');
    if (opts.service && opts.service !== 'ALL') params.set('service', opts.service);
    else params.set('service', 'ALL');
    if (opts.q) params.set('q', opts.q);
    params.set('limit', String(opts.limit ?? 100));

    const raw = await requestJson<
      | {
          logs?: LogEntry[];
          console_base_url?: string;
          console_url?: string;
          pii_redacted?: boolean;
          dlp_engine?: string;
          pii_redaction?: { enabled?: boolean; engine?: string };
        }
      | LogEntry[]
    >(`/api/observability/logs?${params.toString()}`);
    if (Array.isArray(raw)) {
      return { logs: raw };
    }
    return {
      logs: Array.isArray(raw.logs) ? raw.logs : [],
      console_base_url: raw.console_base_url ?? raw.console_url,
      pii_redacted: raw.pii_redacted ?? raw.pii_redaction?.enabled,
      dlp_engine: raw.dlp_engine ?? raw.pii_redaction?.engine,
    };
  },

  async getMetrics(windowHours = 24): Promise<ObservabilityMetrics> {
    const params = new URLSearchParams({ window_hours: String(windowHours) });
    const raw = await requestJson<ObservabilityMetrics>(
      `/api/observability/metrics?${params.toString()}`,
    );
    return {
      window_hours: raw.window_hours ?? windowHours,
      total_reports: raw.total_reports ?? 0,
      completed_reports: raw.completed_reports ?? 0,
      failed_reports: raw.failed_reports ?? 0,
      running_reports: raw.running_reports,
      success_rate_pct: raw.success_rate_pct ?? 0,
      avg_duration_ms: raw.avg_duration_ms ?? 0,
      p95_duration_ms: raw.p95_duration_ms ?? 0,
      total_input_tokens: raw.total_input_tokens ?? 0,
      total_output_tokens: raw.total_output_tokens ?? 0,
      total_tokens: raw.total_tokens ?? 0,
      avg_review_iterations: raw.avg_review_iterations ?? 0,
      estimated_cost_usd: raw.estimated_cost_usd ?? 0,
      timeseries: Array.isArray(raw.timeseries) ? raw.timeseries : [],
      console_url: raw.console_url,
      console_base_url: raw.console_base_url ?? raw.console_url,
    };
  },
};
