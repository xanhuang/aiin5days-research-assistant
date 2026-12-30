import React, { useEffect, useMemo, useRef } from 'react';
import {
  ArrowRight,
  Brain,
  CheckCircle2,
  Clock,
  Cpu,
  FileCheck2,
  GitBranch,
  Globe,
  Layers,
  Loader2,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  UserCheck,
  X,
} from 'lucide-react';
import type { AgentEvent, ResearchReportRecord } from '@/types/research';
import { cn, formatDurationMs, formatTimestampTime } from '@/utils/format';
import {
  AgentDelegationGraph,
  deriveAgentGraphState,
  type AgentNodeDescriptor,
} from './AgentDelegationGraph';

interface AgentDelegationPanelProps {
  record: ResearchReportRecord;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string | null) => void;
}

function formatAgentName(raw: string, record: ResearchReportRecord): string {
  const clean = (raw || '').trim();
  if (!clean) return 'Orchestrator';
  if (clean.startsWith('subtopic:')) {
    const subId = clean.slice('subtopic:'.length);
    const idx = record.subtopics.findIndex((s) => s.id === subId);
    if (idx >= 0) return `Sub-Agent ${idx + 1}`;
    return 'Sub-Agent';
  }
  const map: Record<string, string> = {
    user: 'User',
    context_loader: 'Context Loader',
    prelim_researcher: 'Prelim Search',
    memory_recaller: 'Memory Bank',
    memory_bank: 'Memory Bank',
    initial_context_join: 'JoinNode',
    planner: 'Orchestrator',
    orchestrator: 'Orchestrator',
    plan_approval_gate: 'Plan Approval',
    human: 'Researcher',
    split_subtopics: 'Orchestrator',
    subtopic_researcher_worker: 'Sub-Agent',
    collect_findings: 'JoinNode',
    consolidator: 'Consolidator',
    normalize_report: 'Consolidator',
    reviewer: 'Reviewer',
    route_review: 'Reviewer',
    refiner: 'Refiner',
    publisher: 'Publisher',
    google_search: 'Google Search',
    weasyprint: 'WeasyPrint PDF',
  };
  return map[clean.toLowerCase()] ?? clean.replace(/_/g, ' ');
}

function buildFallbackEvents(record: ResearchReportRecord): AgentEvent[] {
  const fallback: AgentEvent[] = [];
  const ts = record.updated_at || record.created_at;
  const stageMap = new Map(record.stages.map((s) => [s.id, s]));

  const plan = stageMap.get('planning');
  const research = stageMap.get('researching');
  const consolidate = stageMap.get('consolidating');
  const review = stageMap.get('reviewing');
  const publish = stageMap.get('publishing');

  fallback.push({
    id: 'fb-context',
    timestamp: plan?.started_at || record.created_at,
    from_agent: 'context_loader',
    to_agent: 'prelim_researcher',
    node_id: 'prelim_researcher',
    kind: 'search',
    label: 'Initial context & exploratory search',
    detail: 'Launching preliminary web grounding and Memory Bank recall in parallel.',
    status: plan?.status === 'completed' || research?.status !== 'pending' ? 'completed' : 'running',
  });

  if (record.recalled_memories.length > 0) {
    fallback.push({
      id: 'fb-memory',
      timestamp: plan?.started_at || ts,
      from_agent: 'context_loader',
      to_agent: 'memory_recaller',
      node_id: 'memory_recaller',
      kind: 'memory',
      label: `Recalled ${record.recalled_memories.length} Memory Bank preferences`,
      detail: record.recalled_memories[0],
      status: 'completed',
    });
  }

  if (record.status === 'awaiting_approval') {
    fallback.push({
      id: 'fb-approval-wait',
      timestamp: ts,
      from_agent: 'planner',
      to_agent: 'plan_approval_gate',
      node_id: 'plan_approval_gate',
      kind: 'approval',
      label: 'Awaiting Human Plan Confirmation',
      detail: 'Paused at ADK v2 RequestInput gate so you can review or customize sub-topics.',
      status: 'running',
    });
  } else if (record.approval_decision?.approved) {
    fallback.push({
      id: 'fb-approval-done',
      timestamp: record.approval_decision.decided_at || ts,
      from_agent: 'plan_approval_gate',
      to_agent: 'planner',
      node_id: 'plan_approval_gate',
      kind: 'approval',
      label: record.approval_decision.edited
        ? 'Plan Confirmed with User Edits'
        : 'Research Plan Approved by User',
      detail: record.approval_decision.notes || 'Resuming parallel sub-agent execution.',
      status: 'completed',
    });
  }

  if (record.subtopics.length > 0 && record.status !== 'awaiting_approval') {
    record.subtopics.forEach((sub, idx) => {
      fallback.push({
        id: `fb-del-${sub.id}`,
        timestamp: ts,
        from_agent: 'planner',
        to_agent: `subtopic:${sub.id}`,
        node_id: `subtopic:${sub.id}`,
        kind: 'delegate',
        label: `Delegated track ${idx + 1}: ${sub.title}`,
        detail:
          sub.queries.length > 0
            ? `Running ${sub.queries.length} grounded search ${sub.queries.length === 1 ? 'query' : 'queries'} (${sub.sources_found} sources)`
            : `Assigned to parallel worker (${sub.sources_found} sources gathered)`,
        status:
          sub.status === 'completed'
            ? 'completed'
            : sub.status === 'failed'
              ? 'failed'
              : 'running',
      });
    });
  }

  if (consolidate && consolidate.status !== 'pending') {
    fallback.push({
      id: 'fb-join',
      timestamp: consolidate.started_at || ts,
      from_agent: 'collect_findings',
      to_agent: 'consolidator',
      node_id: 'consolidator',
      kind: 'synthesize',
      label: 'Synthesizing infographic report',
      detail: consolidate.detail || 'Compiling verified claims, charts, timeline, and tables.',
      status: consolidate.status,
    });
  }

  if (review && review.status !== 'pending') {
    fallback.push({
      id: 'fb-review',
      timestamp: review.started_at || ts,
      from_agent: 'consolidator',
      to_agent: 'reviewer',
      node_id: 'reviewer',
      kind: 'review',
      label:
        record.review_iteration > 1
          ? `Holistic quality review (Pass ${record.review_iteration})`
          : 'Holistic quality & grounding review',
      detail: review.detail || 'Auditing citation coverage, chart accuracy, and balance.',
      status: review.status,
    });
  }

  if (publish && publish.status !== 'pending') {
    fallback.push({
      id: 'fb-publish',
      timestamp: publish.started_at || ts,
      from_agent: 'reviewer',
      to_agent: 'publisher',
      node_id: 'publisher',
      kind: 'publish',
      label: 'Approved -> Publishing PDF & report',
      detail: publish.detail || 'Generating WeasyPrint PDF with inline SVGs and persisting to GCS.',
      status: publish.status,
    });
  }

  return fallback;
}

function getKindMeta(kind: string) {
  switch (kind) {
    case 'delegate':
      return { icon: GitBranch, color: 'text-[#1A73E8] bg-blue-50 border-blue-200/80' };
    case 'approval':
      return { icon: UserCheck, color: 'text-indigo-700 bg-indigo-50 border-indigo-200/80' };
    case 'search':
      return { icon: Search, color: 'text-teal-700 bg-teal-50 border-teal-200/80' };
    case 'memory':
      return { icon: Brain, color: 'text-violet-700 bg-violet-50 border-violet-200/80' };
    case 'join':
      return { icon: Layers, color: 'text-slate-700 bg-slate-100 border-slate-200' };
    case 'synthesize':
      return { icon: Sparkles, color: 'text-indigo-700 bg-indigo-50 border-indigo-200/80' };
    case 'review':
      return { icon: ShieldCheck, color: 'text-emerald-700 bg-emerald-50 border-emerald-200/80' };
    case 'refine':
      return { icon: RefreshCw, color: 'text-amber-700 bg-amber-50 border-amber-200/80' };
    case 'publish':
      return { icon: FileCheck2, color: 'text-emerald-700 bg-emerald-50 border-emerald-200/80' };
    default:
      return { icon: Cpu, color: 'text-slate-600 bg-slate-100 border-slate-200' };
  }
}

export const AgentDelegationPanel: React.FC<AgentDelegationPanelProps> = ({
  record,
  selectedNodeId,
  onSelectNode,
}) => {
  const feedScrollRef = useRef<HTMLDivElement>(null);

  const graphState = useMemo(() => deriveAgentGraphState(record), [record]);

  const displayedEvents = useMemo(() => {
    if (record.agent_events && record.agent_events.length > 0) {
      return record.agent_events.slice(-40);
    }
    return buildFallbackEvents(record);
  }, [record]);

  // Keep feed smoothly scrolled to the newest event as handoffs arrive
  useEffect(() => {
    const el = feedScrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [displayedEvents.length]);

  const inspectedNode: AgentNodeDescriptor | null = useMemo(() => {
    const key = selectedNodeId || graphState.primaryActiveNodeId;
    return graphState.descriptors[key] ?? null;
  }, [selectedNodeId, graphState]);

  const isRunning =
    record.status === 'queued' ||
    record.status === 'running' ||
    record.status === 'researching';
  const isAwaitingApproval = record.status === 'awaiting_approval';

  return (
    <aside
      aria-label="Live Multi-Agent Orchestration and Delegation Visualizer"
      className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial overflow-hidden flex flex-col"
    >
      {/* Top Panel Header */}
      <div className="px-4.5 py-3.5 border-b border-slate-100 flex items-center justify-between gap-2 bg-slate-50/60">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-7 h-7 rounded-lg bg-blue-50 text-[#1A73E8] border border-blue-200/80 flex items-center justify-center shrink-0">
            <GitBranch className="w-3.5 h-3.5" />
          </div>
          <div className="min-w-0">
            <h2 className="font-display text-[14px] font-bold text-slate-900 truncate">
              Agent Delegation Graph
            </h2>
            <p className="text-[11px] text-slate-500 truncate">
              ADK v2 live orchestration &amp; sub-agent fan-out
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {record.review_iteration > 0 && (
            <span className="px-2 py-0.5 rounded-full text-[10.5px] font-mono font-semibold bg-amber-50 text-amber-800 border border-amber-200/80 tabular-nums">
              Rev {record.review_iteration}
            </span>
          )}
          {isAwaitingApproval ? (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-800 border border-amber-200/90">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
              Awaiting Approval
            </span>
          ) : isRunning ? (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-blue-50 text-[#1A73E8] border border-blue-200/80 tabular-nums">
              <span className="w-1.5 h-1.5 rounded-full bg-[#1A73E8] animate-pulse" />
              {graphState.activeCount > 0 ? `${graphState.activeCount} active` : 'Live'}
            </span>
          ) : record.status === 'completed' ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200/80">
              <CheckCircle2 className="w-3 h-3" />
              Done
            </span>
          ) : record.status === 'cancelled' ? (
            <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-600 border border-slate-200">
              Cancelled
            </span>
          ) : (
            <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
              Halted
            </span>
          )}
        </div>
      </div>

      {/* Animated SVG ADK v2 Graph */}
      <div className="px-3 pt-2.5 pb-1.5 bg-white">
        <AgentDelegationGraph
          graphState={graphState}
          selectedNodeId={selectedNodeId ?? graphState.primaryActiveNodeId}
          onSelectNode={(id) => onSelectNode(id)}
          reviewIteration={record.review_iteration}
          recalledMemoryCount={record.recalled_memories.length}
        />

        {/* Compact Status Legend */}
        <div className="mt-1 px-2 py-2 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-500">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#2563EB]" />
              Active
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-emerald-500" />
              Done
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-amber-500" />
              Revise
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-slate-300" />
              Pending
            </span>
          </div>
          <span className="text-[10px] text-slate-400">Click any node to inspect</span>
        </div>
      </div>

      {/* Interactive Node Inspector */}
      {inspectedNode && (
        <div className="mx-3.5 mb-3 rounded-xl border border-slate-200/90 bg-slate-50/85 p-3.5 space-y-2">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span
                  className={cn(
                    'w-2 h-2 rounded-full shrink-0',
                    inspectedNode.status === 'running'
                      ? 'bg-[#2563EB] animate-pulse'
                      : inspectedNode.status === 'awaiting'
                        ? 'bg-amber-500 animate-pulse'
                        : inspectedNode.status === 'completed'
                          ? 'bg-emerald-500'
                          : inspectedNode.status === 'failed'
                            ? 'bg-rose-500'
                            : 'bg-slate-300',
                  )}
                />
                <h3 className="text-[12.5px] font-bold text-slate-900 leading-snug">
                  {inspectedNode.label}
                </h3>
              </div>
              <p className="text-[11px] text-slate-500 mt-0.5">{inspectedNode.role}</p>
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              <span
                className={cn(
                  'px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold uppercase',
                  inspectedNode.status === 'running'
                    ? 'bg-blue-100 text-[#1D4ED8]'
                    : inspectedNode.status === 'awaiting'
                      ? 'bg-amber-100 text-amber-900'
                      : inspectedNode.status === 'completed'
                        ? 'bg-emerald-100 text-emerald-800'
                        : inspectedNode.status === 'failed'
                          ? 'bg-rose-100 text-rose-800'
                          : 'bg-slate-200/80 text-slate-600',
                )}
              >
                {inspectedNode.status === 'awaiting' ? 'AWAITING HUMAN' : inspectedNode.status}
              </span>
              {selectedNodeId && (
                <button
                  type="button"
                  onClick={() => onSelectNode(null)}
                  title="Auto-follow active node"
                  className="p-0.5 rounded text-slate-400 hover:text-slate-700 cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>

          {/* Model / Tool Badges + Metrics */}
          <div className="flex flex-wrap items-center gap-1.5">
            {inspectedNode.badges.map((b) => (
              <span
                key={b}
                className="px-1.5 py-0.5 rounded bg-white border border-slate-200/90 text-[10px] font-mono font-medium text-slate-600"
              >
                {b}
              </span>
            ))}
            {inspectedNode.sourcesCount !== undefined && inspectedNode.sourcesCount > 0 && (
              <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-teal-50 border border-teal-200/80 text-[10px] font-mono font-semibold text-teal-700 tabular-nums">
                <Globe className="w-2.5 h-2.5" />
                {inspectedNode.sourcesCount} sources
              </span>
            )}
            {inspectedNode.durationMs ? (
              <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-white border border-slate-200/90 text-[10px] font-mono text-slate-600 tabular-nums">
                <Clock className="w-2.5 h-2.5 text-slate-400" />
                {formatDurationMs(inspectedNode.durationMs)}
              </span>
            ) : null}
          </div>

          <p className="text-[11.5px] text-slate-600 leading-relaxed">{inspectedNode.description}</p>

          {inspectedNode.queries && inspectedNode.queries.length > 0 && (
            <div className="pt-1.5 border-t border-slate-200/70 flex flex-wrap gap-1">
              {inspectedNode.queries.slice(0, 3).map((q, idx) => (
                <span
                  key={idx}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white border border-slate-200/80 text-[10.5px] text-slate-600 max-w-full"
                >
                  <Search className="w-2.5 h-2.5 text-slate-400 shrink-0" />
                  <span className="truncate max-w-[290px]">{q}</span>
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Live Delegation Feed */}
      <div className="border-t border-slate-100 bg-slate-50/40">
        <div className="px-4 py-2.5 border-b border-slate-100 flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Live Delegation Feed
          </span>
          <span className="text-[10.5px] font-mono text-slate-400 tabular-nums">
            {displayedEvents.length} {displayedEvents.length === 1 ? 'handoff' : 'handoffs'}
          </span>
        </div>

        <div
          ref={feedScrollRef}
          className="max-h-[215px] overflow-y-auto divide-y divide-slate-100 px-3.5 py-1.5"
        >
          {displayedEvents.map((ev) => {
            const meta = getKindMeta(ev.kind);
            const Icon = meta.icon;
            const fromLabel = formatAgentName(ev.from_agent, record);
            const toLabel = formatAgentName(ev.to_agent, record);
            const isEvtRunning = ev.status === 'running';

            return (
              <button
                key={ev.id}
                type="button"
                onClick={() => {
                  const target = ev.node_id || ev.to_agent;
                  if (target && graphState.descriptors[target]) {
                    onSelectNode(target);
                  }
                }}
                className="w-full text-left py-2.5 px-1.5 rounded-lg hover:bg-white/90 transition-colors flex items-start gap-2.5 cursor-pointer"
              >
                <span
                  className={cn(
                    'mt-0.5 w-6 h-6 rounded-md border flex items-center justify-center shrink-0',
                    meta.color,
                  )}
                >
                  {isEvtRunning ? (
                    <Loader2 className="w-3 h-3 animate-spin" />
                  ) : (
                    <Icon className="w-3 h-3" />
                  )}
                </span>

                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-800 truncate">
                      <span className="truncate max-w-[96px]">{fromLabel}</span>
                      <ArrowRight className="w-2.5 h-2.5 text-slate-400 shrink-0" />
                      <span className="text-[#1A73E8] truncate max-w-[116px]">{toLabel}</span>
                    </span>
                    {ev.timestamp && (
                      <span className="text-[10px] font-mono text-slate-400 tabular-nums shrink-0">
                        {formatTimestampTime(ev.timestamp)}
                      </span>
                    )}
                  </div>
                  <p className="text-[11.5px] font-medium text-slate-700 mt-0.5 line-clamp-1">
                    {ev.label}
                  </p>
                  {ev.detail && (
                    <p className="text-[11px] text-slate-500 mt-0.5 line-clamp-2 leading-snug">
                      {ev.detail}
                    </p>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </aside>
  );
};
