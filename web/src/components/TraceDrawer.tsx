import React, { useEffect, useState } from 'react';
import { Activity, Loader2, X } from 'lucide-react';
import { apiClient } from '@/api/client';
import type { ReportTelemetry, TraceDetail } from '@/types/research';
import { TraceWaterfall } from './TraceWaterfall';

interface TraceDrawerProps {
  open: boolean;
  onClose: () => void;
  reportId: string;
  reportTitle: string;
  traceId?: string | null;
  telemetry?: ReportTelemetry | null;
}

export const TraceDrawer: React.FC<TraceDrawerProps> = ({
  open,
  onClose,
  reportId,
  reportTitle,
  traceId: topTraceId,
  telemetry,
}) => {
  const [trace, setTrace] = useState<TraceDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;

    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const traceId = telemetry?.trace_id || topTraceId;
        if (traceId) {
          const detail = await apiClient.getTraceDetail(traceId);
          if (!cancelled) setTrace(detail);
          return;
        }
        // Lookup trace by report_id
        const list = await apiClient.getTraces(10, reportId);
        const match = list.traces.find((t) => t.report_id === reportId) ?? list.traces[0];
        if (match) {
          const detail = await apiClient.getTraceDetail(match.trace_id);
          if (!cancelled) setTrace(detail);
          return;
        }
        // Fallback to embedded telemetry spans if present
        if (telemetry?.spans && telemetry.spans.length > 0) {
          if (!cancelled) {
            setTrace({
              trace_id: telemetry.trace_id || reportId,
              report_id: reportId,
              name: 'ADK v2 Research Workflow',
              topic: reportTitle,
              status: 'ok',
              start_time: new Date().toISOString(),
              duration_ms: telemetry.total_duration_ms || 1,
              total_tokens: telemetry.total_tokens,
              spans: telemetry.spans,
            });
          }
          return;
        }
        if (!cancelled) setError('No distributed trace found for this report yet.');
      } catch (err) {
        // Fallback to embedded spans if API fails
        if (telemetry?.spans && telemetry.spans.length > 0) {
          if (!cancelled) {
            setTrace({
              trace_id: telemetry.trace_id || reportId,
              report_id: reportId,
              name: 'ADK v2 Research Workflow',
              topic: reportTitle,
              status: 'ok',
              start_time: new Date().toISOString(),
              duration_ms: telemetry.total_duration_ms || 1,
              total_tokens: telemetry.total_tokens,
              spans: telemetry.spans,
            });
          }
        } else if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Unable to load trace.');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    void load();
    return () => {
      cancelled = true;
    };
  }, [open, reportId, reportTitle, topTraceId, telemetry]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div
        className="fixed inset-0 bg-slate-900/25 backdrop-blur-[1px]"
        onClick={onClose}
      />

      <aside
        role="dialog"
        aria-label="Report Distributed Trace"
        className="relative z-10 w-full max-w-[760px] h-full bg-white border-l border-slate-200 shadow-2xl flex flex-col animate-slide-in-right"
      >
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-teal-50 text-teal-700 border border-teal-200/80 flex items-center justify-center shrink-0">
              <Activity className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h2 className="font-display text-[15.5px] font-bold text-slate-900 truncate">
                Distributed Trace Waterfall
              </h2>
              <p className="text-[12px] text-slate-500 truncate">{reportTitle}</p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6">
          {loading ? (
            <div className="py-16 flex flex-col items-center justify-center text-slate-500 gap-3">
              <Loader2 className="w-6 h-6 text-[#1A73E8] animate-spin" />
              <p className="text-[13px]">Loading OpenTelemetry spans from Cloud Trace...</p>
            </div>
          ) : error ? (
            <div className="p-5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-[13.5px]">
              {error}
            </div>
          ) : trace ? (
            <TraceWaterfall trace={trace} />
          ) : null}
        </div>
      </aside>
    </div>
  );
};
