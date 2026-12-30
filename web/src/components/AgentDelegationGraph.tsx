import React from 'react';
import type { PipelineStage, ResearchReportRecord, SubTopicProgress } from '@/types/research';

export type NodeVisualStatus = 'idle' | 'running' | 'completed' | 'failed';

export interface AgentNodeDescriptor {
  id: string;
  label: string;
  role: string;
  status: NodeVisualStatus;
  badges: string[];
  description: string;
  queries?: string[];
  sourcesCount?: number;
  durationMs?: number | null;
  isGhost?: boolean;
}

export interface DerivedGraphState {
  nodes: Record<string, NodeVisualStatus>;
  subtopicNodes: Array<{
    nodeId: string;
    index: number;
    subtopic?: SubTopicProgress;
    status: NodeVisualStatus;
    isGhost: boolean;
  }>;
  reviseActive: boolean;
  reviseTraversed: boolean;
  approveActive: boolean;
  approveCompleted: boolean;
  activeCount: number;
  descriptors: Record<string, AgentNodeDescriptor>;
  primaryActiveNodeId: string;
}

function getStageStatus(stages: PipelineStage[], id: string): PipelineStage['status'] {
  const found = stages.find((s) => s.id === id);
  return found?.status ?? 'pending';
}

function getStageDuration(stages: PipelineStage[], id: string): number | null {
  const found = stages.find((s) => s.id === id);
  return found?.duration_ms ?? null;
}

function mapSubtopicStatus(sub: SubTopicProgress, activeSet: Set<string>): NodeVisualStatus {
  if (activeSet.has(`subtopic:${sub.id}`) || activeSet.has(sub.id)) return 'running';
  if (sub.status === 'running' || sub.status === 'searching') return 'running';
  if (sub.status === 'completed') return 'completed';
  if (sub.status === 'failed') return 'failed';
  return 'idle';
}

function wrapTwoLines(text: string, maxCharsPerLine: number): [string, string] {
  const clean = text.trim();
  if (clean.length <= maxCharsPerLine) return [clean, ''];
  const words = clean.split(/\s+/);
  let line1 = '';
  let line2 = '';
  for (const word of words) {
    if (!line1) {
      line1 = word.slice(0, maxCharsPerLine);
    } else if ((line1 + ' ' + word).length <= maxCharsPerLine) {
      line1 += ' ' + word;
    } else if (!line2) {
      line2 = word;
    } else if ((line2 + ' ' + word).length <= maxCharsPerLine - 1) {
      line2 += ' ' + word;
    } else {
      if (!line2.endsWith('…')) {
        line2 = line2.slice(0, Math.max(1, maxCharsPerLine - 1)).trimEnd() + '…';
      }
      break;
    }
  }
  if (line2.length > maxCharsPerLine) {
    line2 = line2.slice(0, maxCharsPerLine - 1).trimEnd() + '…';
  }
  return [line1, line2];
}

export function deriveAgentGraphState(record: ResearchReportRecord): DerivedGraphState {
  const stages = record.stages ?? [];
  const subtopics = record.subtopics ?? [];
  const activeSet = new Set<string>(record.active_nodes ?? []);
  const events = record.agent_events ?? [];

  const planSt = getStageStatus(stages, 'planning');
  const resSt = getStageStatus(stages, 'researching');
  const consSt = getStageStatus(stages, 'consolidating');
  const revSt = getStageStatus(stages, 'reviewing');
  const pubSt = getStageStatus(stages, 'publishing');

  const completedEventNodes = new Set<string>();
  const failedEventNodes = new Set<string>();
  const seenEventNodes = new Set<string>();
  events.forEach((ev) => {
    if (ev.node_id) seenEventNodes.add(ev.node_id);
    if (ev.to_agent) seenEventNodes.add(ev.to_agent);
    if (ev.status === 'completed') {
      if (ev.node_id) completedEventNodes.add(ev.node_id);
      if (ev.to_agent) completedEventNodes.add(ev.to_agent);
    } else if (ev.status === 'failed') {
      if (ev.node_id) failedEventNodes.add(ev.node_id);
      if (ev.to_agent) failedEventNodes.add(ev.to_agent);
    }
  });

  const pct = record.progress_pct || 0;
  const stageHint = (record.current_stage || '').toLowerCase();
  const isCompletedAll = record.status === 'completed';
  const isFailedRun = record.status === 'failed';
  const hasExplicitActive = activeSet.size > 0;

  // Resolve top-tier planning nodes
  const planDone =
    isCompletedAll ||
    planSt === 'completed' ||
    resSt === 'running' ||
    resSt === 'completed' ||
    consSt === 'running' ||
    consSt === 'completed' ||
    revSt === 'running' ||
    revSt === 'completed' ||
    pubSt === 'running' ||
    pubSt === 'completed';

  let contextLoader: NodeVisualStatus = 'idle';
  let prelimResearcher: NodeVisualStatus = 'idle';
  let memoryRecaller: NodeVisualStatus = 'idle';
  let planner: NodeVisualStatus = 'idle';

  if (planDone) {
    contextLoader = 'completed';
    prelimResearcher = 'completed';
    memoryRecaller = 'completed';
    planner = 'completed';
  } else if (planSt === 'failed') {
    contextLoader = 'completed';
    prelimResearcher = 'completed';
    memoryRecaller = 'completed';
    planner = 'failed';
  } else if (hasExplicitActive) {
    contextLoader = activeSet.has('context_loader')
      ? 'running'
      : completedEventNodes.has('context_loader') ||
          activeSet.has('prelim_researcher') ||
          activeSet.has('memory_recaller') ||
          activeSet.has('planner')
        ? 'completed'
        : 'idle';
    prelimResearcher = activeSet.has('prelim_researcher')
      ? 'running'
      : completedEventNodes.has('prelim_researcher') || activeSet.has('planner')
        ? 'completed'
        : 'idle';
    memoryRecaller = activeSet.has('memory_recaller')
      ? 'running'
      : completedEventNodes.has('memory_recaller') || activeSet.has('planner')
        ? 'completed'
        : 'idle';
    planner = activeSet.has('planner')
      ? 'running'
      : completedEventNodes.has('planner')
        ? 'completed'
        : 'idle';
  } else if (planSt === 'running' || record.status === 'queued' || record.status === 'running') {
    // Smart fallback based on progress percentage & stage hint
    if (pct <= 8 || stageHint.includes('queue') || stageHint.includes('prepar') || stageHint.includes('load')) {
      contextLoader = 'running';
    } else if (pct <= 16 || stageHint.includes('prelim') || stageHint.includes('memory')) {
      contextLoader = 'completed';
      prelimResearcher = 'running';
      memoryRecaller = 'running';
    } else {
      contextLoader = 'completed';
      prelimResearcher = 'completed';
      memoryRecaller = 'completed';
      planner = 'running';
    }
  }

  // Override with explicit active_nodes if still running
  if (activeSet.has('context_loader')) contextLoader = 'running';
  if (activeSet.has('prelim_researcher')) prelimResearcher = 'running';
  if (activeSet.has('memory_recaller')) memoryRecaller = 'running';
  if (activeSet.has('planner')) planner = 'running';

  // Resolve parallel subtopic nodes (up to 5 real subtopics, or 3 ghost placeholders)
  const subtopicNodes =
    subtopics.length > 0
      ? subtopics.slice(0, 5).map((sub, idx) => ({
          nodeId: `subtopic:${sub.id}`,
          index: idx,
          subtopic: sub,
          status: isCompletedAll ? ('completed' as NodeVisualStatus) : mapSubtopicStatus(sub, activeSet),
          isGhost: false,
        }))
      : [0, 1, 2].map((idx) => ({
          nodeId: `ghost:${idx + 1}`,
          index: idx,
          subtopic: undefined,
          status: 'idle' as NodeVisualStatus,
          isGhost: true,
        }));

  // Collect findings (JoinNode)
  let collectFindings: NodeVisualStatus = 'idle';
  if (activeSet.has('collect_findings')) {
    collectFindings = 'running';
  } else if (
    isCompletedAll ||
    completedEventNodes.has('collect_findings') ||
    consSt === 'running' ||
    consSt === 'completed' ||
    revSt === 'running' ||
    revSt === 'completed' ||
    pubSt === 'running' ||
    pubSt === 'completed'
  ) {
    collectFindings = 'completed';
  } else if (resSt === 'completed') {
    collectFindings = 'completed';
  }

  // Consolidator
  let consolidator: NodeVisualStatus = 'idle';
  if (activeSet.has('consolidator')) {
    consolidator = 'running';
  } else if (consSt === 'failed') {
    consolidator = 'failed';
  } else if (
    isCompletedAll ||
    consSt === 'completed' ||
    revSt === 'running' ||
    revSt === 'completed' ||
    pubSt === 'running' ||
    pubSt === 'completed'
  ) {
    consolidator = 'completed';
  } else if (consSt === 'running') {
    consolidator = 'running';
  }

  // Reviewer & Refiner (conditional loop)
  const reviewIter = record.review_iteration || 0;
  const refinerExplicit =
    activeSet.has('refiner') || stageHint.includes('refin') || stageHint.includes('follow-up');
  const refinerSeen =
    refinerExplicit ||
    seenEventNodes.has('refiner') ||
    reviewIter > 1 ||
    (reviewIter > 0 && consolidator === 'running');

  let reviewer: NodeVisualStatus = 'idle';
  let refiner: NodeVisualStatus = 'idle';

  if (activeSet.has('reviewer')) {
    reviewer = 'running';
  } else if (revSt === 'failed') {
    reviewer = 'failed';
  } else if (isCompletedAll || revSt === 'completed' || pubSt === 'running' || pubSt === 'completed') {
    reviewer = 'completed';
  } else if (revSt === 'running' && !refinerExplicit) {
    reviewer = 'running';
  } else if (refinerExplicit || (reviewIter > 0 && consolidator === 'running')) {
    reviewer = 'completed';
  }

  if (refinerExplicit) {
    refiner = 'running';
  } else if (failedEventNodes.has('refiner')) {
    refiner = 'failed';
  } else if (completedEventNodes.has('refiner') || refinerSeen) {
    refiner = 'completed';
  }

  // Publisher
  let publisher: NodeVisualStatus = 'idle';
  if (activeSet.has('publisher')) {
    publisher = 'running';
  } else if (pubSt === 'failed') {
    publisher = 'failed';
  } else if (isCompletedAll || pubSt === 'completed') {
    publisher = 'completed';
  } else if (pubSt === 'running') {
    publisher = 'running';
  }

  // If overall run failed and no node marked failed yet, flag the latest active/non-idle stage node
  if (isFailedRun) {
    const allStatuses = [
      contextLoader,
      prelimResearcher,
      memoryRecaller,
      planner,
      collectFindings,
      consolidator,
      reviewer,
      refiner,
      publisher,
      ...subtopicNodes.map((s) => s.status),
    ];
    if (!allStatuses.includes('failed')) {
      if (publisher === 'running') publisher = 'failed';
      else if (refiner === 'running') refiner = 'failed';
      else if (reviewer === 'running') reviewer = 'failed';
      else if (consolidator === 'running') consolidator = 'failed';
      else if (planner === 'running') planner = 'failed';
    }
  }

  const nodes: Record<string, NodeVisualStatus> = {
    context_loader: contextLoader,
    prelim_researcher: prelimResearcher,
    memory_recaller: memoryRecaller,
    planner,
    collect_findings: collectFindings,
    consolidator,
    reviewer,
    refiner,
    publisher,
  };
  subtopicNodes.forEach((s) => {
    nodes[s.nodeId] = s.status;
  });

  const reviseActive = refiner === 'running' || (reviewIter > 0 && consolidator === 'running');
  const reviseTraversed = reviseActive || refiner === 'completed' || reviewIter > 1;
  const approveActive = publisher === 'running';
  const approveCompleted = publisher === 'completed';

  const activeIds = Object.entries(nodes)
    .filter(([, st]) => st === 'running')
    .map(([id]) => id);

  // Build interactive node descriptors
  const descriptors: Record<string, AgentNodeDescriptor> = {
    context_loader: {
      id: 'context_loader',
      label: 'Context Loader',
      role: 'ADK v2 @node • Entrypoint',
      status: contextLoader,
      badges: ['ADK v2 Graph', 'Vertex Sessions'],
      description:
        'Parses research depth, focus areas, and amendment context; initializes session state and live progress tracking.',
      durationMs: null,
    },
    prelim_researcher: {
      id: 'prelim_researcher',
      label: 'Prelim Search Agent',
      role: 'Grounded LlmAgent',
      status: prelimResearcher,
      badges: ['gemini-helium', 'google_search'],
      description:
        'Executes fast exploratory web search to map core entities, current figures, and authoritative domains prior to planning.',
      durationMs: null,
    },
    memory_recaller: {
      id: 'memory_recaller',
      label: 'Memory Bank Recaller',
      role: 'Long-Term Memory Node',
      status: memoryRecaller,
      badges: ['Vertex Memory Bank', 'PreloadMemoryTool'],
      description:
        record.recalled_memories.length > 0
          ? `Recalled ${record.recalled_memories.length} long-term researcher preference${record.recalled_memories.length === 1 ? '' : 's'} to personalize structure and depth.`
          : 'Queries Vertex AI Memory Bank for prior researcher formatting and domain preferences.',
      durationMs: null,
    },
    planner: {
      id: 'planner',
      label: 'Planner / Orchestrator',
      role: 'Structured Orchestrator LlmAgent',
      status: planner,
      badges: ['gemini-helium', 'ResearchPlan Schema'],
      description:
        subtopics.length > 0
          ? `Decomposed the research topic into ${subtopics.length} non-overlapping parallel sub-agent workstreams.`
          : 'Synthesizes preliminary evidence and memory context into 3–5 parallel sub-topic tracks.',
      durationMs: getStageDuration(stages, 'planning'),
    },
    collect_findings: {
      id: 'collect_findings',
      label: 'Collect Findings (JoinNode)',
      role: 'ADK v2 Parallel Fan-In',
      status: collectFindings,
      badges: ['JoinNode', 'Citation Dedup'],
      description:
        'Aggregates all parallel sub-agent outputs, deduplicates grounded URLs, and assigns canonical [1]..[N] citation numbers.',
      sourcesCount: subtopics.reduce((acc, s) => acc + (s.sources_found || 0), 0),
      durationMs: getStageDuration(stages, 'researching'),
    },
    consolidator: {
      id: 'consolidator',
      label: 'Consolidator Agent',
      role: 'Infographic Synthesis LlmAgent',
      status: consolidator,
      badges: ['gemini-helium', 'InfographicReport'],
      description:
        'Synthesizes verified findings into executive takeaways, KPIs, quantitative Recharts specs, timeline, tables, and deep-dive sections.',
      durationMs: getStageDuration(stages, 'consolidating'),
    },
    reviewer: {
      id: 'reviewer',
      label: 'Holistic Reviewer',
      role: 'Quality Gate LlmAgent',
      status: reviewer,
      badges: [
        'gemini-helium',
        reviewIter > 0 ? `Pass ${reviewIter}` : 'ReviewDecision',
      ],
      description:
        'Evaluates factual grounding, quantitative chart coverage, citation density, and balance; routes to Refiner or approves for Publishing.',
      durationMs: getStageDuration(stages, 'reviewing'),
    },
    refiner: {
      id: 'refiner',
      label: 'Refiner (Targeted Search)',
      role: 'Conditional Revision Branch',
      status: refiner,
      badges: ['gemini-helium', 'google_search', 'Max 2 Loops'],
      description:
        'Runs targeted follow-up searches for gaps flagged by Holistic Reviewer and feeds new verified citations back into Consolidator.',
      durationMs: null,
    },
    publisher: {
      id: 'publisher',
      label: 'Publisher & PDF Generator',
      role: 'Editorial Publishing @node',
      status: publisher,
      badges: ['WeasyPrint PDF', 'GCS + Firestore', 'Memory Save'],
      description:
        'Renders inline SVG charts into an editorial PDF, uploads to Cloud Storage, versions Firestore state, and persists session memories.',
      durationMs: getStageDuration(stages, 'publishing'),
    },
  };

  subtopicNodes.forEach((sn) => {
    if (sn.isGhost) {
      descriptors[sn.nodeId] = {
        id: sn.nodeId,
        label: `Parallel Sub-Agent ${sn.index + 1}`,
        role: 'ParallelWorker Slot (Pending)',
        status: 'idle',
        badges: ['parallel_worker=True', 'google_search'],
        description:
          'Awaiting dynamic delegation from Planner / Orchestrator. Up to 5 sub-agents execute grounded searches concurrently.',
        isGhost: true,
      };
    } else if (sn.subtopic) {
      const sub = sn.subtopic;
      descriptors[sn.nodeId] = {
        id: sn.nodeId,
        label: sub.title,
        role: `Parallel Sub-Agent ${sn.index + 1} • ParallelWorker`,
        status: sn.status,
        badges: ['gemini-helium', 'google_search', 'RetryConfig(3)'],
        description:
          sub.summary ||
          (sn.status === 'completed'
            ? `Verified findings with ${sub.sources_found} grounded sources submitted to JoinNode.`
            : sn.status === 'running'
              ? 'Actively running grounded web searches and extracting structured quantitative data.'
              : 'Queued for parallel sub-agent execution.'),
        queries: sub.queries,
        sourcesCount: sub.sources_found,
        durationMs: sub.duration_ms,
      };
    }
  });

  const primaryActiveNodeId =
    activeIds[0] ||
    (isCompletedAll ? 'publisher' : subtopicNodes.find((s) => !s.isGhost)?.nodeId || 'planner');

  return {
    nodes,
    subtopicNodes,
    reviseActive,
    reviseTraversed,
    approveActive,
    approveCompleted,
    activeCount: activeIds.length,
    descriptors,
    primaryActiveNodeId,
  };
}

interface AgentDelegationGraphProps {
  graphState: DerivedGraphState;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string) => void;
  reviewIteration: number;
  recalledMemoryCount: number;
}

function getNodePalette(status: NodeVisualStatus, accent: 'blue' | 'violet' | 'amber' | 'teal' = 'blue') {
  if (status === 'running') {
    if (accent === 'amber') {
      return {
        fill: '#FFFBEB',
        stroke: '#D97706',
        ring: '#F59E0B',
        title: '#92400E',
        sub: '#B45309',
        dot: '#D97706',
        strokeWidth: 1.75,
      };
    }
    if (accent === 'violet') {
      return {
        fill: '#F5F3FF',
        stroke: '#7C3AED',
        ring: '#8B5CF6',
        title: '#4C1D95',
        sub: '#6D28D9',
        dot: '#7C3AED',
        strokeWidth: 1.75,
      };
    }
    return {
      fill: '#EFF6FF',
      stroke: '#2563EB',
      ring: '#3B82F6',
      title: '#1E3A8A',
      sub: '#1D4ED8',
      dot: '#2563EB',
      strokeWidth: 1.75,
    };
  }
  if (status === 'completed') {
    return {
      fill: '#FFFFFF',
      stroke: '#10B981',
      ring: 'transparent',
      title: '#0F172A',
      sub: '#047857',
      dot: '#10B981',
      strokeWidth: 1.4,
    };
  }
  if (status === 'failed') {
    return {
      fill: '#FFF1F2',
      stroke: '#E11D48',
      ring: 'transparent',
      title: '#881337',
      sub: '#BE123C',
      dot: '#E11D48',
      strokeWidth: 1.6,
    };
  }
  return {
    fill: '#F8FAFC',
    stroke: '#CBD5E1',
    ring: 'transparent',
    title: '#475569',
    sub: '#94A3B8',
    dot: '#CBD5E1',
    strokeWidth: 1.15,
  };
}

interface StandardNodeProps {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  title: string;
  subtitle: string;
  status: NodeVisualStatus;
  selected: boolean;
  onSelect: (id: string) => void;
  accent?: 'blue' | 'violet' | 'amber' | 'teal';
  badge?: string;
}

const StandardNode: React.FC<StandardNodeProps> = ({
  id,
  x,
  y,
  w,
  h,
  title,
  subtitle,
  status,
  selected,
  onSelect,
  accent = 'blue',
  badge,
}) => {
  const p = getNodePalette(status, accent);
  const isRunning = status === 'running';
  const isDone = status === 'completed';
  const isFailed = status === 'failed';

  return (
    <g
      onClick={() => onSelect(id)}
      role="button"
      tabIndex={0}
      aria-label={`${title}: ${status}`}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect(id);
        }
      }}
      className="cursor-pointer group focus:outline-none"
    >
      {isRunning && (
        <rect
          x={x - 2}
          y={y - 2}
          width={w + 4}
          height={h + 4}
          rx={13}
          fill="none"
          stroke={p.ring}
          className="animate-node-ring"
        />
      )}
      {selected && (
        <rect
          x={x - 3}
          y={y - 3}
          width={w + 6}
          height={h + 6}
          rx={13}
          fill="none"
          stroke="#1A73E8"
          strokeWidth={1.5}
          strokeDasharray="3 2"
          opacity={0.7}
        />
      )}

      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        rx={11}
        fill={p.fill}
        stroke={p.stroke}
        strokeWidth={p.strokeWidth}
        filter={isRunning || isDone ? 'url(#nodeShadow)' : undefined}
      />

      {/* Status Dot / Checkmark */}
      {isDone ? (
        <g transform={`translate(${x + 12}, ${y + h / 2 - 6.5})`}>
          <circle cx={6.5} cy={6.5} r={6.5} fill="#10B981" />
          <path
            d="M3.7 6.6 L5.6 8.5 L9.4 4.7"
            fill="none"
            stroke="#FFFFFF"
            strokeWidth={1.6}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </g>
      ) : isFailed ? (
        <g transform={`translate(${x + 12}, ${y + h / 2 - 6.5})`}>
          <circle cx={6.5} cy={6.5} r={6.5} fill="#E11D48" />
          <path
            d="M4.3 4.3 L8.7 8.7 M8.7 4.3 L4.3 8.7"
            stroke="#FFFFFF"
            strokeWidth={1.5}
            strokeLinecap="round"
          />
        </g>
      ) : (
        <circle
          cx={x + 18.5}
          cy={y + h / 2}
          r={4.2}
          fill={p.dot}
          opacity={isRunning ? 1 : 0.75}
        />
      )}

      {/* Title & Subtitle */}
      <text
        x={x + 32}
        y={y + (h > 42 ? 20 : 16)}
        fill={p.title}
        fontSize={11.5}
        fontWeight={700}
        fontFamily="Plus Jakarta Sans, Inter, sans-serif"
      >
        {title}
      </text>
      <text
        x={x + 32}
        y={y + (h > 42 ? 35 : 30)}
        fill={p.sub}
        fontSize={9.5}
        fontWeight={500}
        fontFamily="JetBrains Mono, monospace"
      >
        {subtitle}
      </text>

      {/* Optional compact right-side badge */}
      {badge &&
        (() => {
          const badgeW = Math.max(38, Math.round(badge.length * 5.6 + 12));
          return (
            <g transform={`translate(${x + w - badgeW - 7}, ${y + 7})`}>
              <rect
                width={badgeW}
                height={16}
                rx={8}
                fill={isRunning ? '#DBEAFE' : isDone ? '#D1FAE5' : '#F1F5F9'}
              />
              <text
                x={badgeW / 2}
                y={11}
                textAnchor="middle"
                fill={isRunning ? '#1D4ED8' : isDone ? '#047857' : '#64748B'}
                fontSize={8.5}
                fontWeight={700}
                fontFamily="JetBrains Mono, monospace"
              >
                {badge}
              </text>
            </g>
          );
        })()}
    </g>
  );
};

export const AgentDelegationGraph: React.FC<AgentDelegationGraphProps> = ({
  graphState,
  selectedNodeId,
  onSelectNode,
  reviewIteration,
  recalledMemoryCount,
}) => {
  const { nodes, subtopicNodes, reviseActive, reviseTraversed, approveActive, approveCompleted } =
    graphState;

  const subCount = subtopicNodes.length;
  const subGap = subCount >= 5 ? 7 : 10;
  const sideMargin = 14;
  const availWidth = 460 - sideMargin * 2;
  const subCardW = Math.min(134, Math.floor((availWidth - subGap * (subCount - 1)) / subCount));
  const totalSubRowW = subCardW * subCount + subGap * (subCount - 1);
  const subStartX = Math.round((460 - totalSubRowW) / 2);
  const subY = 262;
  const subH = 78;

  const subCenters = subtopicNodes.map((_, idx) => ({
    x: subStartX + idx * (subCardW + subGap),
    cx: subStartX + idx * (subCardW + subGap) + subCardW / 2,
  }));

  const anySubRunning = subtopicNodes.some((s) => s.status === 'running');
  const anySubDone = subtopicNodes.some((s) => s.status === 'completed');

  const edgeStroke = (active: boolean, completed: boolean, amber = false) => {
    if (active) return amber ? '#D97706' : '#2563EB';
    if (completed) return amber ? '#F59E0B' : '#10B981';
    return '#CBD5E1';
  };

  return (
    <div className="w-full select-none">
      <svg
        viewBox="0 0 460 582"
        className="w-full h-auto block"
        role="img"
        aria-label="Live ADK v2 Multi-Agent Delegation Graph"
      >
        <defs>
          <filter id="nodeShadow" x="-10%" y="-10%" width="120%" height="130%">
            <feDropShadow dx="0" dy="1.5" stdDeviation="2" floodColor="#0F172A" floodOpacity="0.06" />
          </filter>

          <marker
            id="arrow-idle"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="5.5"
            markerHeight="5.5"
            orient="auto-start-reverse"
          >
            <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="#CBD5E1" />
          </marker>
          <marker
            id="arrow-active"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="#2563EB" />
          </marker>
          <marker
            id="arrow-done"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="5.5"
            markerHeight="5.5"
            orient="auto-start-reverse"
          >
            <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="#10B981" />
          </marker>
          <marker
            id="arrow-amber"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="#D97706" />
          </marker>
        </defs>

        {/* Subtle Architectural Background Grid Dots */}
        <rect x="0" y="0" width="460" height="582" fill="#FFFFFF" />

        {/* === EDGES: Context Loader -> Prelim Search + Memory Bank === */}
        {(() => {
          const leftActive = nodes.prelim_researcher === 'running';
          const leftDone = nodes.prelim_researcher === 'completed';
          const rightActive = nodes.memory_recaller === 'running';
          const rightDone = nodes.memory_recaller === 'completed';
          return (
            <g fill="none">
              <path
                d="M 230 52 C 230 68, 115 62, 115 80"
                stroke={edgeStroke(leftActive, leftDone)}
                strokeWidth={leftActive ? 2 : 1.35}
                className={leftActive ? 'animate-dash-flow' : undefined}
                markerEnd={
                  leftActive ? 'url(#arrow-active)' : leftDone ? 'url(#arrow-done)' : 'url(#arrow-idle)'
                }
              />
              <path
                d="M 230 52 C 230 68, 345 62, 345 80"
                stroke={edgeStroke(rightActive, rightDone)}
                strokeWidth={rightActive ? 2 : 1.35}
                className={rightActive ? 'animate-dash-flow' : undefined}
                markerEnd={
                  rightActive ? 'url(#arrow-active)' : rightDone ? 'url(#arrow-done)' : 'url(#arrow-idle)'
                }
              />
            </g>
          );
        })()}

        {/* === EDGES: Prelim + Memory -> Join Dot -> Planner === */}
        {(() => {
          const toPlanActive = nodes.planner === 'running';
          const toPlanDone = nodes.planner === 'completed';
          return (
            <g fill="none">
              <path
                d="M 115 128 C 115 144, 210 144, 230 146"
                stroke={edgeStroke(toPlanActive, nodes.prelim_researcher === 'completed')}
                strokeWidth={toPlanActive ? 1.8 : 1.3}
                className={toPlanActive ? 'animate-dash-flow' : undefined}
              />
              <path
                d="M 345 128 C 345 144, 250 144, 230 146"
                stroke={edgeStroke(toPlanActive, nodes.memory_recaller === 'completed')}
                strokeWidth={toPlanActive ? 1.8 : 1.3}
                className={toPlanActive ? 'animate-dash-flow' : undefined}
              />
              <circle
                cx={230}
                cy={146}
                r={3.5}
                fill={toPlanActive ? '#2563EB' : toPlanDone ? '#10B981' : '#CBD5E1'}
              />
              <path
                d="M 230 149 L 230 162"
                stroke={edgeStroke(toPlanActive, toPlanDone)}
                strokeWidth={toPlanActive ? 2 : 1.35}
                markerEnd={
                  toPlanActive ? 'url(#arrow-active)' : toPlanDone ? 'url(#arrow-done)' : 'url(#arrow-idle)'
                }
              />
            </g>
          );
        })()}

        {/* === EDGES: Dynamic Delegation Fan-Out (Planner -> Sub-Topic Researchers) === */}
        <g fill="none">
          {subtopicNodes.map((sn, idx) => {
            const { cx } = subCenters[idx];
            const isAct = sn.status === 'running' || (nodes.planner === 'running' && !sn.isGhost);
            const isDone = sn.status === 'completed';
            return (
              <path
                key={`fanout-${sn.nodeId}`}
                d={`M 230 214 C 230 242, ${cx} 234, ${cx} ${subY - 2}`}
                stroke={edgeStroke(isAct, isDone)}
                strokeWidth={isAct ? 2 : 1.3}
                strokeDasharray={sn.isGhost ? '4 4' : undefined}
                className={isAct ? 'animate-dash-flow' : undefined}
                markerEnd={
                  isAct ? 'url(#arrow-active)' : isDone ? 'url(#arrow-done)' : 'url(#arrow-idle)'
                }
              />
            );
          })}
        </g>

        {/* Delegation Pill Label */}
        <g transform="translate(154, 229)">
          <rect
            width={152}
            height={17}
            rx={8.5}
            fill={anySubRunning ? '#EFF6FF' : anySubDone ? '#ECFDF5' : '#F8FAFC'}
            stroke={anySubRunning ? '#BFDBFE' : anySubDone ? '#A7F3D0' : '#E2E8F0'}
            strokeWidth={1}
          />
          <text
            x={76}
            y={11.5}
            textAnchor="middle"
            fill={anySubRunning ? '#1D4ED8' : anySubDone ? '#047857' : '#64748B'}
            fontSize={8.5}
            fontWeight={700}
            fontFamily="JetBrains Mono, monospace"
          >
            {subtopicNodes[0]?.isGhost
              ? 'PARALLEL DELEGATION'
              : `DELEGATE × ${subCount} SUB-AGENTS`}
          </text>
        </g>

        {/* === EDGES: Fan-In (Sub-Topic Researchers -> Collect Findings JoinNode) === */}
        <g fill="none">
          {subtopicNodes.map((sn, idx) => {
            const { cx } = subCenters[idx];
            const isAct = nodes.collect_findings === 'running' && sn.status === 'completed';
            const isDone =
              sn.status === 'completed' &&
              (nodes.collect_findings === 'completed' || nodes.collect_findings === 'running');
            return (
              <path
                key={`fanin-${sn.nodeId}`}
                d={`M ${cx} ${subY + subH} C ${cx} 358, 230 352, 230 370`}
                stroke={edgeStroke(isAct, isDone)}
                strokeWidth={isAct ? 2 : 1.25}
                strokeDasharray={sn.isGhost ? '4 4' : undefined}
                className={isAct ? 'animate-dash-flow' : undefined}
                markerEnd={
                  isAct ? 'url(#arrow-active)' : isDone ? 'url(#arrow-done)' : 'url(#arrow-idle)'
                }
              />
            );
          })}
        </g>

        {/* === EDGE: Collect Findings -> Consolidator === */}
        {(() => {
          const act = nodes.consolidator === 'running';
          const done = nodes.consolidator === 'completed';
          return (
            <path
              d="M 230 402 C 230 416, 115 412, 115 428"
              fill="none"
              stroke={edgeStroke(act, done)}
              strokeWidth={act ? 2 : 1.35}
              className={act ? 'animate-dash-flow' : undefined}
              markerEnd={act ? 'url(#arrow-active)' : done ? 'url(#arrow-done)' : 'url(#arrow-idle)'}
            />
          );
        })()}

        {/* === EDGE: Consolidator -> Holistic Reviewer === */}
        {(() => {
          const act = nodes.reviewer === 'running';
          const done = nodes.reviewer === 'completed';
          return (
            <path
              d="M 210 454 L 248 454"
              fill="none"
              stroke={edgeStroke(act, done)}
              strokeWidth={act ? 2 : 1.4}
              className={act ? 'animate-dash-flow' : undefined}
              markerEnd={act ? 'url(#arrow-active)' : done ? 'url(#arrow-done)' : 'url(#arrow-idle)'}
            />
          );
        })()}

        {/* === CONDITIONAL EDGE: Reviewer --(revise)--> Refiner --(loop)--> Consolidator === */}
        <g fill="none">
          <path
            d="M 302 478 C 302 510, 245 538, 212 540"
            stroke={edgeStroke(reviseActive, reviseTraversed, true)}
            strokeWidth={reviseActive ? 2.1 : 1.35}
            strokeDasharray={reviseActive ? undefined : '4 3'}
            className={reviseActive ? 'animate-dash-flow' : undefined}
            markerEnd={reviseActive || reviseTraversed ? 'url(#arrow-amber)' : 'url(#arrow-idle)'}
          />
          {/* Return edge: Refiner -> Consolidator */}
          <path
            d="M 115 516 L 115 480"
            stroke={edgeStroke(reviseActive, reviseTraversed, true)}
            strokeWidth={reviseActive ? 2.1 : 1.35}
            strokeDasharray={reviseActive ? undefined : '4 3'}
            className={reviseActive ? 'animate-dash-flow' : undefined}
            markerEnd={reviseActive || reviseTraversed ? 'url(#arrow-amber)' : 'url(#arrow-idle)'}
          />
        </g>

        {/* Revise Label Pill */}
        <g transform="translate(230, 495)">
          <rect
            width={48}
            height={16}
            rx={8}
            fill={reviseActive || reviseTraversed ? '#FEF3C7' : '#F8FAFC'}
            stroke={reviseActive || reviseTraversed ? '#FCD34D' : '#E2E8F0'}
            strokeWidth={1}
          />
          <text
            x={24}
            y={11}
            textAnchor="middle"
            fill={reviseActive || reviseTraversed ? '#B45309' : '#94A3B8'}
            fontSize={8.5}
            fontWeight={700}
            fontFamily="JetBrains Mono, monospace"
          >
            revise
          </text>
        </g>

        {/* === CONDITIONAL EDGE: Reviewer --(approve)--> Publisher === */}
        <path
          d="M 358 478 L 358 514"
          fill="none"
          stroke={edgeStroke(approveActive, approveCompleted)}
          strokeWidth={approveActive ? 2.1 : 1.4}
          className={approveActive ? 'animate-dash-flow' : undefined}
          markerEnd={
            approveActive ? 'url(#arrow-active)' : approveCompleted ? 'url(#arrow-done)' : 'url(#arrow-idle)'
          }
        />
        <g transform="translate(366, 489)">
          <rect
            width={52}
            height={16}
            rx={8}
            fill={approveActive ? '#EFF6FF' : approveCompleted ? '#ECFDF5' : '#F8FAFC'}
            stroke={approveActive ? '#BFDBFE' : approveCompleted ? '#A7F3D0' : '#E2E8F0'}
            strokeWidth={1}
          />
          <text
            x={26}
            y={11}
            textAnchor="middle"
            fill={approveActive ? '#1D4ED8' : approveCompleted ? '#047857' : '#94A3B8'}
            fontSize={8.5}
            fontWeight={700}
            fontFamily="JetBrains Mono, monospace"
          >
            approve
          </text>
        </g>

        {/* === NODES === */}
        {/* Tier 1: Context Loader */}
        <StandardNode
          id="context_loader"
          x={140}
          y={14}
          w={180}
          h={38}
          title="Context Loader"
          subtitle="Session & State"
          status={nodes.context_loader}
          selected={selectedNodeId === 'context_loader'}
          onSelect={onSelectNode}
        />

        {/* Tier 2: Prelim Search & Memory Bank */}
        <StandardNode
          id="prelim_researcher"
          x={20}
          y={82}
          w={190}
          h={46}
          title="Prelim Search"
          subtitle="google_search"
          status={nodes.prelim_researcher}
          selected={selectedNodeId === 'prelim_researcher'}
          onSelect={onSelectNode}
        />
        <StandardNode
          id="memory_recaller"
          x={250}
          y={82}
          w={190}
          h={46}
          title="Memory Bank"
          subtitle="PreloadMemoryTool"
          status={nodes.memory_recaller}
          selected={selectedNodeId === 'memory_recaller'}
          onSelect={onSelectNode}
          accent="violet"
          badge={recalledMemoryCount > 0 ? `${recalledMemoryCount} mem` : undefined}
        />

        {/* Tier 3: Planner / Orchestrator */}
        <StandardNode
          id="planner"
          x={95}
          y={164}
          w={270}
          h={50}
          title="Planner / Orchestrator"
          subtitle="ADK v2 • Gemini 4 Helium"
          status={nodes.planner}
          selected={selectedNodeId === 'planner'}
          onSelect={onSelectNode}
          badge={subtopicNodes[0]?.isGhost ? undefined : `${subCount} tracks`}
        />

        {/* Tier 4: Dynamic Parallel Sub-Topic Researcher Nodes */}
        {subtopicNodes.map((sn, idx) => {
          const { x } = subCenters[idx];
          const p = getNodePalette(sn.status);
          const isRunning = sn.status === 'running';
          const isDone = sn.status === 'completed';
          const isFailed = sn.status === 'failed';
          const isSelected = selectedNodeId === sn.nodeId;

          const maxChars = subCount >= 5 ? 11 : subCount === 4 ? 14 : 18;
          const rawLabel = sn.isGhost ? `Sub-Agent ${idx + 1}` : sn.subtopic?.title || `Sub-Agent ${idx + 1}`;
          const [line1, line2] = wrapTwoLines(rawLabel, maxChars);
          const srcCount = sn.subtopic?.sources_found ?? 0;

          return (
            <g
              key={sn.nodeId}
              onClick={() => onSelectNode(sn.nodeId)}
              role="button"
              tabIndex={0}
              aria-label={`Sub-agent ${idx + 1}: ${rawLabel}`}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSelectNode(sn.nodeId);
                }
              }}
              className="cursor-pointer focus:outline-none"
            >
              {isRunning && (
                <rect
                  x={x - 2}
                  y={subY - 2}
                  width={subCardW + 4}
                  height={subH + 4}
                  rx={12}
                  fill="none"
                  stroke="#3B82F6"
                  className="animate-node-ring"
                />
              )}
              {isSelected && (
                <rect
                  x={x - 3}
                  y={subY - 3}
                  width={subCardW + 6}
                  height={subH + 6}
                  rx={12}
                  fill="none"
                  stroke="#1A73E8"
                  strokeWidth={1.5}
                  strokeDasharray="3 2"
                  opacity={0.75}
                />
              )}

              <rect
                x={x}
                y={subY}
                width={subCardW}
                height={subH}
                rx={10}
                fill={sn.isGhost ? '#F8FAFC' : p.fill}
                stroke={sn.isGhost ? '#CBD5E1' : p.stroke}
                strokeWidth={sn.isGhost ? 1.15 : p.strokeWidth}
                strokeDasharray={sn.isGhost ? '4 3' : undefined}
                filter={isRunning || isDone ? 'url(#nodeShadow)' : undefined}
              />

              {/* Top Row inside Sub-Agent Card: Status icon + Index */}
              {isDone ? (
                <g transform={`translate(${x + 7}, ${subY + 8})`}>
                  <circle cx={5.5} cy={5.5} r={5.5} fill="#10B981" />
                  <path
                    d="M3.1 5.6 L4.8 7.3 L8.1 4.0"
                    fill="none"
                    stroke="#FFFFFF"
                    strokeWidth={1.4}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </g>
              ) : isFailed ? (
                <circle cx={x + 12.5} cy={subY + 13.5} r={5} fill="#E11D48" />
              ) : (
                <circle
                  cx={x + 12.5}
                  cy={subY + 13.5}
                  r={3.8}
                  fill={isRunning ? '#2563EB' : '#CBD5E1'}
                />
              )}

              <text
                x={x + 22}
                y={subY + 16.5}
                fill={isRunning ? '#1D4ED8' : isDone ? '#047857' : '#94A3B8'}
                fontSize={8.5}
                fontWeight={700}
                fontFamily="JetBrains Mono, monospace"
              >
                {`A${idx + 1}`}
              </text>

              {/* Wrapped 2-line Sub-Topic Title */}
              <text
                x={x + 8}
                y={subY + 34}
                fill={sn.isGhost ? '#94A3B8' : p.title}
                fontSize={subCount >= 5 ? 9.5 : 10.5}
                fontWeight={600}
                fontFamily="Inter, sans-serif"
              >
                {line1}
              </text>
              {line2 ? (
                <text
                  x={x + 8}
                  y={subY + 46}
                  fill={sn.isGhost ? '#94A3B8' : p.title}
                  fontSize={subCount >= 5 ? 9.5 : 10.5}
                  fontWeight={600}
                  fontFamily="Inter, sans-serif"
                >
                  {line2}
                </text>
              ) : null}

              {/* Bottom Pill: Grounded Sources / Status */}
              <g transform={`translate(${x + 7}, ${subY + subH - 21})`}>
                <rect
                  width={subCardW - 14}
                  height={15}
                  rx={7.5}
                  fill={
                    sn.isGhost
                      ? '#F1F5F9'
                      : isRunning
                        ? '#DBEAFE'
                        : isDone
                          ? '#D1FAE5'
                          : '#F1F5F9'
                  }
                />
                <text
                  x={(subCardW - 14) / 2}
                  y={10.5}
                  textAnchor="middle"
                  fill={
                    sn.isGhost
                      ? '#94A3B8'
                      : isRunning
                        ? '#1D4ED8'
                        : isDone
                          ? '#047857'
                          : '#64748B'
                  }
                  fontSize={8.2}
                  fontWeight={700}
                  fontFamily="JetBrains Mono, monospace"
                >
                  {sn.isGhost
                    ? 'waiting'
                    : srcCount > 0
                      ? `${srcCount} src`
                      : isRunning
                        ? 'searching'
                        : isDone
                          ? 'verified'
                          : 'queued'}
                </text>
              </g>
            </g>
          );
        })}

        {/* Tier 5: JoinNode • Collect Findings */}
        {(() => {
          const p = getNodePalette(nodes.collect_findings);
          const isRunning = nodes.collect_findings === 'running';
          const isDone = nodes.collect_findings === 'completed';
          const isSelected = selectedNodeId === 'collect_findings';
          return (
            <g
              onClick={() => onSelectNode('collect_findings')}
              role="button"
              tabIndex={0}
              aria-label="JoinNode: Collect Findings"
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSelectNode('collect_findings');
                }
              }}
              className="cursor-pointer focus:outline-none"
            >
              {isSelected && (
                <rect
                  x={127}
                  y={369}
                  width={206}
                  height={36}
                  rx={18}
                  fill="none"
                  stroke="#1A73E8"
                  strokeWidth={1.5}
                  strokeDasharray="3 2"
                />
              )}
              <rect
                x={130}
                y={372}
                width={200}
                height={30}
                rx={15}
                fill={p.fill}
                stroke={p.stroke}
                strokeWidth={p.strokeWidth}
              />
              <circle
                cx={146}
                cy={387}
                r={4}
                fill={isRunning ? '#2563EB' : isDone ? '#10B981' : '#CBD5E1'}
              />
              <text
                x={236}
                y={390.5}
                textAnchor="middle"
                fill={p.title}
                fontSize={10.5}
                fontWeight={700}
                fontFamily="JetBrains Mono, monospace"
              >
                JoinNode • Collect Findings
              </text>
            </g>
          );
        })()}

        {/* Tier 6: Consolidator & Holistic Reviewer */}
        <StandardNode
          id="consolidator"
          x={20}
          y={430}
          w={190}
          h={48}
          title="Consolidator"
          subtitle="Infographic Synthesis"
          status={nodes.consolidator}
          selected={selectedNodeId === 'consolidator'}
          onSelect={onSelectNode}
        />
        <StandardNode
          id="reviewer"
          x={250}
          y={430}
          w={190}
          h={48}
          title="Holistic Review"
          subtitle="Quality Gate"
          status={nodes.reviewer}
          selected={selectedNodeId === 'reviewer'}
          onSelect={onSelectNode}
          badge={reviewIteration > 0 ? `Pass ${reviewIteration}` : undefined}
        />

        {/* Tier 7: Refiner (Conditional Loop) & Publisher */}
        <StandardNode
          id="refiner"
          x={20}
          y={516}
          w={190}
          h={48}
          title="Refiner (Search)"
          subtitle="Targeted Follow-Up"
          status={nodes.refiner}
          selected={selectedNodeId === 'refiner'}
          onSelect={onSelectNode}
          accent="amber"
        />
        <StandardNode
          id="publisher"
          x={250}
          y={516}
          w={190}
          h={48}
          title="Publisher & PDF"
          subtitle="WeasyPrint • GCS"
          status={nodes.publisher}
          selected={selectedNodeId === 'publisher'}
          onSelect={onSelectNode}
        />
      </svg>
    </div>
  );
};
