import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Ban,
  Brain,
  Check,
  Clock,
  Globe,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  UserCheck,
} from 'lucide-react';
import type {
  ApprovePlanRequest,
  PipelineStage,
  ResearchReportRecord,
} from '@/types/research';
import { cn, formatDurationMs } from '@/utils/format';
import { AgentDelegationPanel } from './AgentDelegationPanel';
import { PlanApprovalCard } from './PlanApprovalCard';

interface LiveProgressViewProps {
  record: ResearchReportRecord;
  sidebarOpen: boolean;
  approvingPlan: boolean;
  onApprovePlan: (payload: ApprovePlanRequest) => Promise<void>;
  onRetry: (record: ResearchReportRecord) => void;
  onBackToHome: () => void;
}

const CANONICAL_STAGES: { id: string; label: string; shortLabel: string; description: string }[] = [
  { id: 'planning', label: 'Planning', shortLabel: 'Planning', description: 'Decomposing research plan' },
  {
    id: 'researching',
    label: 'Parallel Research',
    shortLabel: 'Research',
    description: 'Grounded sub-agent search',
  },
  {
    id: 'consolidating',
    label: 'Consolidation',
    shortLabel: 'Consolidate',
    description: 'Synthesizing visuals & prose',
  },
  {
    id: 'reviewing',
    label: 'Holistic Review',
    shortLabel: 'Review',
    description: 'Quality & fact verification',
  },
  {
    id: 'publishing',
    label: 'PDF & Publishing',
    shortLabel: 'Publish',
    description: 'Rendering PDF & saving',
  },
];

export const LiveProgressView: React.FC<LiveProgressViewProps> = ({
  record,
  sidebarOpen,
  approvingPlan,
  onApprovePlan,
  onRetry,
  onBackToHome,
}) => {
  const [elapsedSec, setElapsedSec] = useState(0);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  useEffect(() => {
    const startMs = new Date(
      record.updated_at && record.amendment_instruction ? record.updated_at : record.created_at,
    ).getTime();
    const validStart = Number.isNaN(startMs) ? Date.now() : startMs;

    const tick = () => {
      const diff = Math.max(0, Math.floor((Date.now() - validStart) / 1000));
      setElapsedSec(diff);
    };
    tick();

    if (
      record.status === 'failed' ||
      record.status === 'completed' ||
      record.status === 'cancelled' ||
      record.status === 'awaiting_approval'
    ) {
      return;
    }
    const interval = window.setInterval(tick, 1000);
    return () => window.clearInterval(interval);
  }, [record.created_at, record.updated_at, record.amendment_instruction, record.status]);

  // Reset manual node selection when switching to a different report
  useEffect(() => {
    setSelectedNodeId(null);
  }, [record.report_id]);

  const stages: PipelineStage[] = CANONICAL_STAGES.map((canonical) => {
    const found = record.stages?.find(
      (s) => s.id === canonical.id || s.label.toLowerCase() === canonical.label.toLowerCase(),
    );
    return (
      found ?? {
        id: canonical.id,
        label: canonical.label,
        status: 'pending',
      }
    );
  });

  const pct = Math.min(100, Math.max(0, Math.round(record.progress_pct || 0)));
  const isFailed = record.status === 'failed';
  const isCancelled = record.status === 'cancelled';
  const isAwaitingApproval = record.status === 'awaiting_approval';
  const totalSourcesSoFar = record.subtopics.reduce((acc, s) => acc + (s.sources_found || 0), 0);
  const completedSubtopics = record.subtopics.filter((s) => s.status === 'completed').length;

  const formatTimer = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}:${String(s).padStart(2, '0')}`;
  };

  return (
    <div className="max-w-[1440px] mx-auto px-4 sm:px-6 xl:px-7 py-6 lg:py-8 animate-fade-up">
      {/* Split Layout: Left Progress & Sub-Topics | Right Sticky Agent Delegation Visualizer */}
      <div
        className={cn(
          'grid grid-cols-1 gap-6 items-start',
          sidebarOpen
            ? 'xl:grid-cols-[minmax(0,1fr)_412px] 2xl:grid-cols-[minmax(0,1.08fr)_464px]'
            : 'lg:grid-cols-[minmax(0,1fr)_412px] xl:grid-cols-[minmax(0,1.08fr)_464px]',
        )}
      >
        {/* LEFT COLUMN: Header, Progress Bar, 5-Stage Stepper, Memory Bank, Sub-Topic Cards */}
        <div className="min-w-0 space-y-5">
          {/* Header & Stepper Card */}
          <div className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-5 sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-2 min-w-0 flex-1">
                <div className="flex items-center flex-wrap gap-2">
                  {isFailed ? (
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                      <AlertCircle className="w-3.5 h-3.5" />
                      Run Interrupted
                    </span>
                  ) : isCancelled ? (
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] font-semibold bg-slate-100 text-slate-700 border border-slate-200">
                      <Ban className="w-3.5 h-3.5" />
                      Cancelled
                    </span>
                  ) : isAwaitingApproval ? (
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200/90">
                      <UserCheck className="w-3.5 h-3.5" />
                      Awaiting Plan Approval
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] font-semibold bg-blue-50 text-[#1A73E8] border border-blue-200/80">
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      {record.amendment_instruction
                        ? `Amending → v${record.pending_version || record.current_version + 1}`
                        : 'Deep Research Active'}
                    </span>
                  )}

                  <span className="px-2.5 py-1 rounded-full text-[11.5px] font-medium bg-slate-100 text-slate-600 capitalize">
                    {record.depth || 'comprehensive'} depth
                  </span>

                  <span className="text-[11px] font-mono text-slate-400">
                    {record.report_id}
                  </span>
                </div>

                <h1 className="font-display text-lg sm:text-[22px] font-bold text-slate-900 leading-snug">
                  {record.title || record.topic}
                </h1>

                {record.amendment_instruction && (
                  <p className="text-[13px] text-slate-600 bg-blue-50/50 border border-blue-100 rounded-lg px-3 py-2">
                    <span className="font-semibold text-[#1A73E8]">Amendment:</span>{' '}
                    {record.amendment_instruction}
                  </p>
                )}
              </div>

              {/* Elapsed Timer & Progress Percentage */}
              <div className="flex items-center gap-3.5 shrink-0">
                <div className="text-right">
                  <div className="flex items-center justify-end gap-1 text-[11.5px] text-slate-500">
                    <Clock className="w-3 h-3" />
                    <span>Elapsed</span>
                  </div>
                  <p className="font-mono text-[17px] font-semibold text-slate-900 tabular-nums mt-0.5">
                    {record.total_duration_ms
                      ? formatDurationMs(record.total_duration_ms)
                      : formatTimer(elapsedSec)}
                  </p>
                </div>
                <div className="h-8 w-px bg-slate-200" />
                <div className="text-right">
                  <p className="text-[11.5px] text-slate-500">Progress</p>
                  <p className="font-mono text-[17px] font-bold text-[#1A73E8] tabular-nums mt-0.5">
                    {pct}%
                  </p>
                </div>
              </div>
            </div>

            {/* Smooth Progress Bar */}
            <div className="mt-5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px] mb-2">
                <span className="font-medium text-slate-700 truncate max-w-full">
                  {record.current_stage ||
                    (isFailed
                      ? 'Workflow encountered an error'
                      : 'Orchestrating multi-agent research pipeline...')}
                </span>
                {totalSourcesSoFar > 0 && (
                  <span className="text-slate-500 tabular-nums font-medium shrink-0 text-[12px]">
                    {totalSourcesSoFar} grounded {totalSourcesSoFar === 1 ? 'source' : 'sources'}
                  </span>
                )}
              </div>
              <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden border border-slate-200/70 relative">
                <div
                  className={cn(
                    'h-full rounded-full transition-all duration-700 ease-out relative overflow-hidden',
                    isFailed
                      ? 'bg-amber-500'
                      : isCancelled
                        ? 'bg-slate-400'
                        : isAwaitingApproval
                          ? 'bg-gradient-to-r from-indigo-500 to-amber-500'
                          : 'bg-gradient-to-r from-[#1A73E8] to-[#2563EB]',
                  )}
                  style={{ width: `${Math.max(pct, 4)}%` }}
                >
                  {!isFailed && !isCancelled && !isAwaitingApproval && pct < 100 && (
                    <div className="absolute inset-0 bg-gradient-to-r from-transparent via-white/35 to-transparent animate-shimmer" />
                  )}
                </div>
              </div>
            </div>

            {/* Compact Connected 5-Stage Milestone Stepper (fits 1280px split pane with zero cramping) */}
            <div className="mt-6 pt-5 border-t border-slate-100">
              <div className="grid grid-cols-5 gap-2 relative">
                {/* Connecting Track Line behind circles */}
                <div className="hidden sm:block absolute top-[13px] left-[10%] right-[10%] h-[2px] bg-slate-200 pointer-events-none" />

                {stages.map((stage, idx) => {
                  const meta = CANONICAL_STAGES[idx];
                  const isRunning = stage.status === 'running';
                  const isDone = stage.status === 'completed';
                  const isStageFailed = stage.status === 'failed';

                  return (
                    <div
                      key={stage.id}
                      className="relative flex flex-col items-center text-center px-1"
                    >
                      <div
                        className={cn(
                          'relative z-10 w-7 h-7 rounded-full flex items-center justify-center text-[11px] font-bold transition-all',
                          isRunning
                            ? 'bg-[#1A73E8] text-white ring-4 ring-blue-100'
                            : isDone
                              ? 'bg-emerald-600 text-white'
                              : isStageFailed
                                ? 'bg-amber-500 text-white'
                                : 'bg-white text-slate-400 border border-slate-200',
                        )}
                      >
                        {isDone ? (
                          <Check className="w-3.5 h-3.5" />
                        ) : isRunning ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : isStageFailed ? (
                          <AlertCircle className="w-3.5 h-3.5" />
                        ) : (
                          idx + 1
                        )}
                      </div>

                      <p
                        className={cn(
                          'mt-2 text-[11.5px] font-semibold leading-tight',
                          isRunning
                            ? 'text-[#1557B0]'
                            : isDone
                              ? 'text-slate-900'
                              : isStageFailed
                                ? 'text-amber-900'
                                : 'text-slate-400',
                        )}
                      >
                        <span className="hidden sm:inline">{meta?.shortLabel || stage.label}</span>
                        <span className="sm:hidden">{idx + 1}</span>
                      </p>

                      <span className="mt-0.5 text-[10.5px] font-mono tabular-nums text-slate-400 min-h-[15px]">
                        {stage.duration_ms ? (
                          formatDurationMs(stage.duration_ms)
                        ) : isRunning ? (
                          <span className="text-[#1A73E8] font-semibold uppercase text-[9.5px]">
                            Live
                          </span>
                        ) : (
                          '—'
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Error Card if Failed */}
            {isFailed && (
              <div className="mt-5 p-4.5 rounded-xl bg-amber-50/80 border border-amber-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="flex items-start gap-3">
                  <AlertCircle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
                  <div>
                    <h3 className="text-[13.5px] font-semibold text-amber-950">
                      Research run did not complete
                    </h3>
                    <p className="text-[12.5px] text-amber-800 mt-1 leading-relaxed">
                      {record.error || 'An unexpected error occurred during multi-agent execution.'}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={onBackToHome}
                    className="px-3 py-1.5 rounded-lg text-[12.5px] font-medium text-slate-700 bg-white border border-slate-200 hover:bg-slate-50 cursor-pointer"
                  >
                    New Search
                  </button>
                  <button
                    type="button"
                    onClick={() => onRetry(record)}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-[12.5px] font-medium bg-[#1A73E8] text-white hover:bg-[#1557B0] shadow-xs cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    Retry
                  </button>
                </div>
              </div>
            )}

            {/* Cancelled State Card */}
            {isCancelled && (
              <div className="mt-5 p-4.5 rounded-xl bg-slate-50 border border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="flex items-start gap-3">
                  <Ban className="w-5 h-5 text-slate-500 shrink-0 mt-0.5" />
                  <div>
                    <h3 className="text-[13.5px] font-semibold text-slate-900">
                      Research plan was cancelled
                    </h3>
                    <p className="text-[12.5px] text-slate-600 mt-1 leading-relaxed">
                      {record.approval_decision?.notes ||
                        'Execution stopped at the Human-in-the-Loop confirmation gate before sub-agents were dispatched.'}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={onBackToHome}
                    className="px-3 py-1.5 rounded-lg text-[12.5px] font-medium text-slate-700 bg-white border border-slate-200 hover:bg-slate-50 cursor-pointer"
                  >
                    New Search
                  </button>
                  <button
                    type="button"
                    onClick={() => onRetry(record)}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-[12.5px] font-medium bg-[#1A73E8] text-white hover:bg-[#1557B0] shadow-xs cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    Re-run Topic
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Human-in-the-Loop Research Plan Confirmation Card */}
          {isAwaitingApproval && (
            <PlanApprovalCard
              record={record}
              submitting={approvingPlan}
              onApprovePlan={onApprovePlan}
            />
          )}

          {/* Recalled Memory Bank Chips */}
          {record.recalled_memories && record.recalled_memories.length > 0 && (
            <div className="bg-white rounded-2xl border border-violet-200/70 p-4 sm:px-5 flex flex-col gap-2.5 shadow-2xs">
              <div className="inline-flex items-center gap-2 text-[12px] font-semibold text-violet-700">
                <Brain className="w-3.5 h-3.5" />
                <span>Memory Bank Context Applied</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {record.recalled_memories.map((mem, idx) => (
                  <span
                    key={`${idx}-${mem.slice(0, 16)}`}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] bg-violet-50 text-violet-800 border border-violet-200/70"
                  >
                    <Sparkles className="w-3 h-3 text-violet-500 shrink-0" />
                    <span>{mem}</span>
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Parallel Sub-Topic Researcher Grid (shown once running/approved/completed) */}
          {!isAwaitingApproval && (
            <div>
            <div className="flex items-center justify-between mb-3 px-0.5">
              <div>
                <h2 className="font-display text-[15px] font-semibold text-slate-900">
                  Parallel Sub-Topic Researchers
                </h2>
                <p className="text-[12px] text-slate-500 mt-0.5">
                  Click any card to focus that sub-agent in the delegation graph.
                </p>
              </div>
              {record.subtopics.length > 0 && (
                <span className="text-[11.5px] font-mono font-medium px-2.5 py-1 rounded-full bg-white border border-slate-200 text-slate-600 tabular-nums shrink-0">
                  {completedSubtopics}/{record.subtopics.length} done
                </span>
              )}
            </div>

            {record.subtopics.length === 0 ? (
              <div className="bg-white rounded-2xl border border-dashed border-slate-200 p-7 text-center">
                <Loader2 className="w-5 h-5 text-[#1A73E8] animate-spin mx-auto mb-2.5" />
                <p className="text-[13.5px] font-medium text-slate-700">
                  Planning sub-topics and assigning parallel researchers...
                </p>
                <p className="text-[12px] text-slate-400 mt-1">
                  Sub-agent cards will populate here as the Orchestrator fans out tasks.
                </p>
              </div>
            ) : (
              <div
                className={cn(
                  'grid grid-cols-1 gap-3.5',
                  sidebarOpen ? '2xl:grid-cols-2' : 'md:grid-cols-2 lg:grid-cols-1 2xl:grid-cols-2',
                )}
              >
                {record.subtopics.map((sub, idx) => {
                  const isRunning = sub.status === 'running' || sub.status === 'searching';
                  const isDone = sub.status === 'completed';
                  const isSubFailed = sub.status === 'failed';
                  const subNodeId = `subtopic:${sub.id}`;
                  const isFocused = selectedNodeId === subNodeId;

                  return (
                    <div
                      key={sub.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => setSelectedNodeId(subNodeId)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          setSelectedNodeId(subNodeId);
                        }
                      }}
                      className={cn(
                        'bg-white rounded-xl border p-4 transition-all shadow-2xs cursor-pointer text-left',
                        isFocused
                          ? 'border-[#1A73E8] ring-2 ring-blue-100'
                          : isRunning
                            ? 'border-blue-200 ring-2 ring-blue-50'
                            : isDone
                              ? 'border-emerald-200/80 hover:border-emerald-300'
                              : isSubFailed
                                ? 'border-amber-200'
                                : 'border-slate-200/80 hover:border-slate-300',
                      )}
                    >
                      <div className="flex items-start justify-between gap-2.5">
                        <div className="flex items-start gap-2.5 min-w-0">
                          <div
                            className={cn(
                              'mt-0.5 w-6 h-6 rounded-lg flex items-center justify-center shrink-0 text-[10.5px] font-mono font-bold',
                              isDone
                                ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                                : isRunning
                                  ? 'bg-blue-50 text-[#1A73E8] border border-blue-200'
                                  : isSubFailed
                                    ? 'bg-amber-50 text-amber-700 border border-amber-200'
                                    : 'bg-slate-100 text-slate-500',
                            )}
                          >
                            {isDone ? (
                              <Check className="w-3.5 h-3.5" />
                            ) : isRunning ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              `A${idx + 1}`
                            )}
                          </div>
                          <div className="min-w-0">
                            <h3 className="text-[13.5px] font-semibold text-slate-900 leading-snug">
                              {sub.title}
                            </h3>
                            <p className="text-[11.5px] text-slate-500 mt-0.5">
                              {isRunning
                                ? 'Searching & grounding evidence...'
                                : isDone
                                  ? 'Findings verified & submitted'
                                  : isSubFailed
                                    ? 'Partial or failed search'
                                    : 'Queued for parallel worker'}
                            </p>
                          </div>
                        </div>

                        <div className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-slate-50 border border-slate-200/80 text-[11px] font-mono font-medium text-slate-700 shrink-0 tabular-nums">
                          <Globe className="w-3 h-3 text-teal-600" />
                          <span>{sub.sources_found}</span>
                        </div>
                      </div>

                      {/* Live Search Queries */}
                      {sub.queries && sub.queries.length > 0 && (
                        <div className="mt-3 pt-2.5 border-t border-slate-100 flex flex-wrap gap-1.5">
                          {sub.queries.slice(0, 3).map((q, qIdx) => (
                            <span
                              key={`${sub.id}-q-${qIdx}`}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-50 border border-slate-200/70 text-[11px] text-slate-600 max-w-full"
                            >
                              <Search className="w-2.5 h-2.5 text-slate-400 shrink-0" />
                              <span className="truncate max-w-[240px]">{q}</span>
                            </span>
                          ))}
                        </div>
                      )}

                      {sub.summary && (
                        <p className="mt-2 text-[12px] text-slate-600 line-clamp-2 leading-relaxed">
                          {sub.summary}
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
            </div>
          )}
        </div>

        {/* RIGHT COLUMN: Sticky Live Agent Delegation Visualizer */}
        <div className="lg:sticky lg:top-[76px] min-w-0">
          <AgentDelegationPanel
            record={record}
            selectedNodeId={selectedNodeId}
            onSelectNode={setSelectedNodeId}
          />
        </div>
      </div>
    </div>
  );
};
