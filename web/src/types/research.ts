export type ResearchDepth = 'standard' | 'comprehensive';

export type ReportStatus =
  | 'queued'
  | 'running'
  | 'researching'
  | 'awaiting_approval'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type StageStatus = 'pending' | 'running' | 'completed' | 'failed' | 'skipped';

export interface KeyTakeaway {
  title: string;
  detail: string;
  impact: 'positive' | 'neutral' | 'risk';
}

export interface KpiStat {
  label: string;
  value: string;
  delta?: string | null;
  trend: 'up' | 'down' | 'flat';
  context?: string;
  citation_ids: number[];
}

export interface ChartSeries {
  key: string;
  label: string;
  color?: string;
  type?: 'bar' | 'line' | 'area';
}

export type ChartType = 'bar' | 'line' | 'area' | 'pie' | 'composed';

export interface ChartSpec {
  id: string;
  title: string;
  subtitle?: string;
  chart_type: ChartType;
  x_key: string;
  series: ChartSeries[];
  data: Record<string, string | number | null>[];
  unit?: string;
  insight?: string;
  citation_ids: number[];
}

export interface TimelineEvent {
  date: string;
  title: string;
  description: string;
  significance: 'high' | 'medium';
  citation_ids: number[];
}

export interface ComparisonTable {
  id: string;
  title: string;
  columns: string[];
  rows: (string | number)[][];
  citation_ids: number[];
}

export interface SectionCallout {
  type: 'insight' | 'warning' | 'quote' | 'stat';
  title: string;
  text: string;
}

export interface ReportSection {
  id: string;
  heading: string;
  summary?: string;
  body_markdown: string;
  callout?: SectionCallout | null;
  chart_ids: string[];
  table_ids: string[];
  citation_ids: number[];
}

export interface SourceCitation {
  id: number;
  title: string;
  url: string;
  domain: string;
  snippet?: string;
  accessed_at?: string;
}

export interface InfographicReport {
  title: string;
  subtitle: string;
  category: string;
  generated_date: string;
  reading_time_minutes: number;
  executive_summary: string;
  key_takeaways: KeyTakeaway[];
  kpis: KpiStat[];
  charts: ChartSpec[];
  timeline: TimelineEvent[];
  comparison_tables: ComparisonTable[];
  sections: ReportSection[];
  methodology_and_limitations?: string;
  sources: SourceCitation[];
}

export interface ReviewSummary {
  verdict?: 'approve' | 'revise';
  score: number;
  iterations?: number;
  strengths?: string[];
  gaps?: string[];
}

export interface PipelineStage {
  id: string;
  label: string;
  status: StageStatus;
  started_at?: string | null;
  completed_at?: string | null;
  duration_ms?: number | null;
  detail?: string | null;
}

export interface SubTopicProgress {
  id: string;
  title: string;
  status: 'queued' | 'pending' | 'running' | 'searching' | 'completed' | 'failed';
  queries: string[];
  sources_found: number;
  summary?: string;
  duration_ms?: number | null;
}

export interface ReportVersionSummary {
  version: number;
  amendment_prompt?: string | null;
  created_at: string;
  pdf_available: boolean;
  review_summary?: ReviewSummary | null;
}

export interface ReportTelemetry {
  trace_id?: string | null;
  total_duration_ms?: number;
  total_input_tokens?: number;
  total_output_tokens?: number;
  total_tokens?: number;
  review_iterations?: number;
  search_queries_count?: number;
  estimated_cost_usd?: number;
  model?: string;
  pii_redactions_count?: number;
  dlp_engine?: string;
  spans?: TraceSpan[];
}

export interface ResearchReportSummary {
  report_id: string;
  user_id: string;
  topic: string;
  title?: string;
  category?: string;
  status: ReportStatus;
  progress_pct: number;
  current_version: number;
  pdf_available: boolean;
  created_at: string;
  updated_at?: string;
  total_tokens?: number;
  total_duration_ms?: number;
  sources_count?: number;
}

export type AgentEventKind =
  | 'delegate'
  | 'approval'
  | 'search'
  | 'memory'
  | 'join'
  | 'synthesize'
  | 'review'
  | 'refine'
  | 'publish';

export interface AgentEvent {
  id: string;
  timestamp: string;
  from_agent: string;
  to_agent: string;
  node_id: string;
  kind: AgentEventKind | string;
  label: string;
  detail: string;
  status: 'running' | 'completed' | 'failed' | 'awaiting_approval' | string;
}

export interface PendingPlanSubtopic {
  id: string;
  title: string;
  research_questions: string[];
  suggested_visual_type?: string;
  key_metrics_to_find?: string[];
}

export interface PendingResearchPlan {
  title_idea?: string;
  research_angle?: string;
  category?: string;
  subtopics: PendingPlanSubtopic[];
}

export interface ApprovalDecision {
  approved: boolean;
  notes?: string | null;
  edited?: boolean;
  decided_at?: string;
}

export interface ResearchReportRecord extends ResearchReportSummary {
  session_id?: string;
  depth?: ResearchDepth;
  focus_areas?: string[];
  current_stage?: string;
  pending_version?: number | null;
  trace_id?: string | null;
  amendment_instruction?: string | null;
  require_plan_approval?: boolean;
  hitl_interrupt_id?: string | null;
  pending_plan?: PendingResearchPlan | null;
  approval_decision?: ApprovalDecision | null;
  error?: string | null;
  stages: PipelineStage[];
  subtopics: SubTopicProgress[];
  recalled_memories: string[];
  active_nodes: string[];
  review_iteration: number;
  agent_events: AgentEvent[];
  report?: InfographicReport | null;
  review_summary?: ReviewSummary | null;
  telemetry?: ReportTelemetry | null;
  pdf_gcs_uri?: string | null;
  versions: ReportVersionSummary[];
}

export interface ReportVersionDoc {
  report_id: string;
  version: number;
  amendment_prompt?: string | null;
  created_at: string;
  pdf_available: boolean;
  pdf_gcs_uri?: string | null;
  report: InfographicReport;
  review_summary?: ReviewSummary | null;
  telemetry?: ReportTelemetry | null;
}

export interface MemoryItem {
  id: string;
  fact: string;
  topic?: string;
  updated_at?: string;
}

export interface MemoryResponse {
  user_id: string;
  source: 'vertex_memory_bank' | 'local_store' | string;
  memories: MemoryItem[];
  pii_redacted?: boolean;
  dlp_engine?: string;
}

export type SpanKind = 'agent' | 'llm' | 'tool' | 'node' | 'http' | 'workflow' | string;

export interface TraceSpan {
  span_id: string;
  parent_span_id?: string | null;
  name: string;
  service?: string;
  kind: SpanKind;
  start_offset_ms: number;
  duration_ms: number;
  status: 'ok' | 'error' | 'running' | string;
  model?: string | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  total_tokens?: number | null;
  attributes?: Record<string, unknown>;
}

export interface TraceSummary {
  trace_id: string;
  report_id?: string | null;
  name: string;
  report_title?: string;
  topic?: string;
  service?: string;
  model?: string;
  status: 'ok' | 'error' | 'running' | string;
  start_time: string;
  duration_ms: number;
  span_count: number;
  total_tokens?: number;
  source?: 'cloud_trace' | 'firestore' | 'merged' | string;
}

export interface TraceDetail {
  trace_id: string;
  report_id?: string | null;
  name: string;
  report_title?: string;
  topic?: string;
  model?: string;
  status: string;
  start_time: string;
  duration_ms: number;
  total_duration_ms?: number;
  total_input_tokens?: number;
  total_output_tokens?: number;
  total_tokens?: number;
  spans: TraceSpan[];
  console_url?: string;
}

export interface TracesResponse {
  traces: TraceSummary[];
  console_base_url?: string;
}

export interface LogEntry {
  insert_id: string;
  timestamp: string;
  severity: 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL' | string;
  service: string;
  trace_id?: string | null;
  message: string;
  json_payload?: Record<string, unknown> | null;
}

export interface LogsResponse {
  logs: LogEntry[];
  console_base_url?: string;
  pii_redacted?: boolean;
  dlp_engine?: string;
}

export interface MetricsTimeseriesPoint {
  bucket: string;
  label?: string;
  reports: number;
  avg_duration_ms: number;
  tokens: number;
  errors: number;
}

export interface ObservabilityMetrics {
  window_hours: number;
  total_reports: number;
  completed_reports: number;
  failed_reports: number;
  running_reports?: number;
  success_rate_pct: number;
  avg_duration_ms: number;
  p95_duration_ms: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  avg_review_iterations: number;
  estimated_cost_usd: number;
  timeseries: MetricsTimeseriesPoint[];
  console_url?: string;
  console_base_url?: string;
}

export interface HealthResponse {
  status: string;
  project_id?: string;
  region?: string;
  agent_runtime_configured?: boolean;
  dlp_enabled?: boolean;
  pii_redaction_engine?: string;
  mode?: 'gcp' | 'local' | string;
  timestamp?: string;
}

export interface StartResearchRequest {
  topic: string;
  user_id: string;
  depth: ResearchDepth;
  focus_areas?: string[];
  require_plan_approval?: boolean;
}

export interface StartResearchResponse {
  report_id: string;
  session_id: string;
  status: ReportStatus;
}

export interface ApprovePlanRequest {
  approved: boolean;
  user_id?: string;
  subtopics?: PendingPlanSubtopic[];
  notes?: string;
}

export interface ApprovePlanResponse {
  report_id: string;
  status: ReportStatus;
  resumed?: boolean;
}

export interface AmendReportRequest {
  instruction: string;
  user_id: string;
}

export interface AmendReportResponse {
  report_id: string;
  target_version: number;
  status: ReportStatus;
}
