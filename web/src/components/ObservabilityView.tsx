import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Coins,
  Cpu,
  ExternalLink,
  FileBarChart2,
  Layers,
  Loader2,
  Radio,
  RefreshCw,
  Repeat,
  Search,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiClient } from '@/api/client';
import type {
  LogEntry,
  ObservabilityMetrics,
  TraceDetail,
  TraceSummary,
} from '@/types/research';
import {
  cn,
  formatCompactNumber,
  formatCurrencyUsd,
  formatDurationMs,
  formatRelativeTime,
  formatTimestampTime,
} from '@/utils/format';
import { TraceWaterfall } from './TraceWaterfall';

type TimeWindow = 1 | 24 | 168;

const SEVERITIES = ['ALL', 'INFO', 'WARNING', 'ERROR'] as const;
const SERVICES = [
  { id: 'ALL', label: 'All Services' },
  { id: 'agent-runtime', label: 'Agent Runtime' },
  { id: 'research-api', label: 'Research API' },
  { id: 'research-worker', label: 'Research Worker' },
] as const;

interface ObservabilityViewProps {
  projectId?: string;
  dlpEnabled?: boolean;
  dlpEngine?: string;
}

export const ObservabilityView: React.FC<ObservabilityViewProps> = ({
  projectId,
  dlpEnabled,
  dlpEngine,
}) => {
  const [windowHours, setWindowHours] = useState<TimeWindow>(24);
  const [autoRefresh, setAutoRefresh] = useState<boolean>(false);
  const [loadingMetrics, setLoadingMetrics] = useState<boolean>(true);
  const [loadingTraces, setLoadingTraces] = useState<boolean>(true);
  const [loadingLogs, setLoadingLogs] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [metrics, setMetrics] = useState<ObservabilityMetrics | null>(null);
  const [traces, setTraces] = useState<TraceSummary[]>([]);
  const [tracesConsoleUrl, setTracesConsoleUrl] = useState<string | undefined>(undefined);
  const [selectedTraceId, setSelectedTraceId] = useState<string | null>(null);
  const [selectedTraceDetail, setSelectedTraceDetail] = useState<TraceDetail | null>(null);
  const [loadingTraceDetail, setLoadingTraceDetail] = useState<boolean>(false);

  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [logsDlpEngine, setLogsDlpEngine] = useState<string | undefined>(undefined);
  const [severityFilter, setSeverityFilter] = useState<string>('ALL');
  const [serviceFilter, setServiceFilter] = useState<string>('ALL');
  const [logSearch, setLogSearch] = useState<string>('');
  const [expandedLogIds, setExpandedLogIds] = useState<Set<string>>(new Set());

  const loading = loadingMetrics || loadingTraces || loadingLogs;

  const fetchMetrics = useCallback(async () => {
    setLoadingMetrics(true);
    try {
      const metricsRes = await apiClient.getMetrics(windowHours);
      setMetrics(metricsRes);
      if (metricsRes.console_base_url) {
        setTracesConsoleUrl((prev) => prev || metricsRes.console_base_url);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load metrics');
    } finally {
      setLoadingMetrics(false);
    }
  }, [windowHours]);

  const fetchTraces = useCallback(async () => {
    setLoadingTraces(true);
    try {
      const tracesRes = await apiClient.getTraces(25);
      setTraces(tracesRes.traces);
      if (tracesRes.console_base_url) {
        setTracesConsoleUrl(tracesRes.console_base_url);
      }
      setSelectedTraceId((prev) => {
        if (prev && tracesRes.traces.some((t) => t.trace_id === prev)) return prev;
        const withSpans = tracesRes.traces.find((t) => (t.span_count ?? 0) > 0);
        return withSpans?.trace_id ?? tracesRes.traces[0]?.trace_id ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load distributed traces');
    } finally {
      setLoadingTraces(false);
    }
  }, []);

  const fetchLogs = useCallback(async () => {
    setLoadingLogs(true);
    try {
      const logsRes = await apiClient.getLogs({
        severity: severityFilter,
        service: serviceFilter,
        q: logSearch.trim() || undefined,
        limit: 100,
      });
      setLogs(logsRes.logs);
      setLogsDlpEngine(logsRes.dlp_engine);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load cloud logs');
    } finally {
      setLoadingLogs(false);
    }
  }, [severityFilter, serviceFilter, logSearch]);

  const fetchOverview = useCallback(() => {
    setError(null);
    void fetchMetrics();
    void fetchTraces();
    void fetchLogs();
  }, [fetchMetrics, fetchTraces, fetchLogs]);

  useEffect(() => {
    void fetchMetrics();
  }, [fetchMetrics]);

  useEffect(() => {
    void fetchTraces();
  }, [fetchTraces]);

  useEffect(() => {
    void fetchLogs();
  }, [fetchLogs]);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => {
      fetchOverview();
    }, 10000);
    return () => window.clearInterval(id);
  }, [autoRefresh, fetchOverview]);

  useEffect(() => {
    if (!selectedTraceId) {
      setSelectedTraceDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingTraceDetail(true);
    apiClient
      .getTraceDetail(selectedTraceId)
      .then((detail) => {
        if (!cancelled) setSelectedTraceDetail(detail);
      })
      .catch(() => {
        if (!cancelled) setSelectedTraceDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingTraceDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedTraceId]);

  const gcpConsoleUrl = useMemo(() => {
    if (tracesConsoleUrl) return tracesConsoleUrl;
    const proj = projectId?.trim();
    return proj
      ? `https://console.cloud.google.com/traces/list?project=${encodeURIComponent(proj)}`
      : 'https://console.cloud.google.com/traces/list';
  }, [tracesConsoleUrl, projectId]);

  const toggleLogExpanded = (insertId: string) => {
    setExpandedLogIds((prev) => {
      const next = new Set(prev);
      if (next.has(insertId)) next.delete(insertId);
      else next.add(insertId);
      return next;
    });
  };

  const handleJumpToTrace = (traceId: string) => {
    setSelectedTraceId(traceId);
    document.getElementById('obs-traces')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <div className="max-w-[1360px] mx-auto px-5 sm:px-8 py-8 space-y-7 animate-fade-up">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center flex-wrap gap-2">
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full bg-teal-500" />
              <span className="text-[11.5px] font-semibold uppercase tracking-wider text-teal-700">
                Cloud Trace • Cloud Logging • Cloud Monitoring
              </span>
            </span>
            <span
              title="Active PII inspection & redaction across structured logs, trace attributes, and Memory Bank via Google Cloud DLP (with deterministic fallback)"
              className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200/90"
            >
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
              <span>
                Cloud DLP PII Protection
                {dlpEnabled === false ? ' (Local Guard)' : ' Active'}
              </span>
            </span>
          </div>
          <h1 className="font-display text-2xl sm:text-[28px] font-bold text-slate-950 mt-1">
            Observability Console
          </h1>
          <p className="text-[13.5px] text-slate-500 mt-0.5">
            Live OpenTelemetry spans, token economics, latency percentiles, and structured logs across Agent Runtime and Cloud Functions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Time Window Selector */}
          <div className="inline-flex items-center bg-white p-1 rounded-xl border border-slate-200 shadow-2xs">
            {(
              [
                { hours: 1 as TimeWindow, label: '1h' },
                { hours: 24 as TimeWindow, label: '24h' },
                { hours: 168 as TimeWindow, label: '7d' },
              ] as const
            ).map((opt) => (
              <button
                key={opt.hours}
                type="button"
                onClick={() => setWindowHours(opt.hours)}
                className={cn(
                  'px-3 py-1 rounded-lg text-[12.5px] font-mono font-semibold transition-all cursor-pointer',
                  windowHours === opt.hours
                    ? 'bg-[#1A73E8] text-white shadow-2xs'
                    : 'text-slate-600 hover:text-slate-900',
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>

          {/* Live Auto-Refresh Toggle */}
          <button
            type="button"
            onClick={() => setAutoRefresh((v) => !v)}
            className={cn(
              'inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-[12.5px] font-medium border transition-colors cursor-pointer',
              autoRefresh
                ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50',
            )}
          >
            <Radio className={cn('w-3.5 h-3.5', autoRefresh && 'text-emerald-600 animate-pulse')} />
            <span>{autoRefresh ? 'Live (10s)' : 'Auto-Refresh'}</span>
          </button>

          {/* Manual Refresh */}
          <button
            type="button"
            onClick={() => void fetchOverview()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-[12.5px] font-medium bg-white text-slate-700 border border-slate-200 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className={cn('w-3.5 h-3.5', loading && 'animate-spin')} />
            <span>Refresh</span>
          </button>

          {/* GCP Console Deep Link */}
          <a
            href={gcpConsoleUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[12.5px] font-semibold bg-slate-900 hover:bg-slate-800 text-white shadow-xs transition-colors"
          >
            <span>GCP Console</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-[13.5px] flex items-center gap-2.5">
          <AlertCircle className="w-4 h-4 text-amber-600 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Metrics Overview KPI Cards */}
      <section className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-4">
        {[
          {
            label: 'Total Reports',
            value: metrics ? String(metrics.total_reports) : '—',
            sub: metrics
              ? `${metrics.completed_reports} done · ${metrics.failed_reports} failed`
              : 'Window count',
            icon: FileBarChart2,
            accent: 'text-[#1A73E8] bg-blue-50',
          },
          {
            label: 'Success Rate',
            value: metrics ? `${metrics.success_rate_pct.toFixed(1)}%` : '—',
            sub: 'Completed cleanly',
            icon: CheckCircle2,
            accent: 'text-emerald-600 bg-emerald-50',
          },
          {
            label: 'Avg / P95 Latency',
            value: metrics ? formatDurationMs(metrics.avg_duration_ms) : '—',
            sub: metrics ? `P95: ${formatDurationMs(metrics.p95_duration_ms)}` : 'End-to-end',
            icon: Clock,
            accent: 'text-teal-600 bg-teal-50',
          },
          {
            label: 'Total Tokens',
            value: metrics ? formatCompactNumber(metrics.total_tokens) : '—',
            sub: metrics
              ? `${formatCompactNumber(metrics.total_input_tokens)} in / ${formatCompactNumber(metrics.total_output_tokens)} out`
              : 'Gemini 4 Helium',
            icon: Cpu,
            accent: 'text-violet-600 bg-violet-50',
          },
          {
            label: 'Avg Review Loops',
            value: metrics ? metrics.avg_review_iterations.toFixed(2) : '—',
            sub: 'Holistic quality passes',
            icon: Repeat,
            accent: 'text-amber-600 bg-amber-50',
          },
          {
            label: 'Est. Cost',
            value: metrics ? formatCurrencyUsd(metrics.estimated_cost_usd) : '—',
            sub: `Last ${windowHours === 168 ? '7d' : `${windowHours}h`}`,
            icon: Coins,
            accent: 'text-rose-600 bg-rose-50',
          },
        ].map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-4.5 flex flex-col justify-between"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11.5px] font-semibold uppercase tracking-wider text-slate-500">
                  {card.label}
                </span>
                <span className={cn('w-7 h-7 rounded-lg flex items-center justify-center', card.accent)}>
                  <Icon className="w-3.5 h-3.5" />
                </span>
              </div>
              <div className="mt-3">
                <p className="font-display text-2xl font-bold text-slate-950 tabular-nums">
                  {card.value}
                </p>
                <p className="text-[11.5px] text-slate-500 mt-1 truncate tabular-nums">
                  {card.sub}
                </p>
              </div>
            </div>
          );
        })}
      </section>

      {/* Latency & Token Consumption Time-Series Charts */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Latency & Reports */}
        <div className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-5 sm:p-6">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="font-display text-[15.5px] font-bold text-slate-900">
                Pipeline Latency &amp; Volume
              </h2>
              <p className="text-[12px] text-slate-500">
                Average research duration (s) vs completed runs per time bucket
              </p>
            </div>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-600">
              seconds / count
            </span>
          </div>

          <div className="h-[240px] w-full">
            {metrics && metrics.timeseries.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart
                  data={metrics.timeseries.map((pt) => ({
                    ...pt,
                    xLabel: pt.label || pt.bucket,
                    avg_sec: Number((pt.avg_duration_ms / 1000).toFixed(1)),
                  }))}
                  margin={{ top: 8, right: 12, left: 0, bottom: 4 }}
                >
                  <defs>
                    <linearGradient id="obsLatGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#2563EB" stopOpacity={0.22} />
                      <stop offset="95%" stopColor="#2563EB" stopOpacity={0.01} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    dataKey="xLabel"
                    tick={{ fill: '#64748B', fontSize: 11 }}
                    axisLine={{ stroke: '#E2E8F0' }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fill: '#64748B', fontSize: 11 }}
                    axisLine={false}
                    tickLine={false}
                    width={42}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#FFFFFF',
                      borderColor: '#E2E8F0',
                      borderRadius: '12px',
                      fontSize: '12px',
                    }}
                  />
                  <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
                  <Area
                    type="monotone"
                    dataKey="avg_sec"
                    name="Avg Latency (s)"
                    stroke="#2563EB"
                    strokeWidth={2}
                    fill="url(#obsLatGrad)"
                  />
                  <Area
                    type="monotone"
                    dataKey="reports"
                    name="Reports"
                    stroke="#0D9488"
                    strokeWidth={2}
                    fillOpacity={0}
                  />
                </AreaChart>
              </ResponsiveContainer>
            ) : loadingMetrics && !metrics ? (
              <div className="h-full flex items-center justify-center gap-2 text-[13px] text-slate-400">
                <Loader2 className="w-4 h-4 text-[#1A73E8] animate-spin" />
                <span>Loading latency metrics...</span>
              </div>
            ) : (
              <div className="h-full flex items-center justify-center text-[13px] text-slate-400">
                No latency timeseries points in this window yet.
              </div>
            )}
          </div>
        </div>

        {/* Token Consumption & Errors */}
        <div className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-5 sm:p-6">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="font-display text-[15.5px] font-bold text-slate-900">
                Token Consumption
              </h2>
              <p className="text-[12px] text-slate-500">
                Total Gemini 4 Helium tokens consumed per bucket (thousands)
              </p>
            </div>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-violet-50 text-violet-700">
              K tokens
            </span>
          </div>

          <div className="h-[240px] w-full">
            {metrics && metrics.timeseries.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={metrics.timeseries.map((pt) => ({
                    ...pt,
                    xLabel: pt.label || pt.bucket,
                    tokens_k: Number((pt.tokens / 1000).toFixed(1)),
                  }))}
                  margin={{ top: 8, right: 12, left: 0, bottom: 4 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    dataKey="xLabel"
                    tick={{ fill: '#64748B', fontSize: 11 }}
                    axisLine={{ stroke: '#E2E8F0' }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fill: '#64748B', fontSize: 11 }}
                    axisLine={false}
                    tickLine={false}
                    width={42}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#FFFFFF',
                      borderColor: '#E2E8F0',
                      borderRadius: '12px',
                      fontSize: '12px',
                    }}
                  />
                  <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
                  <Bar
                    dataKey="tokens_k"
                    name="Tokens (K)"
                    fill="#7C3AED"
                    radius={[5, 5, 0, 0]}
                    maxBarSize={36}
                  />
                  <Bar
                    dataKey="errors"
                    name="Errors"
                    fill="#E11D48"
                    radius={[5, 5, 0, 0]}
                    maxBarSize={20}
                  />
                </BarChart>
              </ResponsiveContainer>
            ) : loadingMetrics && !metrics ? (
              <div className="h-full flex items-center justify-center gap-2 text-[13px] text-slate-400">
                <Loader2 className="w-4 h-4 text-violet-600 animate-spin" />
                <span>Loading token consumption...</span>
              </div>
            ) : (
              <div className="h-full flex items-center justify-center text-[13px] text-slate-400">
                No token consumption data in this window yet.
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Distributed Traces & Gantt Waterfall Viewer */}
      <section
        id="obs-traces"
        className="scroll-mt-20 bg-white rounded-2xl border border-slate-200/90 shadow-editorial overflow-hidden"
      >
        <div className="px-6 py-4 border-b border-slate-200/80 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-blue-50 text-[#1A73E8] flex items-center justify-center">
              <Activity className="w-4 h-4" />
            </div>
            <div>
              <h2 className="font-display text-[16px] font-bold text-slate-900">
                Distributed Traces &amp; Waterfall Viewer
              </h2>
              <p className="text-[12px] text-slate-500">
                Select a trace to inspect parallel ADK sub-agent overlap, LLM invocations, and grounded search tool latency.
              </p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1.5 text-[12px] font-mono text-slate-500 tabular-nums">
            {loadingTraces && <Loader2 className="w-3.5 h-3.5 text-[#1A73E8] animate-spin" />}
            <span>
              {traces.length} recent {traces.length === 1 ? 'trace' : 'traces'}
            </span>
          </span>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-[340px_1fr] min-h-[420px]">
          {/* Trace List Pane */}
          <div className="border-b lg:border-b-0 lg:border-r border-slate-200/80 max-h-[560px] overflow-y-auto divide-y divide-slate-100 bg-slate-50/40">
            {loadingTraces && traces.length === 0 ? (
              <div className="p-8 flex flex-col items-center justify-center gap-2 text-[13px] text-slate-400">
                <Loader2 className="w-4 h-4 text-[#1A73E8] animate-spin" />
                <span>Loading Cloud Trace spans...</span>
              </div>
            ) : traces.length === 0 ? (
              <div className="p-8 text-center text-[13px] text-slate-400">
                No traces captured yet. Run a research query to generate live OpenTelemetry spans.
              </div>
            ) : (
              traces.map((tr) => {
                const isSelected = tr.trace_id === selectedTraceId;
                const isErr = tr.status === 'error' || tr.status === 'failed';
                const isRunning = tr.status === 'running' || tr.status === 'queued';
                return (
                  <button
                    key={tr.trace_id}
                    type="button"
                    onClick={() => setSelectedTraceId(tr.trace_id)}
                    className={cn(
                      'w-full text-left p-4 transition-colors cursor-pointer',
                      isSelected
                        ? 'bg-blue-50/80 border-l-[3px] border-l-[#1A73E8]'
                        : 'hover:bg-white',
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        {isRunning ? (
                          <Loader2 className="w-3.5 h-3.5 text-[#1A73E8] animate-spin shrink-0" />
                        ) : (
                          <span
                            className={cn(
                              'w-2 h-2 rounded-full shrink-0',
                              isErr ? 'bg-rose-500' : 'bg-emerald-500',
                            )}
                          />
                        )}
                        <p className="text-[13px] font-semibold text-slate-900 truncate">
                          {tr.topic || tr.name}
                        </p>
                      </div>
                      <span className="font-mono text-[11.5px] font-semibold text-slate-700 shrink-0 tabular-nums">
                        {formatDurationMs(tr.duration_ms)}
                      </span>
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span className="font-mono truncate max-w-[140px]">{tr.trace_id}</span>
                      <div className="flex items-center gap-2 shrink-0 tabular-nums">
                        <span className="inline-flex items-center gap-0.5">
                          <Layers className="w-3 h-3 text-slate-400" />
                          {tr.span_count}
                        </span>
                        {tr.total_tokens ? (
                          <span className="text-violet-700 font-mono">
                            {formatCompactNumber(tr.total_tokens)} tok
                          </span>
                        ) : null}
                        <span>{formatRelativeTime(tr.start_time)}</span>
                      </div>
                    </div>
                  </button>
                );
              })
            )}
          </div>

          {/* Waterfall Detail Pane */}
          <div className="p-5 sm:p-6 min-w-0">
            {loadingTraceDetail ? (
              <div className="h-[340px] flex flex-col items-center justify-center text-slate-400 gap-2.5">
                <Loader2 className="w-5 h-5 text-[#1A73E8] animate-spin" />
                <span className="text-[13px]">Loading span waterfall...</span>
              </div>
            ) : selectedTraceDetail ? (
              <TraceWaterfall trace={selectedTraceDetail} compact />
            ) : (
              <div className="h-[340px] flex items-center justify-center text-[13px] text-slate-400">
                Select a trace on the left to inspect its Gantt span waterfall.
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Live Cloud Logs Explorer */}
      <section className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200/80 space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-lg bg-slate-100 text-slate-700 flex items-center justify-center">
                <Terminal className="w-4 h-4" />
              </div>
              <div>
                <h2 className="font-display text-[16px] font-bold text-slate-900">
                  Cloud Logs Explorer
                </h2>
                <p className="text-[12px] text-slate-500">
                  Structured logs from Vertex AI Agent Runtime, Research API, and Research Worker.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2.5">
              <span
                title="All log messages and JSON payloads are actively scrubbed for emails, phone numbers, SSNs, cards, IPs, and API keys"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200/80"
              >
                <ShieldCheck className="w-3 h-3 text-emerald-600" />
                <span>
                  {logsDlpEngine === 'cloud_dlp' || dlpEngine === 'cloud_dlp'
                    ? 'Cloud DLP Scrubbed'
                    : 'DLP PII Redacted'}
                </span>
              </span>
              <span className="inline-flex items-center gap-1.5 text-[12px] font-mono text-slate-500 tabular-nums">
                {loadingLogs && <Loader2 className="w-3.5 h-3.5 text-[#1A73E8] animate-spin" />}
                <span>{logs.length} entries</span>
              </span>
            </div>
          </div>

          {/* Log Filters */}
          <div className="flex flex-wrap items-center gap-3">
            {/* Severity Pills */}
            <div className="inline-flex items-center p-0.5 rounded-lg bg-slate-100 border border-slate-200/80">
              {SEVERITIES.map((sev) => (
                <button
                  key={sev}
                  type="button"
                  onClick={() => setSeverityFilter(sev)}
                  className={cn(
                    'px-2.5 py-1 rounded-md text-[11.5px] font-mono font-semibold transition-all cursor-pointer',
                    severityFilter === sev
                      ? sev === 'ERROR'
                        ? 'bg-rose-600 text-white'
                        : sev === 'WARNING'
                          ? 'bg-amber-500 text-white'
                          : 'bg-white text-slate-900 shadow-2xs'
                      : 'text-slate-600 hover:text-slate-900',
                  )}
                >
                  {sev}
                </button>
              ))}
            </div>

            {/* Service Select */}
            <select
              value={serviceFilter}
              onChange={(e) => setServiceFilter(e.target.value)}
              className="px-3 py-1.5 rounded-lg text-[12.5px] font-medium bg-white border border-slate-200 text-slate-700 focus:outline-none focus:border-[#1A73E8]"
            >
              {SERVICES.map((svc) => (
                <option key={svc.id} value={svc.id}>
                  {svc.label}
                </option>
              ))}
            </select>

            {/* Keyword Search */}
            <div className="relative flex-1 min-w-[200px] max-w-[360px]">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={logSearch}
                onChange={(e) => setLogSearch(e.target.value)}
                placeholder="Search log messages, report_id, trace_id..."
                className="w-full pl-8 pr-3 py-1.5 text-[12.5px] bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:bg-white focus:border-[#1A73E8]"
              />
            </div>
          </div>
        </div>

        {/* Log Stream Rows */}
        <div className="max-h-[440px] overflow-y-auto divide-y divide-slate-100 font-mono text-[12px]">
          {loadingLogs && logs.length === 0 ? (
            <div className="p-10 flex items-center justify-center gap-2 font-sans text-[13px] text-slate-400">
              <Loader2 className="w-4 h-4 text-[#1A73E8] animate-spin" />
              <span>Loading DLP-scrubbed Cloud Logs...</span>
            </div>
          ) : logs.length === 0 ? (
            <div className="p-10 text-center font-sans text-[13px] text-slate-400">
              No logs matching current filters.
            </div>
          ) : (
            logs.map((entry) => {
              const isExpanded = expandedLogIds.has(entry.insert_id);
              const hasPayload =
                entry.json_payload && Object.keys(entry.json_payload).length > 0;

              const sevBadge =
                entry.severity === 'ERROR' || entry.severity === 'CRITICAL'
                  ? 'bg-rose-50 text-rose-700 border-rose-200'
                  : entry.severity === 'WARNING'
                    ? 'bg-amber-50 text-amber-800 border-amber-200'
                    : 'bg-blue-50 text-blue-700 border-blue-200';

              return (
                <div key={entry.insert_id} className="hover:bg-slate-50/75 transition-colors">
                  <div
                    onClick={() => hasPayload && toggleLogExpanded(entry.insert_id)}
                    className={cn(
                      'px-5 py-2.5 flex items-start gap-3',
                      hasPayload && 'cursor-pointer',
                    )}
                  >
                    <span className="mt-0.5 text-slate-400 shrink-0 w-3.5">
                      {hasPayload ? (
                        isExpanded ? (
                          <ChevronDown className="w-3.5 h-3.5" />
                        ) : (
                          <ChevronRight className="w-3.5 h-3.5" />
                        )
                      ) : null}
                    </span>

                    <span className="text-slate-400 shrink-0 tabular-nums w-[68px]">
                      {formatTimestampTime(entry.timestamp)}
                    </span>

                    <span
                      className={cn(
                        'px-1.5 py-0.2 rounded text-[10.5px] font-bold border shrink-0 w-[68px] text-center',
                        sevBadge,
                      )}
                    >
                      {entry.severity}
                    </span>

                    <span className="px-2 py-0.2 rounded bg-slate-100 text-slate-600 text-[11px] shrink-0">
                      {entry.service}
                    </span>

                    <span className="text-slate-800 font-sans text-[13px] flex-1 break-words">
                      {entry.message}
                    </span>

                    {entry.trace_id && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleJumpToTrace(entry.trace_id!);
                        }}
                        title="Jump to trace waterfall"
                        className="text-[11px] text-[#1A73E8] hover:underline shrink-0 cursor-pointer"
                      >
                        {entry.trace_id.slice(0, 12)}
                      </button>
                    )}
                  </div>

                  {isExpanded && hasPayload && (
                    <div className="px-12 pb-3">
                      <pre className="p-3 rounded-lg bg-slate-50 border border-slate-200/80 text-[11.5px] text-slate-700 overflow-x-auto">
                        {JSON.stringify(entry.json_payload, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </section>
    </div>
  );
};
