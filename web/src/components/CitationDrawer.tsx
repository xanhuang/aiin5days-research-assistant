import React, { useEffect, useRef } from 'react';
import { BookOpen, ExternalLink, Globe, X } from 'lucide-react';
import type { SourceCitation } from '@/types/research';
import { cn, extractDomain, formatDateReadable } from '@/utils/format';

interface CitationDrawerProps {
  open: boolean;
  onClose: () => void;
  sources: SourceCitation[];
  highlightedId: number | null;
}

export const CitationDrawer: React.FC<CitationDrawerProps> = ({
  open,
  onClose,
  sources,
  highlightedId,
}) => {
  const itemRefs = useRef<Record<number, HTMLDivElement | null>>({});

  useEffect(() => {
    if (!open || highlightedId === null) return;
    const timer = window.setTimeout(() => {
      const el = itemRefs.current[highlightedId];
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 120);
    return () => window.clearTimeout(timer);
  }, [open, highlightedId]);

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
        aria-label="Citations and Sources"
        className="relative z-10 w-full max-w-[460px] h-full bg-white border-l border-slate-200 shadow-2xl flex flex-col animate-slide-in-right"
      >
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-blue-50 text-[#1A73E8] flex items-center justify-center">
              <BookOpen className="w-4 h-4" />
            </div>
            <div>
              <h2 className="font-display text-[15.5px] font-bold text-slate-900">
                Verified Sources
              </h2>
              <p className="text-[12px] text-slate-500 tabular-nums">
                {sources.length} grounded {sources.length === 1 ? 'citation' : 'citations'}
              </p>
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

        <div className="flex-1 overflow-y-auto p-5 space-y-3 bg-slate-50/50">
          {sources.length === 0 ? (
            <div className="text-center py-12">
              <Globe className="w-8 h-8 text-slate-300 mx-auto mb-2" />
              <p className="text-[13.5px] text-slate-500">No source citations attached to this report.</p>
            </div>
          ) : (
            sources.map((src) => {
              const isHighlighted = highlightedId === src.id;
              const domain = extractDomain(src.url, src.domain);

              return (
                <div
                  key={src.id}
                  ref={(el) => {
                    itemRefs.current[src.id] = el;
                  }}
                  className={cn(
                    'rounded-xl p-4 border transition-all bg-white',
                    isHighlighted
                      ? 'border-[#1A73E8] ring-2 ring-blue-100 shadow-sm'
                      : 'border-slate-200/80 hover:border-slate-300',
                  )}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className={cn(
                          'inline-flex items-center justify-center min-w-[1.5rem] h-6 px-1.5 rounded-md font-mono text-[11.5px] font-bold shrink-0',
                          isHighlighted
                            ? 'bg-[#1A73E8] text-white'
                            : 'bg-blue-50 text-[#1A73E8] border border-blue-200/70',
                        )}
                      >
                        [{src.id}]
                      </span>
                      <span className="inline-flex items-center gap-1 text-[11.5px] font-medium text-slate-500 truncate">
                        <Globe className="w-3 h-3 text-slate-400 shrink-0" />
                        <span className="truncate">{domain}</span>
                      </span>
                    </div>

                    {src.url && (
                      <a
                        href={src.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[12px] font-medium text-[#1A73E8] hover:text-[#1557B0] shrink-0"
                      >
                        <span>Open</span>
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </div>

                  <h3 className="text-[14px] font-semibold text-slate-900 mt-2.5 leading-snug">
                    {src.title}
                  </h3>

                  {src.snippet && (
                    <p className="text-[13px] text-slate-600 mt-1.5 leading-relaxed">
                      {src.snippet}
                    </p>
                  )}

                  <div className="mt-3 pt-2.5 border-t border-slate-100 flex items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span className="font-mono truncate max-w-[260px]">{src.url || domain}</span>
                    {src.accessed_at && (
                      <span className="shrink-0">Accessed {formatDateReadable(src.accessed_at)}</span>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
};
