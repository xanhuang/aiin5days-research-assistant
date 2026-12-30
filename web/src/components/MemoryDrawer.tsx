import React, { useEffect, useMemo, useState } from 'react';
import { Brain, RefreshCw, Search, ShieldCheck, Sparkles, Tag, X } from 'lucide-react';
import type { MemoryResponse } from '@/types/research';
import { formatRelativeTime } from '@/utils/format';

interface MemoryDrawerProps {
  open: boolean;
  onClose: () => void;
  memoryData: MemoryResponse | null;
  loading: boolean;
  onRefresh: () => void;
  profileLabel: string;
  dlpEnabled?: boolean;
}

export const MemoryDrawer: React.FC<MemoryDrawerProps> = ({
  open,
  onClose,
  memoryData,
  loading,
  onRefresh,
  profileLabel,
  dlpEnabled,
}) => {
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const memories = memoryData?.memories ?? [];

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return memories;
    return memories.filter(
      (m) =>
        m.fact.toLowerCase().includes(q) ||
        (m.topic || '').toLowerCase().includes(q),
    );
  }, [memories, query]);

  if (!open) return null;

  const isVertex = memoryData?.source === 'vertex_memory_bank';

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div
        className="fixed inset-0 bg-slate-900/25 backdrop-blur-[1px]"
        onClick={onClose}
      />

      <aside
        role="dialog"
        aria-label="Long-Term Memory Bank"
        className="relative z-10 w-full max-w-[460px] h-full bg-white border-l border-slate-200 shadow-2xl flex flex-col animate-slide-in-right"
      >
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-violet-50 text-violet-700 border border-violet-200/70 flex items-center justify-center shrink-0">
              <Brain className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h2 className="font-display text-[15.5px] font-bold text-slate-900 truncate">
                Memory Bank
              </h2>
              <p className="text-[12px] text-slate-500 truncate">
                Profile: <span className="font-medium text-slate-700">{profileLabel}</span>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              title="Refresh memories"
              className="p-2 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer disabled:opacity-40"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-2 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Source Info & Search */}
        <div className="px-5 py-3.5 border-b border-slate-100 bg-slate-50/70 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
            <div className="flex items-center flex-wrap gap-1.5">
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full font-medium bg-white border border-slate-200 text-slate-700">
                <span
                  className={`w-2 h-2 rounded-full ${isVertex ? 'bg-emerald-500' : 'bg-violet-500'}`}
                />
                {isVertex ? 'Vertex AI Memory Bank' : 'Persistent Memory Store'}
              </span>
              <span
                title="Google Cloud DLP actively scrubs sensitive PII before writing to or returning memories from Memory Bank"
                className="inline-flex items-center gap-1 px-2 py-1 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200/80"
              >
                <ShieldCheck className="w-3 h-3 text-emerald-600" />
                <span>
                  {memoryData?.dlp_engine === 'cloud_dlp' || dlpEnabled !== false
                    ? 'Cloud DLP Protected'
                    : 'PII Guard Active'}
                </span>
              </span>
            </div>
            <span className="font-mono text-[11px] text-slate-500">
              user_id: {memoryData?.user_id || '—'}
            </span>
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search recalled preferences & facts..."
              className="w-full pl-8 pr-3 py-1.5 text-[13px] bg-white border border-slate-200 rounded-lg focus:outline-none focus:border-[#1A73E8] focus:ring-2 focus:ring-blue-100"
            />
          </div>
        </div>

        {/* Memories List */}
        <div className="flex-1 overflow-y-auto p-5 space-y-3">
          {loading && memories.length === 0 ? (
            <div className="space-y-3">
              {[1, 2, 3].map((n) => (
                <div
                  key={n}
                  className="p-4 rounded-xl border border-slate-100 bg-slate-50 animate-pulse space-y-2"
                >
                  <div className="h-3 bg-slate-200 rounded w-1/3" />
                  <div className="h-3.5 bg-slate-200/80 rounded w-full" />
                  <div className="h-3.5 bg-slate-200/60 rounded w-2/3" />
                </div>
              ))}
            </div>
          ) : filtered.length === 0 ? (
            <div className="text-center py-12 px-4">
              <div className="w-11 h-11 rounded-full bg-violet-50 text-violet-500 flex items-center justify-center mx-auto mb-3">
                <Sparkles className="w-5 h-5" />
              </div>
              <p className="text-[14px] font-semibold text-slate-800">
                {query ? 'No matching memories' : 'No long-term memories stored yet'}
              </p>
              <p className="text-[12.5px] text-slate-500 mt-1.5 leading-relaxed">
                As you run research queries and amend reports under this profile, ADK&apos;s
                Memory Bank automatically distills your formatting preferences, analytical depth,
                and domain interests for future runs.
              </p>
            </div>
          ) : (
            filtered.map((mem) => (
              <div
                key={mem.id}
                className="p-4 rounded-xl bg-white border border-slate-200/90 hover:border-violet-200 transition-colors shadow-2xs"
              >
                <div className="flex items-center justify-between gap-2 mb-2">
                  {mem.topic ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-violet-50 text-violet-700 border border-violet-200/70">
                      <Tag className="w-2.5 h-2.5" />
                      {mem.topic}
                    </span>
                  ) : (
                    <span className="text-[11px] font-medium text-slate-400">Preference</span>
                  )}
                  {mem.updated_at && (
                    <span className="text-[11px] text-slate-400">
                      {formatRelativeTime(mem.updated_at)}
                    </span>
                  )}
                </div>
                <p className="text-[13.5px] text-slate-800 leading-relaxed">{mem.fact}</p>
              </div>
            ))
          )}
        </div>

        <div className="px-6 py-3.5 border-t border-slate-100 bg-slate-50/70 text-[11.5px] text-slate-500 leading-relaxed">
          Memories are preloaded via{' '}
          <code className="font-mono text-[11px] text-slate-700 bg-white px-1 py-0.5 rounded border border-slate-200">
            PreloadMemoryTool
          </code>{' '}
          and actively scrubbed for PII by{' '}
          <span className="font-semibold text-emerald-700">Google Cloud DLP</span> before
          persistence and recall.
        </div>
      </aside>
    </div>
  );
};
