import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  BarChart3,
  Loader2,
  MessageSquarePlus,
  Plus,
  Sparkles,
  Trash2,
  UserCheck,
  X,
} from 'lucide-react';
import type {
  ApprovePlanRequest,
  PendingPlanSubtopic,
  ResearchReportRecord,
} from '@/types/research';
import { cn } from '@/utils/format';

interface PlanApprovalCardProps {
  record: ResearchReportRecord;
  submitting: boolean;
  onApprovePlan: (payload: ApprovePlanRequest) => Promise<void>;
}

const VISUAL_TYPE_LABELS: Record<string, string> = {
  bar: 'Bar Chart',
  line: 'Line Chart',
  area: 'Area Chart',
  pie: 'Pie Chart',
  composed: 'Composed Chart',
  timeline: 'Timeline',
  table: 'Comparison Table',
};

function buildInitialSubtopics(record: ResearchReportRecord): PendingPlanSubtopic[] {
  if (record.pending_plan?.subtopics && record.pending_plan.subtopics.length > 0) {
    return record.pending_plan.subtopics.map((s, idx) => ({
      id: s.id || `sub_${idx + 1}`,
      title: s.title,
      research_questions:
        s.research_questions && s.research_questions.length > 0
          ? [...s.research_questions]
          : ['Gather verified quantitative evidence and primary sources'],
      suggested_visual_type: s.suggested_visual_type || 'bar',
      key_metrics_to_find: s.key_metrics_to_find ? [...s.key_metrics_to_find] : [],
    }));
  }

  if (record.subtopics && record.subtopics.length > 0) {
    return record.subtopics.map((s, idx) => ({
      id: s.id || `sub_${idx + 1}`,
      title: s.title,
      research_questions:
        s.queries && s.queries.length > 0
          ? [...s.queries]
          : [`Investigate ${s.title} with grounded web evidence`],
      suggested_visual_type: 'bar',
      key_metrics_to_find: [],
    }));
  }

  return [
    {
      id: 'sub_1',
      title: 'Core Fundamentals & Quantitative Trends',
      research_questions: ['What are the latest verified headline metrics and growth trends?'],
      suggested_visual_type: 'bar',
      key_metrics_to_find: [],
    },
  ];
}

export const PlanApprovalCard: React.FC<PlanApprovalCardProps> = ({
  record,
  submitting,
  onApprovePlan,
}) => {
  const [subtopics, setSubtopics] = useState<PendingPlanSubtopic[]>(() =>
    buildInitialSubtopics(record),
  );
  const [notes, setNotes] = useState('');
  const [actionInFlight, setActionInFlight] = useState<'approve' | 'cancel' | null>(null);
  const [initialSignature, setInitialSignature] = useState<string>('');
  const hydratedKeyRef = useRef<string>('');

  const planHydrationKey = `${record.report_id}:${record.hitl_interrupt_id ?? ''}:${
    record.pending_plan?.subtopics?.length ?? 0
  }`;

  useEffect(() => {
    if (hydratedKeyRef.current === planHydrationKey) return;
    hydratedKeyRef.current = planHydrationKey;
    const initial = buildInitialSubtopics(record);
    setSubtopics(initial);
    setInitialSignature(JSON.stringify(initial));
    setNotes('');
  }, [planHydrationKey, record]);

  const isEdited = useMemo(
    () => Boolean(initialSignature) && JSON.stringify(subtopics) !== initialSignature,
    [subtopics, initialSignature],
  );

  const handleTitleChange = (idx: number, value: string) => {
    setSubtopics((prev) => prev.map((s, i) => (i === idx ? { ...s, title: value } : s)));
  };

  const handleQuestionChange = (subIdx: number, qIdx: number, value: string) => {
    setSubtopics((prev) =>
      prev.map((s, i) =>
        i === subIdx
          ? {
              ...s,
              research_questions: s.research_questions.map((q, qi) => (qi === qIdx ? value : q)),
            }
          : s,
      ),
    );
  };

  const handleAddQuestion = (subIdx: number) => {
    setSubtopics((prev) =>
      prev.map((s, i) =>
        i === subIdx && s.research_questions.length < 4
          ? { ...s, research_questions: [...s.research_questions, ''] }
          : s,
      ),
    );
  };

  const handleRemoveQuestion = (subIdx: number, qIdx: number) => {
    setSubtopics((prev) =>
      prev.map((s, i) =>
        i === subIdx && s.research_questions.length > 1
          ? {
              ...s,
              research_questions: s.research_questions.filter((_, qi) => qi !== qIdx),
            }
          : s,
      ),
    );
  };

  const handleRemoveSubtopic = (idx: number) => {
    if (subtopics.length <= 1) return;
    setSubtopics((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleAddSubtopic = () => {
    if (subtopics.length >= 5) return;
    const nextNum = subtopics.length + 1;
    setSubtopics((prev) => [
      ...prev,
      {
        id: `sub_custom_${Date.now().toString(36).slice(-4)}`,
        title: `Additional Research Track ${nextNum}`,
        research_questions: ['What verified data points and comparisons clarify this angle?'],
        suggested_visual_type: 'table',
        key_metrics_to_find: [],
      },
    ]);
  };

  const handleApprove = async () => {
    if (submitting) return;
    const cleanedSubtopics = subtopics
      .map((s, idx) => ({
        ...s,
        id: s.id || `sub_${idx + 1}`,
        title: s.title.trim() || `Research Track ${idx + 1}`,
        research_questions: s.research_questions.map((q) => q.trim()).filter(Boolean),
      }))
      .filter((s) => Boolean(s.title));

    setActionInFlight('approve');
    try {
      await onApprovePlan({
        approved: true,
        subtopics: cleanedSubtopics,
        notes: notes.trim() || undefined,
      });
    } finally {
      setActionInFlight(null);
    }
  };

  const handleCancel = async () => {
    if (submitting) return;
    setActionInFlight('cancel');
    try {
      await onApprovePlan({
        approved: false,
        notes: notes.trim() || 'Cancelled by user at plan review gate',
      });
    } finally {
      setActionInFlight(null);
    }
  };

  const researchAngle = record.pending_plan?.research_angle;
  const titleIdea = record.pending_plan?.title_idea;

  return (
    <section
      aria-label="Human-in-the-Loop Research Plan Confirmation"
      className="bg-white rounded-2xl border-2 border-indigo-200/90 shadow-editorial overflow-hidden animate-fade-up"
    >
      {/* Editorial HITL Banner */}
      <div className="px-5 sm:px-6 py-4 bg-gradient-to-r from-indigo-50/90 via-blue-50/55 to-amber-50/55 border-b border-indigo-100/90">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
          <div className="flex items-center flex-wrap gap-2">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase tracking-wider bg-indigo-600 text-white shadow-2xs">
              <UserCheck className="w-3 h-3" />
              Human-in-the-Loop Gate
            </span>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-100/90 text-amber-900 border border-amber-200/90">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
              Paused for Plan Confirmation
            </span>
          </div>

          {record.hitl_interrupt_id && (
            <span className="text-[10.5px] font-mono text-indigo-700/80 bg-white/80 px-2 py-0.5 rounded border border-indigo-200/70">
              {record.hitl_interrupt_id}
            </span>
          )}
        </div>

        <h2 className="font-display text-[17px] sm:text-[18.5px] font-bold text-slate-950 leading-snug">
          Review &amp; Confirm Research Plan
        </h2>
        <p className="text-[13px] text-slate-600 mt-1 leading-relaxed">
          {researchAngle ||
            'The Planner decomposed your topic into parallel sub-agent tracks. Edit, add, or remove tracks below before dispatching grounded web searches.'}
        </p>

        {titleIdea && titleIdea !== record.topic && (
          <div className="mt-2.5 inline-flex items-center gap-1.5 text-[12px] text-indigo-800 bg-white/85 px-2.5 py-1 rounded-lg border border-indigo-200/70">
            <Sparkles className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
            <span className="font-medium">Proposed Report Title:</span>
            <span className="font-semibold text-slate-900">{titleIdea}</span>
          </div>
        )}
      </div>

      {/* Editable Planned Sub-Topics */}
      <div className="p-5 sm:p-6 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <p className="text-[12px] font-semibold uppercase tracking-wider text-slate-500">
            Parallel Sub-Agent Tracks ({subtopics.length}/5)
          </p>
          {isEdited && (
            <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-blue-50 text-[#1A73E8] border border-blue-200/80">
              Plan Customized
            </span>
          )}
        </div>

        <div className="space-y-3">
          {subtopics.map((sub, idx) => (
            <div
              key={sub.id}
              className="rounded-xl border border-slate-200/90 bg-slate-50/55 hover:border-indigo-200/90 transition-colors p-3.5 space-y-2.5"
            >
              {/* Track Title Row */}
              <div className="flex items-center gap-2.5">
                <span className="w-6 h-6 rounded-lg bg-indigo-50 text-indigo-700 border border-indigo-200/80 font-mono text-[10.5px] font-bold flex items-center justify-center shrink-0">
                  A{idx + 1}
                </span>

                <input
                  type="text"
                  value={sub.title}
                  onChange={(e) => handleTitleChange(idx, e.target.value)}
                  disabled={submitting}
                  aria-label={`Sub-topic ${idx + 1} title`}
                  className="flex-1 min-w-0 bg-white px-2.5 py-1.5 rounded-lg border border-slate-200/90 text-[13.5px] font-semibold text-slate-900 focus:outline-none focus:border-[#1A73E8] focus:ring-2 focus:ring-blue-100"
                />

                {sub.suggested_visual_type && (
                  <span className="hidden sm:inline-flex items-center gap-1 px-2 py-1 rounded-md bg-white border border-slate-200/80 text-[11px] font-medium text-slate-600 shrink-0">
                    <BarChart3 className="w-3 h-3 text-teal-600" />
                    {VISUAL_TYPE_LABELS[sub.suggested_visual_type] || sub.suggested_visual_type}
                  </span>
                )}

                <button
                  type="button"
                  onClick={() => handleRemoveSubtopic(idx)}
                  disabled={subtopics.length <= 1 || submitting}
                  title="Remove sub-topic track"
                  className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-400 transition-colors cursor-pointer shrink-0"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>

              {/* Editable Research Questions */}
              <div className="pl-8 space-y-1.5">
                {sub.research_questions.map((q, qIdx) => (
                  <div key={`${sub.id}-q-${qIdx}`} className="flex items-center gap-1.5">
                    <span className="text-[11px] font-mono text-slate-400 shrink-0">•</span>
                    <input
                      type="text"
                      value={q}
                      onChange={(e) => handleQuestionChange(idx, qIdx, e.target.value)}
                      disabled={submitting}
                      placeholder="Enter research question..."
                      className="flex-1 min-w-0 bg-white/90 px-2.5 py-1 rounded-md border border-slate-200/80 text-[12.5px] text-slate-700 placeholder:text-slate-400 focus:outline-none focus:border-[#1A73E8] focus:bg-white"
                    />
                    {sub.research_questions.length > 1 && (
                      <button
                        type="button"
                        onClick={() => handleRemoveQuestion(idx, qIdx)}
                        disabled={submitting}
                        title="Remove question"
                        className="p-1 rounded text-slate-300 hover:text-slate-600 cursor-pointer shrink-0"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    )}
                  </div>
                ))}

                {sub.research_questions.length < 4 && (
                  <button
                    type="button"
                    onClick={() => handleAddQuestion(idx)}
                    disabled={submitting}
                    className="inline-flex items-center gap-1 text-[11.5px] font-medium text-[#1A73E8] hover:text-[#1557B0] pt-0.5 cursor-pointer"
                  >
                    <Plus className="w-3 h-3" />
                    Add question
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>

        {/* Add Track Button */}
        {subtopics.length < 5 && (
          <button
            type="button"
            onClick={handleAddSubtopic}
            disabled={submitting}
            className="w-full py-2 px-3 rounded-xl border border-dashed border-slate-300 hover:border-[#1A73E8] hover:bg-blue-50/40 text-[12.5px] font-medium text-slate-600 hover:text-[#1A73E8] inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            Add Sub-Topic Track
          </button>
        )}

        {/* Optional Steering Notes */}
        <div className="pt-2 border-t border-slate-100">
          <label
            htmlFor="hitl-steering-notes"
            className="flex items-center gap-1.5 text-[12px] font-semibold text-slate-700 mb-1.5"
          >
            <MessageSquarePlus className="w-3.5 h-3.5 text-indigo-600" />
            <span>Optional Steering Notes for Sub-Agents</span>
          </label>
          <input
            id="hitl-steering-notes"
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            disabled={submitting}
            placeholder="e.g. Prioritize 2025–2026 primary filings, emphasize risk sensitivity, keep tone concise..."
            className="w-full px-3 py-2 rounded-xl bg-slate-50 border border-slate-200/90 text-[13px] text-slate-800 placeholder:text-slate-400 focus:outline-none focus:bg-white focus:border-[#1A73E8] focus:ring-2 focus:ring-blue-100"
          />
        </div>

        {/* Approve / Cancel Actions */}
        <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => void handleCancel()}
            disabled={submitting}
            className={cn(
              'inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-[13px] font-medium border border-slate-200 text-slate-600 hover:text-rose-700 hover:border-rose-200 hover:bg-rose-50/60 transition-colors cursor-pointer disabled:opacity-50',
            )}
          >
            {actionInFlight === 'cancel' ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <X className="w-3.5 h-3.5" />
            )}
            <span>Cancel</span>
          </button>

          <button
            type="button"
            onClick={() => void handleApprove()}
            disabled={submitting || subtopics.length === 0}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#1A73E8] hover:bg-[#1557B0] text-white text-[13.5px] font-semibold shadow-xs transition-colors cursor-pointer disabled:opacity-50"
          >
            {actionInFlight === 'approve' ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Resuming Workflow...</span>
              </>
            ) : (
              <>
                <span>Approve &amp; Launch Sub-Agents</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </div>
      </div>
    </section>
  );
};
