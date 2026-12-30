import React, { useMemo, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ChevronRight,
  Clock,
  Cpu,
  ExternalLink,
  Layers,
  Loader2,
} from 'lucide-react';
import type { TraceDetail, TraceSpan } from '@/types/research';
import { cn, formatCompactNumber, formatDurationMs } from '@/utils/format';

interface TraceWaterfallProps {
  trace: TraceDetail;
  compact?: boolean;
}

interface PositionedSpan {
  span: TraceSpan;
  depth: number;
}

const KIND_STYLES: Record<
  string,
  { bar: string; badge: string; label: string }
> = {
  agent: {
    bar: 'bg-[#2563EB]',
    badge: 'bg-blue-50 text-blue-700 border-blue-200',
    label: 'AGENT',
  },
  workflow: {
    bar: 'bg-[#1A73E8]',
    badge: 'bg-blue-50 text-blue-700 border-blue-200',
    label: 'WORKFLOW',
  },
  llm: {
    bar: 'bg-[#7C3AED]',
    badge: 'bg-violet-50 text-violet-700 border-violet-200',
    label: 'LLM',
  },
  tool: {
    bar: 'bg-[#0D9488]',
    badge: 'bg-teal-50 text-teal-700 border-teal-200',
    label: 'TOOL',
  },
  node: {
    bar: 'bg-[#D97706]',
    badge: 'bg-amber-50 text-amber-800 border-amber-200',
    label: 'NODE',
  },
  http: {
    bar: 'bg-slate-500',
    badge: 'bg-slate-100 text-slate-700 border-slate-200',
    label: 'HTTP',
  },
};

function getKindStyle(kind: string, status: string) {
  if (status === 'error' || status === 'failed') {
    return {
      bar: 'bg-rose-500',
      badge: 'bg-rose-50 text-rose-700 border-rose-200',
      label: kind.toUpperCase() || 'ERR',
    };
  }
  return (
    KIND_STYLES[kind.toLowerCase()] ?? {
      bar: 'bg-slate-500',
      badge: 'bg-slate-100 text-slate-700 border-slate-200',
      label: kind.toUpperCase() || 'SPAN',
    }
  );
}

function orderSpansHierarchy(spans: TraceSpan[]): PositionedSpan[] {
  if (!spans.length) return [];

  const byId = new Map<string, TraceSpan>();
  spans.forEach((s) => byId.set(s.span_id, s));

  const childrenMap = new Map<string, TraceSpan[]>();
  const roots: TraceSpan[] = [];

  spans.forEach((s) => {
    if (s.parent_span_id && byId.has(s.parent_span_id) && s.parent_span_id !== s.span_id) {
      const list = childrenMap.get(s.parent_span_id) ?? [];
      list.push(s);
      childrenMap.set(s.parent_span_id, list);
    } else {
      roots.push(s);
    }
  });

  const sortByStart = (a: TraceSpan, b: TraceSpan) => a.start_offset_ms - b.start_offset_ms;
  roots.sort(sortByStart);
  childrenMap.forEach((list) => list.sort(sortByStart));

  const result: PositionedSpan[] = [];
  const visited = new Set<string>();

  const walk = (span: TraceSpan, depth: number) => {
    if (visited.has(span.span_id)) return;
    visited.add(span.span_id);
    result.push({ span, depth });
    const kids = childrenMap.get(span.span_id) ?? [];
    kids.forEach((k) => walk(k, Math.min(depth + 1, 6)));
  };

  roots.forEach((r) => walk(r, 0));

  // Append any cyclic orphans cleanly
  spans.forEach((s) => {
    if (!visited.has(s.span_id)) {
      result.push({ span: s, depth: 0 });
    }
  });

  return result;
}

export const TraceWaterfall: React.FC<TraceWaterfallProps> = ({ trace, compact = false }) => {
  const [selectedSpanId, setSelectedSpanId] = useState<string | null>(null);

  const ordered = useMemo(() => orderSpansHierarchy(trace.spans), [trace.spans]);

  const totalDuration = useMemo(() => {
    const maxEnd = trace.spans.reduce(
      (max, s) => Math.max(max, (s.start_offset_ms || 0) + (s.duration_ms || 0)),
      0,
    );
    return Math.max(trace.duration_ms || 0, maxEnd, 1);
  }, [trace.duration_ms, trace.spans]);

  const selectedSpan = useMemo(
    () => trace.spans.find((s) => s.span_id === selectedSpanId) ?? null,
    [trace.spans, selectedSpanId],
  );

  const ticks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div className="space-y-4">
      {/* Trace Summary Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            {trace.status === 'error' || trace.status === 'failed' ? (
              <AlertCircle className="w-4 h-4 text-rose-500 shrink-0" />
            ) : trace.status === 'running' || trace.status === 'queued' ? (
              <Loader2 className="w-4 h-4 text-[#1A73E8] animate-spin shrink-0" />
            ) : (
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
            )}
            <h3 className="font-display text-[15px] font-bold text-slate-900 truncate">
              {trace.name}
            </h3>
            <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-600 border border-slate-200/80">
              {trace.trace_id}
            </span>
          </div>
          {trace.topic && trace.topic !== trace.name && (
            <p className="text-[12.5px] text-slate-500 mt-1 truncate">{trace.topic}</p>
          )}
        </div>

        <div className="flex items-center gap-3 flex-wrap">
          <span className="inline-flex items-center gap-1 text-[12px] font-mono text-slate-700 bg-slate-50 px-2.5 py-1 rounded-lg border border-slate-200/80 tabular-nums">
            <Clock className="w-3.5 h-3.5 text-slate-400" />
            {formatDurationMs(totalDuration)}
          </span>
          <span className="inline-flex items-center gap-1 text-[12px] font-mono text-slate-700 bg-slate-50 px-2.5 py-1 rounded-lg border border-slate-200/80 tabular-nums">
            <Layers className="w-3.5 h-3.5 text-slate-400" />
            {trace.spans.length} spans
          </span>
          {trace.total_tokens !== undefined && trace.total_tokens > 0 && (
            <span className="inline-flex items-center gap-1 text-[12px] font-mono text-violet-700 bg-violet-50 px-2.5 py-1 rounded-lg border border-violet-200/80 tabular-nums">
              <Cpu className="w-3.5 h-3.5" />
              {formatCompactNumber(trace.total_tokens)} tok
            </span>
          )}
          {trace.console_url && (
            <a
              href={trace.console_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-[12px] font-medium text-[#1A73E8] hover:underline"
            >
              <span>Cloud Trace</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          )}
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-3 text-[11px]">
        {(['agent', 'llm', 'tool', 'node'] as const).map((k) => {
          const st = KIND_STYLES[k];
          return (
            <span key={k} className="inline-flex items-center gap-1.5 text-slate-600 font-medium">
              <span className={`w-2.5 h-2.5 rounded-xs ${st.bar}`} />
              <span>{st.label}</span>
            </span>
          );
        })}
        <span className="text-slate-400 ml-auto hidden sm:inline">
          Click any span row to inspect model &amp; token attributes
        </span>
      </div>

      {/* Gantt Table */}
      <div className="rounded-xl border border-slate-200/90 bg-white overflow-hidden">
        {/* Time Axis Header */}
        <div className="grid grid-cols-[minmax(190px,40%)_1fr] bg-slate-50/90 border-b border-slate-200/80 text-[11px] font-mono text-slate-500">
          <div className="px-3.5 py-2 font-sans font-semibold text-slate-600 uppercase tracking-wider text-[10.5px]">
            Span / Operation
          </div>
          <div className="relative px-3 py-2 border-l border-slate-200/70 flex justify-between">
            {ticks.map((t) => (
              <span key={t} className="tabular-nums">
                {formatDurationMs(totalDuration * t)}
              </span>
            ))}
          </div>
        </div>

        {/* Span Rows */}
        <div className={cn('divide-y divide-slate-100', compact ? 'max-h-[420px]' : 'max-h-[520px]', 'overflow-y-auto')}>
          {ordered.length === 0 ? (
            <div className="py-10 text-center text-[13px] text-slate-400">
              No span breakdown recorded for this trace.
            </div>
          ) : (
            ordered.map(({ span, depth }) => {
              const style = getKindStyle(span.kind, span.status);
              const leftPct = Math.min(99, Math.max(0, (span.start_offset_ms / totalDuration) * 100));
              const widthPct = Math.max(
                1.2,
                Math.min(100 - leftPct, (span.duration_ms / totalDuration) * 100),
              );
              const isSelected = selectedSpanId === span.span_id;

              return (
                <button
                  key={span.span_id}
                  type="button"
                  onClick={() =>
                    setSelectedSpanId((prev) => (prev === span.span_id ? null : span.span_id))
                  }
                  className={cn(
                    'w-full text-left grid grid-cols-[minmax(190px,40%)_1fr] items-center transition-colors cursor-pointer',
                    isSelected ? 'bg-blue-50/70' : 'hover:bg-slate-50/90',
                  )}
                >
                  {/* Name + Indentation + Kind Badge */}
                  <div
                    className="px-3 py-2.5 flex items-center gap-1.5 min-w-0"
                    style={{ paddingLeft: `${12 + depth * 14}px` }}
                  >
                    <ChevronRight
                      className={cn(
                        'w-3 h-3 text-slate-300 shrink-0 transition-transform',
                        isSelected && 'rotate-90 text-[#1A73E8]',
                      )}
                    />
                    <span
                      className={cn(
                        'px-1.5 py-0.5 rounded text-[9.5px] font-mono font-bold border shrink-0',
                        style.badge,
                      )}
                    >
                      {style.label}
                    </span>
                    <span
                      className="text-[12.5px] font-medium text-slate-800 truncate"
                      title={span.name}
                    >
                      {span.name}
                    </span>
                  </div>

                  {/* Proportional Gantt Bar */}
                  <div className="relative h-full min-h-[38px] px-3 flex items-center border-l border-slate-100">
                    {/* Vertical gridlines */}
                    <div className="absolute inset-0 pointer-events-none flex justify-between px-3">
                      {ticks.map((t) => (
                        <span key={t} className="w-px h-full bg-slate-100" />
                      ))}
                    </div>

                    <div className="relative w-full h-5 flex items-center">
                      <div
                        className={cn(
                          'absolute h-4 rounded-sm transition-all flex items-center',
                          style.bar,
                          isSelected ? 'ring-2 ring-blue-300 brightness-105' : 'opacity-90',
                        )}
                        style={{
                          left: `${leftPct}%`,
                          width: `${widthPct}%`,
                        }}
                      />
                      <span
                        className="absolute text-[10.5px] font-mono text-slate-600 tabular-nums whitespace-nowrap pointer-events-none"
                        style={{
                          left:
                            leftPct + widthPct > 78
                              ? undefined
                              : `calc(${leftPct + widthPct}% + 6px)`,
                          right: leftPct + widthPct > 78 ? '4px' : undefined,
                          color: leftPct + widthPct > 78 ? '#0F172A' : undefined,
                        }}
                      >
                        {formatDurationMs(span.duration_ms)}
                      </span>
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </div>

      {/* Selected Span Inspector */}
      {selectedSpan && (
        <div className="p-4 rounded-xl bg-slate-50 border border-slate-200/90 space-y-3 animate-fade-up">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span
                className={cn(
                  'px-2 py-0.5 rounded text-[10.5px] font-mono font-bold border',
                  getKindStyle(selectedSpan.kind, selectedSpan.status).badge,
                )}
              >
                {selectedSpan.kind.toUpperCase()}
              </span>
              <span className="font-semibold text-[13.5px] text-slate-900">
                {selectedSpan.name}
              </span>
            </div>
            <span className="font-mono text-[11px] text-slate-400">
              span_id: {selectedSpan.span_id}
            </span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-[12px]">
            <div className="bg-white p-2.5 rounded-lg border border-slate-200/70">
              <p className="text-[10.5px] uppercase tracking-wider text-slate-400">Start Offset</p>
              <p className="font-mono font-semibold text-slate-800 mt-0.5 tabular-nums">
                +{formatDurationMs(selectedSpan.start_offset_ms)}
              </p>
            </div>
            <div className="bg-white p-2.5 rounded-lg border border-slate-200/70">
              <p className="text-[10.5px] uppercase tracking-wider text-slate-400">Duration</p>
              <p className="font-mono font-semibold text-slate-800 mt-0.5 tabular-nums">
                {formatDurationMs(selectedSpan.duration_ms)}
              </p>
            </div>
            <div className="bg-white p-2.5 rounded-lg border border-slate-200/70">
              <p className="text-[10.5px] uppercase tracking-wider text-slate-400">Model</p>
              <p className="font-mono font-semibold text-slate-800 mt-0.5 truncate">
                {selectedSpan.model || '—'}
              </p>
            </div>
            <div className="bg-white p-2.5 rounded-lg border border-slate-200/70">
              <p className="text-[10.5px] uppercase tracking-wider text-slate-400">Tokens (In / Out)</p>
              <p className="font-mono font-semibold text-violet-700 mt-0.5 tabular-nums">
                {selectedSpan.input_tokens || selectedSpan.output_tokens
                  ? `${formatCompactNumber(selectedSpan.input_tokens)} / ${formatCompactNumber(selectedSpan.output_tokens)}`
                  : selectedSpan.total_tokens
                    ? formatCompactNumber(selectedSpan.total_tokens)
                    : '—'}
              </p>
            </div>
          </div>

          {selectedSpan.attributes && Object.keys(selectedSpan.attributes).length > 0 && (
            <div>
              <p className="text-[10.5px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                Span Attributes
              </p>
              <pre className="p-3 rounded-lg bg-white border border-slate-200/80 text-[11.5px] font-mono text-slate-700 overflow-x-auto max-h-40">
                {JSON.stringify(selectedSpan.attributes, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
