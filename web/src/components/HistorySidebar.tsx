import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Ban,
  Clock,
  Download,
  FileText,
  Loader2,
  Plus,
  Search,
  Trash2,
  UserCheck,
  X,
} from 'lucide-react';
import type { ResearchReportSummary } from '@/types/research';
import { cn, formatRelativeTime } from '@/utils/format';

interface HistorySidebarProps {
  open: boolean;
  onCloseMobile: () => void;
  reports: ResearchReportSummary[];
  loading: boolean;
  activeReportId: string | null;
  onSelectReport: (reportId: string) => void;
  onNewResearch: () => void;
  onDownloadPdf: (report: ResearchReportSummary) => void;
  onDeleteReport: (reportId: string) => Promise<void>;
  activeProfileLabel: string;
}

export const HistorySidebar: React.FC<HistorySidebarProps> = ({
  open,
  onCloseMobile,
  reports,
  loading,
  activeReportId,
  onSelectReport,
  onNewResearch,
  onDownloadPdf,
  onDeleteReport,
  activeProfileLabel,
}) => {
  const [filterText, setFilterText] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const filteredReports = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    if (!q) return reports;
    return reports.filter(
      (r) =>
        (r.title || '').toLowerCase().includes(q) ||
        r.topic.toLowerCase().includes(q) ||
        (r.category || '').toLowerCase().includes(q),
    );
  }, [reports, filterText]);

  const handleConfirmDelete = async (reportId: string) => {
    setDeletingId(reportId);
    try {
      await onDeleteReport(reportId);
    } finally {
      setDeletingId(null);
      setConfirmDeleteId(null);
    }
  };

  const sidebarContent = (
    <div className="h-full flex flex-col bg-white border-r border-slate-200/90 w-[296px] shrink-0">
      {/* Header */}
      <div className="p-4 border-b border-slate-100 space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-[12px] font-semibold uppercase tracking-wider text-slate-500">
              Research History
            </h2>
            <p className="text-[11px] text-slate-400 mt-0.5 truncate max-w-[180px]">
              {activeProfileLabel}
            </p>
          </div>
          <button
            type="button"
            onClick={onCloseMobile}
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <button
          type="button"
          onClick={() => {
            onNewResearch();
            onCloseMobile();
          }}
          className="w-full flex items-center justify-center gap-2 py-2.5 px-3.5 rounded-xl bg-[#1A73E8] hover:bg-[#1557B0] text-white text-[13.5px] font-medium shadow-xs transition-colors cursor-pointer"
        >
          <Plus className="w-4 h-4" />
          <span>New Research</span>
        </button>

        {/* Search filter */}
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Filter past reports..."
            className="w-full pl-8 pr-7 py-1.5 text-[13px] bg-slate-50 border border-slate-200/80 rounded-lg placeholder:text-slate-400 text-slate-800 focus:outline-none focus:bg-white focus:border-[#1A73E8] focus:ring-2 focus:ring-blue-100 transition-all"
          />
          {filterText && (
            <button
              type="button"
              onClick={() => setFilterText('')}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Report List */}
      <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
        {loading && reports.length === 0 ? (
          <div className="space-y-2 p-2">
            {[1, 2, 3].map((n) => (
              <div
                key={n}
                className="p-3 rounded-xl border border-slate-100 bg-slate-50/70 animate-pulse space-y-2"
              >
                <div className="h-3.5 bg-slate-200/80 rounded w-4/5" />
                <div className="h-2.5 bg-slate-200/60 rounded w-1/2" />
              </div>
            ))}
          </div>
        ) : filteredReports.length === 0 ? (
          <div className="py-12 px-4 text-center">
            <div className="w-10 h-10 rounded-full bg-slate-100 text-slate-400 flex items-center justify-center mx-auto mb-2.5">
              <FileText className="w-5 h-5" />
            </div>
            <p className="text-[13px] font-medium text-slate-700">
              {filterText ? 'No matching reports' : 'No research reports yet'}
            </p>
            <p className="text-[12px] text-slate-400 mt-1">
              {filterText
                ? 'Try a different keyword.'
                : 'Start a deep research query to populate your library.'}
            </p>
          </div>
        ) : (
          filteredReports.map((item) => {
            const isActive = item.report_id === activeReportId;
            const isConfirming = confirmDeleteId === item.report_id;
            const isDeleting = deletingId === item.report_id;
            const displayTitle = item.title || item.topic;

            return (
              <div
                key={item.report_id}
                className={cn(
                  'group relative rounded-xl border transition-all',
                  isActive
                    ? 'bg-blue-50/70 border-blue-200/90 shadow-2xs'
                    : 'bg-white border-transparent hover:bg-slate-50 hover:border-slate-200/70',
                )}
              >
                <button
                  type="button"
                  onClick={() => {
                    onSelectReport(item.report_id);
                    onCloseMobile();
                  }}
                  className="w-full text-left p-3 cursor-pointer"
                >
                  <div className="flex items-start gap-2.5">
                    {/* Status Indicator */}
                    <div className="mt-1 shrink-0">
                      {item.status === 'running' ||
                      item.status === 'queued' ||
                      item.status === 'researching' ? (
                        <Loader2 className="w-3.5 h-3.5 text-[#1A73E8] animate-spin" />
                      ) : item.status === 'awaiting_approval' ? (
                        <UserCheck
                          className="w-3.5 h-3.5 text-indigo-600"
                          aria-label="Awaiting plan approval"
                        />
                      ) : item.status === 'completed' ? (
                        <span
                          className="block w-2.5 h-2.5 rounded-full bg-emerald-500 ring-2 ring-emerald-100 mt-0.5"
                          title="Completed"
                        />
                      ) : item.status === 'cancelled' ? (
                        <Ban className="w-3.5 h-3.5 text-slate-400" aria-label="Cancelled" />
                      ) : (
                        <AlertTriangle
                          className="w-3.5 h-3.5 text-amber-500"
                          aria-label="Failed"
                        />
                      )}
                    </div>

                    <div className="min-w-0 flex-1 pr-10">
                      <p
                        className={cn(
                          'text-[13px] font-medium leading-snug line-clamp-2',
                          isActive ? 'text-[#1557B0]' : 'text-slate-800',
                        )}
                      >
                        {displayTitle}
                      </p>

                      <div className="mt-2 flex items-center flex-wrap gap-1.5 text-[11px] text-slate-500">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3 h-3 text-slate-400" />
                          {formatRelativeTime(item.created_at)}
                        </span>

                        {item.current_version > 1 && (
                          <span className="px-1.5 py-0.2 rounded-md bg-blue-100/80 text-[#1A73E8] font-mono font-semibold text-[10.5px]">
                            v{item.current_version}
                          </span>
                        )}

                        {(item.status === 'running' ||
                          item.status === 'queued' ||
                          item.status === 'researching') && (
                          <span className="px-1.5 py-0.2 rounded-md bg-blue-50 text-[#1A73E8] font-mono font-medium text-[10.5px] tabular-nums">
                            {item.progress_pct}%
                          </span>
                        )}

                        {item.status === 'awaiting_approval' && (
                          <span className="px-1.5 py-0.2 rounded-md bg-indigo-50 text-indigo-700 border border-indigo-200/70 font-semibold text-[10px]">
                            Approve Plan
                          </span>
                        )}

                        {item.status === 'cancelled' && (
                          <span className="px-1.5 py-0.2 rounded-md bg-slate-100 text-slate-500 font-medium text-[10.5px]">
                            Cancelled
                          </span>
                        )}

                        {item.status === 'failed' && (
                          <span className="px-1.5 py-0.2 rounded-md bg-amber-50 text-amber-700 font-medium text-[10.5px]">
                            Failed
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                </button>

                {/* Quick Actions */}
                {!isConfirming ? (
                  <div className="absolute top-2.5 right-2 flex items-center gap-0.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
                    {item.status === 'completed' && item.pdf_available && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDownloadPdf(item);
                        }}
                        title="Download PDF"
                        className="p-1.5 rounded-lg text-slate-500 hover:text-[#1A73E8] hover:bg-white shadow-2xs cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setConfirmDeleteId(item.report_id);
                      }}
                      title="Delete report"
                      className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-white shadow-2xs cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ) : (
                  <div className="px-3 pb-2.5 pt-1 flex items-center justify-between gap-2 border-t border-rose-100 bg-rose-50/60 rounded-b-xl">
                    <span className="text-[11.5px] font-medium text-rose-700">Delete report?</span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(null)}
                        disabled={isDeleting}
                        className="px-2 py-0.5 rounded text-[11px] font-medium text-slate-600 hover:bg-white cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={() => handleConfirmDelete(item.report_id)}
                        disabled={isDeleting}
                        className="px-2 py-0.5 rounded text-[11px] font-semibold bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
                      >
                        {isDeleting ? '...' : 'Delete'}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Footer count */}
      <div className="px-4 py-2.5 border-t border-slate-100 bg-slate-50/50 text-[11px] text-slate-400 flex items-center justify-between">
        <span className="tabular-nums">
          {reports.length} {reports.length === 1 ? 'report' : 'reports'} saved
        </span>
        <span className="font-mono">Firestore + GCS</span>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop collapsible sidebar */}
      <aside
        className={cn(
          'hidden lg:block transition-all duration-200 ease-out overflow-hidden shrink-0',
          open ? 'w-[296px]' : 'w-0',
        )}
      >
        <div className="h-[calc(100vh-60px)] sticky top-[60px]">{sidebarContent}</div>
      </aside>

      {/* Mobile slide-over drawer */}
      {open && (
        <div className="lg:hidden fixed inset-0 z-40 flex">
          <div
            className="fixed inset-0 bg-slate-900/25 backdrop-blur-[1px]"
            onClick={onCloseMobile}
          />
          <div className="relative z-10 h-full shadow-xl">{sidebarContent}</div>
        </div>
      )}
    </>
  );
};
