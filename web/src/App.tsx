import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, X } from 'lucide-react';
import { apiClient } from '@/api/client';
import type {
  ApprovePlanRequest,
  HealthResponse,
  MemoryResponse,
  ReportVersionDoc,
  ResearchDepth,
  ResearchReportRecord,
  ResearchReportSummary,
} from '@/types/research';
import {
  loadActiveProfileId,
  loadProfiles,
  saveActiveProfileId,
  saveProfiles,
  slugifyProfileId,
  type ResearcherProfile,
} from '@/utils/format';
import { CitationDrawer } from '@/components/CitationDrawer';
import { HistorySidebar } from '@/components/HistorySidebar';
import { LiveProgressView } from '@/components/LiveProgressView';
import { MemoryDrawer } from '@/components/MemoryDrawer';
import { ObservabilityView } from '@/components/ObservabilityView';
import { ReportView } from '@/components/ReportView';
import { SearchHome } from '@/components/SearchHome';
import { TopNav, type ActiveTab } from '@/components/TopNav';
import { TraceDrawer } from '@/components/TraceDrawer';

interface ToastState {
  id: number;
  type: 'info' | 'error';
  message: string;
}

function getInitialTab(): ActiveTab {
  if (typeof window !== 'undefined' && window.location.pathname.startsWith('/observability')) {
    return 'observability';
  }
  return 'research';
}

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<ActiveTab>(getInitialTab);
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 1024 : true,
  );

  // Researcher Profiles (stored in localStorage)
  const [profiles, setProfiles] = useState<ResearcherProfile[]>(loadProfiles);
  const [activeProfileId, setActiveProfileId] = useState<string>(loadActiveProfileId);

  // Backend Health
  const [health, setHealth] = useState<HealthResponse | null>(null);

  // Reports History
  const [reports, setReports] = useState<ResearchReportSummary[]>([]);
  const [loadingHistory, setLoadingHistory] = useState<boolean>(true);

  // Active Report & Version Cache
  const [activeReportId, setActiveReportId] = useState<string | null>(null);
  const [activeRecord, setActiveRecord] = useState<ResearchReportRecord | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<number>(1);
  const [versionCache, setVersionCache] = useState<Record<string, ReportVersionDoc>>({});
  const [loadingVersion, setLoadingVersion] = useState<boolean>(false);

  // Submission states
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [amending, setAmending] = useState<boolean>(false);
  const [approvingPlan, setApprovingPlan] = useState<boolean>(false);

  // Drawers
  const [memoryDrawerOpen, setMemoryDrawerOpen] = useState<boolean>(false);
  const [memoryData, setMemoryData] = useState<MemoryResponse | null>(null);
  const [loadingMemory, setLoadingMemory] = useState<boolean>(false);

  const [citationDrawerOpen, setCitationDrawerOpen] = useState<boolean>(false);
  const [highlightedCitationId, setHighlightedCitationId] = useState<number | null>(null);

  const [traceDrawerOpen, setTraceDrawerOpen] = useState<boolean>(false);

  // Subtle toast notification
  const [toast, setToast] = useState<ToastState | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((message: string, type: 'info' | 'error' = 'info') => {
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    setToast({ id: Date.now(), type, message });
    toastTimerRef.current = window.setTimeout(() => setToast(null), 4200);
  }, []);

  const activeProfile = useMemo(
    () =>
      profiles.find((p) => p.id === activeProfileId) ??
      profiles[0] ?? { id: activeProfileId, label: activeProfileId },
    [profiles, activeProfileId],
  );

  // Sync URL cleanly on tab switch
  const handleTabChange = useCallback((tab: ActiveTab) => {
    setActiveTab(tab);
    if (typeof window !== 'undefined') {
      const targetPath = tab === 'observability' ? '/observability' : '/';
      if (window.location.pathname !== targetPath) {
        window.history.replaceState({}, '', targetPath);
      }
    }
  }, []);

  // Fetch health once on mount
  useEffect(() => {
    apiClient
      .getHealth()
      .then(setHealth)
      .catch(() => {
        // Silent fallback if backend not running yet
      });
  }, []);

  // Fetch report history for active profile
  const refreshHistory = useCallback(
    async (silent = false) => {
      if (!silent) setLoadingHistory(true);
      try {
        const list = await apiClient.listReports(activeProfileId, 30);
        setReports(list);
      } catch {
        // Keep current list on transient network errors
      } finally {
        if (!silent) setLoadingHistory(false);
      }
    },
    [activeProfileId],
  );

  // Fetch memories for active profile
  const refreshMemories = useCallback(async () => {
    setLoadingMemory(true);
    try {
      const res = await apiClient.getMemories(activeProfileId);
      setMemoryData(res);
    } catch {
      setMemoryData({ user_id: activeProfileId, source: 'local_store', memories: [] });
    } finally {
      setLoadingMemory(false);
    }
  }, [activeProfileId]);

  useEffect(() => {
    void refreshHistory(false);
    void refreshMemories();
  }, [refreshHistory, refreshMemories]);

  // Load full report record when activeReportId changes
  const loadReportRecord = useCallback(
    async (reportId: string, resetVersion = true) => {
      try {
        const rec = await apiClient.getReport(reportId);
        setActiveRecord(rec);
        if (resetVersion) {
          setSelectedVersion(rec.current_version || 1);
        }
        return rec;
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Unable to load report', 'error');
        return null;
      }
    },
    [showToast],
  );

  // Select a report from history
  const handleSelectReport = useCallback(
    (reportId: string) => {
      setActiveTab('research');
      setActiveReportId(reportId);
      setSubmitError(null);
      setCitationDrawerOpen(false);
      setTraceDrawerOpen(false);
      void loadReportRecord(reportId, true);
    },
    [loadReportRecord],
  );

  // Poll every 1.5s while the active report is queued, running, or researching
  const activeStatus = activeRecord?.status;
  useEffect(() => {
    if (!activeReportId) return;
    if (
      activeStatus !== 'queued' &&
      activeStatus !== 'running' &&
      activeStatus !== 'researching'
    ) {
      return;
    }

    const timer = window.setInterval(async () => {
      try {
        const updated = await apiClient.getReport(activeReportId);
        setActiveRecord(updated);
        if (updated.status === 'completed') {
          setSelectedVersion(updated.current_version || 1);
          setVersionCache((prev) => {
            const copy = { ...prev };
            delete copy[`${updated.report_id}:v${updated.current_version}`];
            return copy;
          });
          void refreshHistory(true);
          void refreshMemories();
          showToast('Research report published successfully.');
        } else if (updated.status === 'awaiting_approval') {
          void refreshHistory(true);
          showToast('Research plan ready — review and approve to launch sub-agents.');
        } else if (updated.status === 'failed' || updated.status === 'cancelled') {
          void refreshHistory(true);
        } else {
          // Update progress percentage in sidebar list subtly
          setReports((prev) =>
            prev.map((item) =>
              item.report_id === updated.report_id
                ? {
                    ...item,
                    status: updated.status,
                    progress_pct: updated.progress_pct,
                    title: updated.title || item.title,
                    current_version: updated.current_version,
                  }
                : item,
            ),
          );
        }
      } catch {
        // Retry on next tick
      }
    }, 1500);

    return () => window.clearInterval(timer);
  }, [activeReportId, activeStatus, refreshHistory, refreshMemories, showToast]);

  // Start a new research job
  const handleSubmitResearch = useCallback(
    async (
      topic: string,
      depth: ResearchDepth,
      focusAreas: string[],
      requirePlanApproval = true,
    ) => {
      setSubmitting(true);
      setSubmitError(null);
      try {
        const res = await apiClient.startResearch({
          topic,
          user_id: activeProfileId,
          depth,
          focus_areas: focusAreas.length > 0 ? focusAreas : undefined,
          require_plan_approval: requirePlanApproval,
        });
        setActiveTab('research');
        setActiveReportId(res.report_id);
        setSelectedVersion(1);
        const initialRec = await apiClient.getReport(res.report_id);
        setActiveRecord(initialRec);
        void refreshHistory(true);
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Failed to start research job';
        setSubmitError(msg);
        showToast(msg, 'error');
      } finally {
        setSubmitting(false);
      }
    },
    [activeProfileId, refreshHistory, showToast],
  );

  // Approve or cancel a paused HITL research plan
  const handleApprovePlan = useCallback(
    async (payload: ApprovePlanRequest) => {
      if (!activeRecord) return;
      setApprovingPlan(true);
      try {
        await apiClient.approvePlan(activeRecord.report_id, {
          ...payload,
          user_id: activeProfileId,
        });
        const updated = await apiClient.getReport(activeRecord.report_id);
        setActiveRecord(updated);
        void refreshHistory(true);
        showToast(
          payload.approved
            ? 'Plan approved — launching parallel sub-agents.'
            : 'Research plan cancelled.',
        );
      } catch (err) {
        showToast(
          err instanceof Error ? err.message : 'Failed to submit plan decision',
          'error',
        );
      } finally {
        setApprovingPlan(false);
      }
    },
    [activeRecord, activeProfileId, refreshHistory, showToast],
  );

  // Amend current report (creates v2+ seamlessly)
  const handleSubmitAmendment = useCallback(
    async (instruction: string) => {
      if (!activeRecord) return;
      setAmending(true);
      try {
        const res = await apiClient.amendReport(activeRecord.report_id, {
          instruction,
          user_id: activeProfileId,
        });
        showToast(`Creating v${res.target_version} with your amendment...`);
        const updated = await apiClient.getReport(activeRecord.report_id);
        setActiveRecord(updated);
        setSelectedVersion(res.target_version);
        void refreshHistory(true);
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Failed to submit amendment', 'error');
      } finally {
        setAmending(false);
      }
    },
    [activeRecord, activeProfileId, refreshHistory, showToast],
  );

  // Switch between report versions (v1, v2, ...)
  const handleSelectVersion = useCallback(
    async (version: number) => {
      if (!activeRecord) return;
      setSelectedVersion(version);
      if (version === activeRecord.current_version && activeRecord.report) {
        return;
      }
      const cacheKey = `${activeRecord.report_id}:v${version}`;
      if (versionCache[cacheKey]) return;

      setLoadingVersion(true);
      try {
        const doc = await apiClient.getReportVersion(activeRecord.report_id, version);
        setVersionCache((prev) => ({ ...prev, [cacheKey]: doc }));
      } catch (err) {
        showToast(err instanceof Error ? err.message : `Unable to load version v${version}`, 'error');
        setSelectedVersion(activeRecord.current_version || 1);
      } finally {
        setLoadingVersion(false);
      }
    },
    [activeRecord, versionCache, showToast],
  );

  // Download PDF
  const handleDownloadPdf = useCallback(
    async (reportId: string, version?: number, titleHint?: string) => {
      try {
        await apiClient.downloadReportPdf(reportId, version, titleHint);
        showToast(`Downloading PDF (v${version ?? 1})...`);
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'PDF download failed', 'error');
      }
    },
    [showToast],
  );

  // Delete report
  const handleDeleteReport = useCallback(
    async (reportId: string) => {
      try {
        await apiClient.deleteReport(reportId);
        setReports((prev) => prev.filter((r) => r.report_id !== reportId));
        if (activeReportId === reportId) {
          setActiveReportId(null);
          setActiveRecord(null);
        }
        showToast('Report deleted.');
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Failed to delete report', 'error');
      }
    },
    [activeReportId, showToast],
  );

  // Profile management
  const handleSelectProfile = useCallback((profileId: string) => {
    setActiveProfileId(profileId);
    saveActiveProfileId(profileId);
    setActiveReportId(null);
    setActiveRecord(null);
    setCitationDrawerOpen(false);
    setTraceDrawerOpen(false);
  }, []);

  const handleAddProfile = useCallback(
    (label: string, role?: string) => {
      const id = slugifyProfileId(label);
      const exists = profiles.some((p) => p.id === id);
      const finalId = exists ? `${id}-${Date.now().toString(36).slice(-3)}` : id;
      const next = [...profiles, { id: finalId, label, role }];
      setProfiles(next);
      saveProfiles(next);
      handleSelectProfile(finalId);
      showToast(`Switched to profile “${label}”`);
    },
    [profiles, handleSelectProfile, showToast],
  );

  const handleNewResearch = useCallback(() => {
    setActiveTab('research');
    setActiveReportId(null);
    setActiveRecord(null);
    setSubmitError(null);
    setCitationDrawerOpen(false);
    setTraceDrawerOpen(false);
  }, []);

  // Resolve the active version's report, review, telemetry, and amendment prompt
  const activeVersionDoc = activeRecord
    ? versionCache[`${activeRecord.report_id}:v${selectedVersion}`]
    : undefined;

  const displayedReport =
    selectedVersion === activeRecord?.current_version
      ? activeRecord?.report ?? activeVersionDoc?.report ?? null
      : activeVersionDoc?.report ?? activeRecord?.report ?? null;

  const displayedReview =
    selectedVersion === activeRecord?.current_version
      ? activeRecord?.review_summary ?? activeVersionDoc?.review_summary
      : activeVersionDoc?.review_summary ??
        activeRecord?.versions.find((v) => v.version === selectedVersion)?.review_summary;

  const displayedTelemetry =
    selectedVersion === activeRecord?.current_version
      ? activeRecord?.telemetry ?? activeVersionDoc?.telemetry
      : activeVersionDoc?.telemetry ?? activeRecord?.telemetry;

  const displayedAmendmentPrompt =
    selectedVersion === activeRecord?.current_version
      ? activeRecord?.versions.find((v) => v.version === selectedVersion)?.amendment_prompt ??
        activeRecord?.amendment_instruction
      : activeVersionDoc?.amendment_prompt ??
        activeRecord?.versions.find((v) => v.version === selectedVersion)?.amendment_prompt;

  return (
    <div className="min-h-screen flex flex-col bg-[#F8FAFC] text-[#0F172A]">
      <TopNav
        activeTab={activeTab}
        onTabChange={handleTabChange}
        sidebarOpen={sidebarOpen}
        onToggleSidebar={() => setSidebarOpen((v) => !v)}
        memoryCount={memoryData?.memories.length ?? 0}
        onOpenMemory={() => {
          setMemoryDrawerOpen(true);
          void refreshMemories();
        }}
        profiles={profiles}
        activeProfileId={activeProfileId}
        onSelectProfile={handleSelectProfile}
        onAddProfile={handleAddProfile}
        onBrandClick={handleNewResearch}
        backendMode={health?.mode}
      />

      <div className="flex-1 flex min-w-0">
        {activeTab === 'research' && (
          <HistorySidebar
            open={sidebarOpen}
            onCloseMobile={() => {
              if (typeof window !== 'undefined' && window.innerWidth < 1024) {
                setSidebarOpen(false);
              }
            }}
            reports={reports}
            loading={loadingHistory}
            activeReportId={activeReportId}
            onSelectReport={handleSelectReport}
            onNewResearch={handleNewResearch}
            onDownloadPdf={(item) =>
              void handleDownloadPdf(
                item.report_id,
                item.current_version,
                item.title || item.topic,
              )
            }
            onDeleteReport={handleDeleteReport}
            activeProfileLabel={activeProfile.label}
          />
        )}

        <main className="flex-1 min-w-0">
          {activeTab === 'observability' ? (
            <ObservabilityView
              projectId={health?.project_id}
              dlpEnabled={health?.dlp_enabled}
              dlpEngine={health?.pii_redaction_engine}
            />
          ) : !activeRecord ? (
            <SearchHome
              onSubmitResearch={handleSubmitResearch}
              submitting={submitting}
              error={submitError}
            />
          ) : activeRecord.status === 'completed' && displayedReport ? (
            <ReportView
              record={activeRecord}
              activeVersion={selectedVersion}
              activeReport={displayedReport}
              activeReview={displayedReview}
              activeTelemetry={displayedTelemetry}
              activeAmendmentPrompt={displayedAmendmentPrompt}
              loadingVersion={loadingVersion}
              onSelectVersion={(v) => void handleSelectVersion(v)}
              onDownloadPdf={(v) =>
                handleDownloadPdf(activeRecord.report_id, v, displayedReport.title)
              }
              onOpenCitations={(cid) => {
                setHighlightedCitationId(cid);
                setCitationDrawerOpen(true);
              }}
              onOpenTrace={() => setTraceDrawerOpen(true)}
              onSubmitAmendment={handleSubmitAmendment}
              amending={amending}
              sidebarOpen={sidebarOpen}
            />
          ) : (
            <LiveProgressView
              record={activeRecord}
              sidebarOpen={sidebarOpen}
              approvingPlan={approvingPlan}
              onApprovePlan={handleApprovePlan}
              onRetry={(rec) =>
                void handleSubmitResearch(
                  rec.topic,
                  rec.depth || 'comprehensive',
                  rec.focus_areas || [],
                  rec.require_plan_approval ?? true,
                )
              }
              onBackToHome={handleNewResearch}
            />
          )}
        </main>
      </div>

      {/* Drawers */}
      <MemoryDrawer
        open={memoryDrawerOpen}
        onClose={() => setMemoryDrawerOpen(false)}
        memoryData={memoryData}
        loading={loadingMemory}
        onRefresh={() => void refreshMemories()}
        profileLabel={activeProfile.label}
        dlpEnabled={health?.dlp_enabled}
      />

      <CitationDrawer
        open={citationDrawerOpen}
        onClose={() => setCitationDrawerOpen(false)}
        sources={displayedReport?.sources ?? []}
        highlightedId={highlightedCitationId}
      />

      {activeRecord && (
        <TraceDrawer
          open={traceDrawerOpen}
          onClose={() => setTraceDrawerOpen(false)}
          reportId={activeRecord.report_id}
          reportTitle={displayedReport?.title || activeRecord.topic}
          traceId={activeRecord.trace_id}
          telemetry={displayedTelemetry}
        />
      )}

      {/* Subtle Toast Notification */}
      {toast && (
        <div className="fixed top-[72px] right-5 z-50 animate-fade-up">
          <div
            className={`flex items-center gap-2.5 px-4 py-2.5 rounded-xl border shadow-lg text-[13px] font-medium ${
              toast.type === 'error'
                ? 'bg-rose-50 border-rose-200 text-rose-900'
                : 'bg-white border-slate-200 text-slate-800'
            }`}
          >
            {toast.type === 'error' ? (
              <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
            ) : (
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            )}
            <span>{toast.message}</span>
            <button
              type="button"
              onClick={() => setToast(null)}
              className="text-slate-400 hover:text-slate-700 ml-1 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default App;
