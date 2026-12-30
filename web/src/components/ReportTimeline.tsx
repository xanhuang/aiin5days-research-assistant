import React, { useState } from 'react';
import { Calendar, Star } from 'lucide-react';
import type { TimelineEvent } from '@/types/research';
import { cn } from '@/utils/format';

interface ReportTimelineProps {
  events: TimelineEvent[];
  onCitationClick?: (id: number) => void;
}

export const ReportTimeline: React.FC<ReportTimelineProps> = ({ events, onCitationClick }) => {
  const [selectedIndex, setSelectedIndex] = useState<number>(0);

  if (!events || events.length === 0) return null;

  const selected = events[selectedIndex] ?? events[0];

  return (
    <section className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-6 sm:p-7">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-6">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-blue-50 text-[#1A73E8] border border-blue-200/70 flex items-center justify-center">
            <Calendar className="w-4 h-4" />
          </div>
          <div>
            <h2 className="font-display text-[17px] font-bold text-slate-900">
              Chronological Timeline
            </h2>
            <p className="text-[12.5px] text-slate-500">
              Select any milestone to inspect its significance and sources.
            </p>
          </div>
        </div>
        <span className="text-[12px] font-mono text-slate-500 bg-slate-100 px-2.5 py-1 rounded-full tabular-nums">
          {events.length} milestones
        </span>
      </div>

      {/* Horizontal Milestone Track (scrollable on compact screens) */}
      <div className="overflow-x-auto pb-3 -mx-1 px-1">
        <div className="relative flex items-start gap-3 min-w-max">
          {/* Connecting Line */}
          <div className="absolute left-6 right-6 top-[15px] h-[2px] bg-slate-200 pointer-events-none" />

          {events.map((ev, idx) => {
            const isSelected = idx === selectedIndex;
            const isHigh = ev.significance === 'high';
            return (
              <button
                key={`${ev.date}-${idx}`}
                type="button"
                onClick={() => setSelectedIndex(idx)}
                className={cn(
                  'relative flex flex-col items-start text-left w-[180px] p-3 rounded-xl border transition-all cursor-pointer shrink-0',
                  isSelected
                    ? 'bg-blue-50/70 border-[#1A73E8]/70 shadow-xs'
                    : 'bg-white border-slate-200/80 hover:border-slate-300 hover:bg-slate-50/70',
                )}
              >
                <div className="flex items-center justify-between w-full mb-2">
                  <span
                    className={cn(
                      'w-3.5 h-3.5 rounded-full border-2 relative z-10',
                      isSelected
                        ? 'bg-[#1A73E8] border-blue-200 ring-2 ring-[#1A73E8]/25'
                        : isHigh
                          ? 'bg-[#1A73E8] border-white ring-1 ring-blue-300'
                          : 'bg-slate-300 border-white ring-1 ring-slate-200',
                    )}
                  />
                  {isHigh && (
                    <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded bg-blue-100/80 text-[#1A73E8]">
                      <Star className="w-2.5 h-2.5 fill-current" />
                      Key
                    </span>
                  )}
                </div>

                <span className="font-mono text-[11.5px] font-semibold text-[#1A73E8]">
                  {ev.date}
                </span>
                <p className="text-[13px] font-semibold text-slate-900 mt-1 line-clamp-2 leading-snug">
                  {ev.title}
                </p>
              </button>
            );
          })}
        </div>
      </div>

      {/* Selected Milestone Focus Panel */}
      {selected && (
        <div className="mt-4 p-5 rounded-xl bg-slate-50/90 border border-slate-200/80 animate-fade-up">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
            <div className="flex items-center gap-2.5">
              <span className="px-2.5 py-0.5 rounded-md font-mono text-[12px] font-semibold bg-[#1A73E8] text-white">
                {selected.date}
              </span>
              {selected.significance === 'high' && (
                <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                  Pivotal Milestone
                </span>
              )}
            </div>

            {selected.citation_ids && selected.citation_ids.length > 0 && (
              <div className="flex items-center gap-1">
                <span className="text-[11px] text-slate-400 mr-1">Sources:</span>
                {selected.citation_ids.map((cid) => (
                  <button
                    key={cid}
                    type="button"
                    onClick={() => onCitationClick?.(cid)}
                    className="inline-flex items-center justify-center min-w-[1.25rem] h-5 px-1 text-[11px] font-semibold font-mono rounded bg-white text-[#1A73E8] border border-blue-200 hover:bg-[#1A73E8] hover:text-white transition-colors cursor-pointer"
                  >
                    {cid}
                  </button>
                ))}
              </div>
            )}
          </div>

          <h3 className="font-display text-[16px] font-bold text-slate-900 mt-1">
            {selected.title}
          </h3>
          <p className="text-[14.5px] text-slate-700 mt-1.5 leading-relaxed">
            {selected.description}
          </p>
        </div>
      )}
    </section>
  );
};
