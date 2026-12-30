import React, { useState } from 'react';
import {
  ArrowRight,
  Brain,
  Cpu,
  Globe,
  Layers,
  Loader2,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  UserCheck,
  X,
} from 'lucide-react';
import type { ResearchDepth } from '@/types/research';
import { cn } from '@/utils/format';

interface SearchHomeProps {
  onSubmitResearch: (
    topic: string,
    depth: ResearchDepth,
    focusAreas: string[],
    requirePlanApproval: boolean,
  ) => Promise<void>;
  submitting: boolean;
  error?: string | null;
}

const EXAMPLE_PROMPTS = [
  {
    category: 'Equity Analysis',
    topic: 'Fundamental analysis of Google (Alphabet Inc.)',
    accent: 'text-blue-700 bg-blue-50 border-blue-200/70',
  },
  {
    category: 'Historical Synthesis',
    topic: "Full historical report on the events that led to Singapore's independence",
    accent: 'text-teal-700 bg-teal-50 border-teal-200/70',
  },
  {
    category: 'Semiconductors',
    topic: 'Global semiconductor supply chain & AI accelerator competitive landscape',
    accent: 'text-violet-700 bg-violet-50 border-violet-200/70',
  },
  {
    category: 'Frontier Energy',
    topic: 'State of fusion energy commercialization in 2026',
    accent: 'text-amber-700 bg-amber-50 border-amber-200/70',
  },
];

export const SearchHome: React.FC<SearchHomeProps> = ({
  onSubmitResearch,
  submitting,
  error,
}) => {
  const [topic, setTopic] = useState('');
  const [depth, setDepth] = useState<ResearchDepth>('comprehensive');
  const [requirePlanApproval, setRequirePlanApproval] = useState<boolean>(true);
  const [focused, setFocused] = useState(false);
  const [showFocusInput, setShowFocusInput] = useState(false);
  const [focusDraft, setFocusDraft] = useState('');
  const [focusAreas, setFocusAreas] = useState<string[]>([]);

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const cleaned = topic.trim();
    if (!cleaned || submitting) return;
    await onSubmitResearch(cleaned, depth, focusAreas, requirePlanApproval);
  };

  const handleAddFocusArea = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault();
      const val = focusDraft.trim().replace(/,$/, '');
      if (val && !focusAreas.includes(val) && focusAreas.length < 5) {
        setFocusAreas((prev) => [...prev, val]);
      }
      setFocusDraft('');
    }
  };

  const handleExampleClick = (exampleTopic: string) => {
    setTopic(exampleTopic);
    void onSubmitResearch(exampleTopic, depth, focusAreas, requirePlanApproval);
  };

  return (
    <div className="min-h-[calc(100vh-60px)] flex flex-col justify-center px-5 sm:px-8 py-12 lg:py-16">
      <div className="w-full max-w-[780px] mx-auto animate-fade-up">
        {/* Refined Hero Headline */}
        <div className="text-center mb-9">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-white border border-slate-200/90 shadow-2xs mb-5">
            <span className="w-2 h-2 rounded-full bg-[#1A73E8]" />
            <span className="text-[12px] font-medium text-slate-600">
              Multi-Agent Deep Research &amp; Visual Synthesis
            </span>
          </div>

          <h1 className="font-display text-3xl sm:text-[42px] font-bold tracking-tight text-slate-900 leading-[1.15]">
            What would you like to{' '}
            <span className="text-[#1A73E8]">research deeply</span>?
          </h1>
          <p className="mt-3.5 text-[15.5px] sm:text-[16.5px] text-slate-500 max-w-[580px] mx-auto leading-relaxed">
            Autonomous parallel sub-agents gather grounded evidence, verify citations, and publish
            interactive infographic reports with downloadable PDF editions.
          </p>
        </div>

        {/* Google-like Minimal Search Box */}
        <form onSubmit={handleSubmit} className="space-y-4">
          <div
            className={cn(
              'bg-white rounded-2xl border transition-all duration-200',
              focused
                ? 'border-[#1A73E8]/80 shadow-search-focus'
                : 'border-slate-200/90 shadow-search hover:border-slate-300',
            )}
          >
            <div className="flex items-start gap-3 px-4 sm:px-5 pt-4 pb-3">
              <Search
                className={cn(
                  'w-5 h-5 mt-1 shrink-0 transition-colors',
                  focused ? 'text-[#1A73E8]' : 'text-slate-400',
                )}
              />
              <textarea
                rows={2}
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                onFocus={() => setFocused(true)}
                onBlur={() => setFocused(false)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    void handleSubmit();
                  }
                }}
                placeholder="Ask for a fundamental company analysis, historical deep dive, market study, or technical survey..."
                className="w-full resize-none bg-transparent text-[16px] text-slate-900 placeholder:text-slate-400 focus:outline-none leading-relaxed"
                disabled={submitting}
              />
            </div>

            {/* Optional Focus Areas Chips */}
            {(showFocusInput || focusAreas.length > 0) && (
              <div className="px-5 pb-3 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2.5">
                <span className="text-[11.5px] font-medium text-slate-400 mr-1">Focus areas:</span>
                {focusAreas.map((area) => (
                  <span
                    key={area}
                    className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[12px] font-medium bg-blue-50 text-[#1A73E8] border border-blue-200/70"
                  >
                    {area}
                    <button
                      type="button"
                      onClick={() => setFocusAreas((prev) => prev.filter((a) => a !== area))}
                      className="hover:text-blue-900 cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
                {focusAreas.length < 5 && (
                  <input
                    type="text"
                    value={focusDraft}
                    onChange={(e) => setFocusDraft(e.target.value)}
                    onKeyDown={handleAddFocusArea}
                    placeholder="Type angle & press Enter (e.g. Valuation, Risks)..."
                    className="text-[12.5px] text-slate-700 placeholder:text-slate-400 bg-transparent focus:outline-none min-w-[220px] flex-1"
                  />
                )}
              </div>
            )}

            {/* Bottom Controls Bar */}
            <div className="px-4 sm:px-5 py-3 border-t border-slate-100 bg-slate-50/50 rounded-b-2xl flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 flex-wrap">
                {/* Depth Segmented Toggle */}
                <div className="inline-flex items-center p-0.5 rounded-lg bg-slate-200/60 border border-slate-200/80">
                  <button
                    type="button"
                    onClick={() => setDepth('standard')}
                    className={cn(
                      'px-3 py-1 rounded-md text-[12.5px] font-medium transition-all cursor-pointer',
                      depth === 'standard'
                        ? 'bg-white text-slate-900 shadow-2xs'
                        : 'text-slate-600 hover:text-slate-900',
                    )}
                  >
                    Standard
                  </button>
                  <button
                    type="button"
                    onClick={() => setDepth('comprehensive')}
                    className={cn(
                      'px-3 py-1 rounded-md text-[12.5px] font-medium transition-all cursor-pointer',
                      depth === 'comprehensive'
                        ? 'bg-white text-[#1A73E8] shadow-2xs'
                        : 'text-slate-600 hover:text-slate-900',
                    )}
                  >
                    Comprehensive
                  </button>
                </div>

                {/* Plan Approval HITL Toggle */}
                <button
                  type="button"
                  role="switch"
                  aria-checked={requirePlanApproval}
                  onClick={() => setRequirePlanApproval((v) => !v)}
                  title="Pause after planning so you can review, edit, or approve sub-agent research tracks before execution"
                  className={cn(
                    'inline-flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[12px] font-medium border transition-colors cursor-pointer',
                    requirePlanApproval
                      ? 'bg-indigo-50/90 text-indigo-700 border-indigo-200/90 hover:bg-indigo-50'
                      : 'bg-white text-slate-600 border-slate-200 hover:text-slate-900 hover:bg-slate-50',
                  )}
                >
                  <UserCheck className="w-3.5 h-3.5 shrink-0" />
                  <span>Review Plan</span>
                  <span
                    className={cn(
                      'inline-flex items-center px-1.5 py-0.2 rounded text-[10px] font-mono font-bold uppercase',
                      requirePlanApproval
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-200/80 text-slate-500',
                    )}
                  >
                    {requirePlanApproval ? 'On' : 'Off'}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setShowFocusInput((v) => !v)}
                  className={cn(
                    'inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[12px] font-medium border transition-colors cursor-pointer',
                    showFocusInput || focusAreas.length > 0
                      ? 'bg-blue-50 text-[#1A73E8] border-blue-200/80'
                      : 'bg-white text-slate-600 border-slate-200 hover:text-slate-900 hover:bg-slate-50',
                  )}
                >
                  <SlidersHorizontal className="w-3.5 h-3.5" />
                  <span>Focus Angles</span>
                </button>
              </div>

              <button
                type="submit"
                disabled={!topic.trim() || submitting}
                className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-[#1A73E8] hover:bg-[#1557B0] text-white text-[13.5px] font-medium shadow-xs disabled:opacity-45 disabled:cursor-not-allowed transition-all cursor-pointer"
              >
                {submitting ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    <span>Starting Research...</span>
                  </>
                ) : (
                  <>
                    <span>Start Deep Research</span>
                    <ArrowRight className="w-4 h-4" />
                  </>
                )}
              </button>
            </div>
          </div>

          {error && (
            <div className="px-4 py-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-[13px] flex items-center justify-between">
              <span>{error}</span>
            </div>
          )}
        </form>

        {/* Curated One-Click Example Chips */}
        <div className="mt-9">
          <p className="text-[11.5px] font-semibold uppercase tracking-wider text-slate-400 text-center mb-3.5">
            Curated Research Prompts
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {EXAMPLE_PROMPTS.map((item) => (
              <button
                key={item.topic}
                type="button"
                disabled={submitting}
                onClick={() => handleExampleClick(item.topic)}
                className="group text-left p-4 rounded-xl bg-white border border-slate-200/90 hover:border-[#1A73E8]/50 hover:shadow-editorial transition-all cursor-pointer disabled:opacity-50"
              >
                <div className="flex items-center justify-between gap-2 mb-2">
                  <span
                    className={cn(
                      'inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full border',
                      item.accent,
                    )}
                  >
                    {item.category}
                  </span>
                  <ArrowRight className="w-3.5 h-3.5 text-slate-300 group-hover:text-[#1A73E8] group-hover:translate-x-0.5 transition-all" />
                </div>
                <p className="text-[13.5px] font-medium text-slate-800 group-hover:text-slate-950 leading-snug">
                  {item.topic}
                </p>
              </button>
            ))}
          </div>
        </div>

        {/* Subtle Architecture Badge Strip */}
        <div className="mt-11 pt-6 border-t border-slate-200/80 flex flex-wrap items-center justify-center gap-x-6 gap-y-2.5 text-[12px] text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <Layers className="w-3.5 h-3.5 text-[#1A73E8]" />
            ADK v2 Multi-Agent
          </span>
          <span className="text-slate-300 hidden sm:inline">•</span>
          <span className="inline-flex items-center gap-1.5">
            <Cpu className="w-3.5 h-3.5 text-violet-600" />
            Gemini 4 Helium
          </span>
          <span className="text-slate-300 hidden sm:inline">•</span>
          <span className="inline-flex items-center gap-1.5">
            <Globe className="w-3.5 h-3.5 text-teal-600" />
            Vertex AI Search Grounding
          </span>
          <span className="text-slate-300 hidden sm:inline">•</span>
          <span className="inline-flex items-center gap-1.5">
            <Brain className="w-3.5 h-3.5 text-amber-600" />
            Memory Bank
          </span>
          <span className="text-slate-300 hidden sm:inline">•</span>
          <span className="inline-flex items-center gap-1.5">
            <UserCheck className="w-3.5 h-3.5 text-indigo-600" />
            HITL Plan Gate
          </span>
          <span className="text-slate-300 hidden sm:inline">•</span>
          <span className="inline-flex items-center gap-1.5">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
            Cloud DLP PII Guard
          </span>
        </div>
      </div>
    </div>
  );
};
