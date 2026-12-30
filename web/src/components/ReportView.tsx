import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Award,
  BookOpen,
  Calendar,
  CheckCircle2,
  Clock,
  Download,
  ExternalLink,
  FileText,
  GitBranch,
  Info,
  Lightbulb,
  Loader2,
  Minus,
  Quote,
  Send,
  ShieldAlert,
  Sparkles,
  TrendingUp,
} from 'lucide-react';
import type {
  InfographicReport,
  ReportTelemetry,
  ReportVersionSummary,
  ResearchReportRecord,
  ReviewSummary,
  SectionCallout,
} from '@/types/research';
import { cn, extractDomain, formatCompactNumber, formatDateReadable } from '@/utils/format';
import { ComparisonTableView } from './ComparisonTableView';
import { MarkdownRenderer } from './MarkdownRenderer';
import { ReportChart } from './ReportChart';
import { ReportTimeline } from './ReportTimeline';

interface ReportViewProps {
  record: ResearchReportRecord;
  activeVersion: number;
  activeReport: InfographicReport;
  activeReview?: ReviewSummary | null;
  activeTelemetry?: ReportTelemetry | null;
  activeAmendmentPrompt?: string | null;
  loadingVersion: boolean;
  onSelectVersion: (version: number) => void;
  onDownloadPdf: (version: number) => Promise<void>;
  onOpenCitations: (citationId: number | null) => void;
  onOpenTrace: () => void;
  onSubmitAmendment: (instruction: string) => Promise<void>;
  amending: boolean;
  sidebarOpen: boolean;
}

const CalloutBox: React.FC<{
  callout: SectionCallout;
  onCitationClick?: (citationId: number) => void;
}> = ({ callout, onCitationClick }) => {
  const styles = {
    insight: {
      wrapper: 'bg-blue-50/70 border-blue-200/80 text-blue-950',
      icon: <Lightbulb className="w-4 h-4 text-[#1A73E8] shrink-0 mt-0.5" />,
      titleColor: 'text-[#1557B0]',
    },
    warning: {
      wrapper: 'bg-amber-50/75 border-amber-200/90 text-amber-950',
      icon: <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />,
      titleColor: 'text-amber-900',
    },
    quote: {
      wrapper: 'bg-slate-50 border-slate-200 text-slate-800 border-l-4 border-l-[#1A73E8]',
      icon: <Quote className="w-4 h-4 text-slate-400 shrink-0 mt-0.5" />,
      titleColor: 'text-slate-900',
    },
    stat: {
      wrapper: 'bg-teal-50/70 border-teal-200/80 text-teal-950',
      icon: <TrendingUp className="w-4 h-4 text-teal-600 shrink-0 mt-0.5" />,
      titleColor: 'text-teal-900',
    },
  }[callout.type];

  return (
    <div className={cn('my-5 rounded-xl border p-4.5 flex items-start gap-3', styles.wrapper)}>
      {styles.icon}
      <div className="min-w-0 flex-1">
        {callout.title && (
          <p className={cn('text-[13px] font-bold mb-1', styles.titleColor)}>{callout.title}</p>
        )}
        <div
          className={cn(
            'text-[14px] leading-relaxed [&_p]:text-[14px] [&_p]:leading-relaxed [&_p]:my-0 [&_p]:text-inherit',
            callout.type === 'quote' && 'italic',
          )}
        >
          <MarkdownRenderer content={callout.text} onCitationClick={onCitationClick} />
        </div>
      </div>
    </div>
  );
};

export const ReportView: React.FC<ReportViewProps> = ({
  record,
  activeVersion,
  activeReport,
  activeReview,
  activeTelemetry,
  activeAmendmentPrompt,
  loadingVersion,
  onSelectVersion,
  onDownloadPdf,
  onOpenCitations,
  onOpenTrace,
  onSubmitAmendment,
  amending,
  sidebarOpen,
}) => {
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [amendText, setAmendText] = useState('');
  const [activeSectionId, setActiveSectionId] = useState<string>('');
  const [showReviewDetail, setShowReviewDetail] = useState(false);

  const versions: ReportVersionSummary[] = useMemo(() => {
    if (record.versions && record.versions.length > 0) {
      return [...record.versions].sort((a, b) => a.version - b.version);
    }
    return [
      {
        version: record.current_version || 1,
        amendment_prompt: record.amendment_instruction ?? null,
        created_at: record.created_at,
        pdf_available: record.pdf_available,
        review_summary: record.review_summary ?? null,
      },
    ];
  }, [record]);

  // Separate charts & tables referenced inside sections vs standalone showcase visuals
  const { embeddedChartIds, embeddedTableIds, standaloneCharts, standaloneTables } = useMemo(() => {
    const embCharts = new Set<string>();
    const embTables = new Set<string>();
    activeReport.sections.forEach((sec) => {
      sec.chart_ids.forEach((id) => embCharts.add(id));
      sec.table_ids.forEach((id) => embTables.add(id));
    });
    return {
      embeddedChartIds: embCharts,
      embeddedTableIds: embTables,
      standaloneCharts: activeReport.charts.filter((c) => !embCharts.has(c.id)),
      standaloneTables: activeReport.comparison_tables.filter((t) => !embTables.has(t.id)),
    };
  }, [activeReport]);

  // Build Table of Contents items
  const tocItems = useMemo(() => {
    const items: { id: string; label: string }[] = [
      { id: 'executive-summary', label: 'Executive Summary' },
    ];
    if (activeReport.kpis.length > 0) {
      items.push({ id: 'key-metrics', label: 'Key Metrics' });
    }
    if (standaloneCharts.length > 0) {
      items.push({ id: 'visual-analysis', label: 'Visual Data' });
    }
    if (activeReport.timeline.length > 0) {
      items.push({ id: 'timeline', label: 'Timeline' });
    }
    if (standaloneTables.length > 0) {
      items.push({ id: 'comparison-tables', label: 'Comparison Tables' });
    }
    activeReport.sections.forEach((sec) => {
      items.push({ id: `sec-${sec.id}`, label: sec.heading });
    });
    if (activeReport.sources.length > 0) {
      items.push({ id: 'sources-index', label: `Sources (${activeReport.sources.length})` });
    }
    return items;
  }, [activeReport, standaloneCharts.length, standaloneTables.length]);

  useEffect(() => {
    if (tocItems.length === 0) return;
    setActiveSectionId(tocItems[0].id);

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.find((e) => e.isIntersecting);
        if (visible?.target?.id) {
          setActiveSectionId(visible.target.id);
        }
      },
      { rootMargin: '-90px 0px -65% 0px', threshold: 0.05 },
    );

    tocItems.forEach((item) => {
      const el = document.getElementById(item.id);
      if (el) observer.observe(el);
    });

    return () => observer.disconnect();
  }, [tocItems, activeVersion]);

  const handlePdfClick = async () => {
    if (downloadingPdf) return;
    setDownloadingPdf(true);
    try {
      await onDownloadPdf(activeVersion);
    } finally {
      setDownloadingPdf(false);
    }
  };

  const handleAmendSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = amendText.trim();
    if (!cleaned || amending) return;
    await onSubmitAmendment(cleaned);
    setAmendText('');
  };

  const amendSuggestions = useMemo(() => {
    const cat = (activeReport.category || '').toLowerCase();
    if (cat.includes('finance') || cat.includes('equity') || activeReport.title.toLowerCase().includes('alphabet') || activeReport.title.toLowerCase().includes('google')) {
      return [
        'Add a 5-year valuation DCF sensitivity table',
        'Expand on AI capex ROI & Cloud margin trajectory',
        'Compare key valuation multiples against Microsoft & Meta',
      ];
    }
    if (cat.includes('history') || activeReport.title.toLowerCase().includes('singapore')) {
      return [
        'Expand on the 1963 Merger negotiations & economic tensions',
        'Add a comparison of PAP vs Alliance constitutional viewpoints',
        'Detail immediate post-1965 industrialization milestones',
      ];
    }
    return [
      'Add a quantitative sensitivity & risk comparison table',
      'Expand competitive landscape with market share breakdown',
      'Include a 3-year strategic outlook & key catalysts section',
    ];
  }, [activeReport.category, activeReport.title]);

  const reviewScore = activeReview?.score;
  const chartMap = useMemo(
    () => new Map(activeReport.charts.map((c) => [c.id, c])),
    [activeReport.charts],
  );
  const tableMap = useMemo(
    () => new Map(activeReport.comparison_tables.map((t) => [t.id, t])),
    [activeReport.comparison_tables],
  );

  // Also ensure any charts referenced by invalid IDs don't get lost
  const unmatchedCharts = useMemo(() => {
    const renderedIds = new Set<string>(standaloneCharts.map((c) => c.id));
    activeReport.sections.forEach((sec) => {
      sec.chart_ids.forEach((cid) => {
        if (chartMap.has(cid)) renderedIds.add(cid);
      });
    });
    return activeReport.charts.filter((c) => !renderedIds.has(c.id) && embeddedChartIds.has(c.id));
  }, [activeReport, standaloneCharts, chartMap, embeddedChartIds]);

  const unmatchedTables = useMemo(() => {
    const renderedIds = new Set<string>(standaloneTables.map((t) => t.id));
    activeReport.sections.forEach((sec) => {
      sec.table_ids.forEach((tid) => {
        if (tableMap.has(tid)) renderedIds.add(tid);
      });
    });
    return activeReport.comparison_tables.filter(
      (t) => !renderedIds.has(t.id) && embeddedTableIds.has(t.id),
    );
  }, [activeReport, standaloneTables, tableMap, embeddedTableIds]);

  const allTopCharts = [...standaloneCharts, ...unmatchedCharts];
  const allTopTables = [...standaloneTables, ...unmatchedTables];

  return (
    <div className="relative pb-32">
      {/* Main Content Container */}
      <div className="max-w-[1220px] mx-auto px-5 sm:px-8 pt-8 pb-12">
        {/* Version Loading Overlay Banner */}
        {loadingVersion && (
          <div className="mb-5 px-4 py-2.5 rounded-xl bg-blue-50 border border-blue-200 text-[#1A73E8] text-[13px] font-medium flex items-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span>Loading report version v{activeVersion}...</span>
          </div>
        )}

        {/* Editorial Hero Header */}
        <header className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-6 sm:p-8 lg:p-10 animate-fade-up">
          {/* Top Bar: Category Pill + Version Switcher + Primary Actions */}
          <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
            <div className="flex items-center flex-wrap gap-2">
              <span className="inline-flex items-center px-3 py-1 rounded-full text-[11.5px] font-semibold uppercase tracking-wider bg-blue-50 text-[#1A73E8] border border-blue-200/80">
                {activeReport.category || 'Deep Research'}
              </span>

              {/* Version Switcher */}
              {versions.length > 0 && (
                <div className="inline-flex items-center gap-1 bg-slate-100 p-0.5 rounded-lg border border-slate-200/80">
                  <GitBranch className="w-3.5 h-3.5 text-slate-400 ml-1.5 mr-0.5" />
                  {versions.map((v) => {
                    const isCurrent = v.version === activeVersion;
                    return (
                      <button
                        key={v.version}
                        type="button"
                        onClick={() => onSelectVersion(v.version)}
                        title={
                          v.amendment_prompt
                            ? `v${v.version}: ${v.amendment_prompt}`
                            : `Version ${v.version} (Initial edition)`
                        }
                        className={cn(
                          'px-2.5 py-0.5 rounded-md font-mono text-[12px] font-semibold transition-all cursor-pointer',
                          isCurrent
                            ? 'bg-white text-[#1A73E8] shadow-2xs ring-1 ring-slate-200/80'
                            : 'text-slate-500 hover:text-slate-900',
                        )}
                      >
                        v{v.version}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Action Buttons */}
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={onOpenTrace}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13px] font-medium bg-white hover:bg-slate-50 text-slate-700 border border-slate-200 hover:border-slate-300 transition-colors cursor-pointer"
              >
                <Activity className="w-3.5 h-3.5 text-teal-600" />
                <span>Inspect Trace</span>
              </button>

              <button
                type="button"
                onClick={handlePdfClick}
                disabled={downloadingPdf}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-[13px] font-semibold bg-[#1A73E8] hover:bg-[#1557B0] text-white shadow-xs transition-colors disabled:opacity-60 cursor-pointer"
              >
                {downloadingPdf ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Download className="w-3.5 h-3.5" />
                )}
                <span>Download PDF</span>
              </button>
            </div>
          </div>

          {/* Amendment Context Banner (if viewing v2+) */}
          {activeAmendmentPrompt && (
            <div className="mb-5 px-4 py-2.5 rounded-xl bg-violet-50/70 border border-violet-200/80 flex items-start gap-2.5 text-[13px] text-violet-900">
              <Sparkles className="w-4 h-4 text-violet-600 shrink-0 mt-0.5" />
              <div>
                <span className="font-semibold">Version {activeVersion} Amendment:</span>{' '}
                <span>{activeAmendmentPrompt}</span>
              </div>
            </div>
          )}

          {/* Editorial Title & Subtitle */}
          <h1 className="font-display text-2xl sm:text-3xl lg:text-[36px] font-extrabold text-slate-950 tracking-tight leading-[1.18]">
            {activeReport.title}
          </h1>
          {activeReport.subtitle && (
            <p className="mt-3 text-[16px] sm:text-[17.5px] text-slate-600 leading-relaxed max-w-[820px]">
              {activeReport.subtitle}
            </p>
          )}

          {/* Metadata Strip */}
          <div className="mt-6 pt-5 border-t border-slate-100 flex flex-wrap items-center gap-x-5 gap-y-2.5 text-[13px] text-slate-500">
            <span className="inline-flex items-center gap-1.5">
              <Calendar className="w-3.5 h-3.5 text-slate-400" />
              <span>{formatDateReadable(activeReport.generated_date)}</span>
            </span>
            <span className="inline-flex items-center gap-1.5 tabular-nums">
              <Clock className="w-3.5 h-3.5 text-slate-400" />
              <span>{activeReport.reading_time_minutes} min read</span>
            </span>
            <button
              type="button"
              onClick={() => onOpenCitations(null)}
              className="inline-flex items-center gap-1.5 text-slate-600 hover:text-[#1A73E8] font-medium cursor-pointer"
            >
              <BookOpen className="w-3.5 h-3.5 text-[#1A73E8]" />
              <span className="tabular-nums">{activeReport.sources.length} verified sources</span>
            </button>

            {activeTelemetry?.total_tokens ? (
              <span className="inline-flex items-center gap-1.5 font-mono text-[12px] text-slate-400 tabular-nums">
                {formatCompactNumber(activeTelemetry.total_tokens)} tokens
              </span>
            ) : null}

            {/* Holistic Review Quality Badge */}
            {reviewScore !== undefined && reviewScore !== null && (
              <div className="relative ml-auto">
                <button
                  type="button"
                  onClick={() => setShowReviewDetail((v) => !v)}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[12px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200/90 hover:bg-emerald-100/70 transition-colors cursor-pointer tabular-nums"
                >
                  <Award className="w-3.5 h-3.5 text-emerald-600" />
                  <span>{Number(reviewScore).toFixed(1)}/10 Holistic Review</span>
                </button>

                {showReviewDetail && activeReview && (
                  <div className="absolute right-0 mt-2 w-80 bg-white rounded-xl border border-slate-200 shadow-xl p-4 z-20 text-left animate-fade-up">
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-[12px] font-bold text-slate-900">
                        Reviewer Assessment
                      </span>
                      <span className="text-[11px] font-mono text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full">
                        {activeReview.iterations ?? 1}{' '}
                        {(activeReview.iterations ?? 1) === 1 ? 'pass' : 'passes'}
                      </span>
                    </div>
                    {activeReview.strengths && activeReview.strengths.length > 0 && (
                      <ul className="space-y-1.5 text-[12px] text-slate-600">
                        {activeReview.strengths.slice(0, 3).map((str, i) => (
                          <li key={i} className="flex items-start gap-1.5">
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                            <span>{str}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </header>

        {/* Two-Column Editorial Layout with Sticky TOC on Wide Screens */}
        <div className="mt-8 grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_224px] gap-8 items-start">
          {/* Primary Reading & Visual Column */}
          <div className="space-y-8 min-w-0">
            {/* Executive Summary + Key Takeaways */}
            <section id="executive-summary" className="scroll-mt-20 space-y-5">
              <div className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-6 sm:p-7">
                <div className="flex items-center gap-2 mb-3.5">
                  <span className="w-1.5 h-5 rounded-full bg-[#1A73E8]" />
                  <h2 className="font-display text-[17px] font-bold text-slate-900">
                    Executive Summary
                  </h2>
                </div>
                <MarkdownRenderer
                  content={activeReport.executive_summary}
                  onCitationClick={(cid) => onOpenCitations(cid)}
                />
              </div>

              {/* Color-Coded Key Takeaways Strip */}
              {activeReport.key_takeaways.length > 0 && (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  {activeReport.key_takeaways.map((tk, idx) => {
                    const styles =
                      tk.impact === 'positive'
                        ? {
                            border: 'border-emerald-200/90 bg-emerald-50/35',
                            badge: 'bg-emerald-100/80 text-emerald-800',
                            icon: <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />,
                            label: 'Positive Signal',
                          }
                        : tk.impact === 'risk'
                          ? {
                              border: 'border-rose-200/90 bg-rose-50/35',
                              badge: 'bg-rose-100/80 text-rose-800',
                              icon: <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0" />,
                              label: 'Key Risk',
                            }
                          : {
                              border: 'border-slate-200/90 bg-white',
                              badge: 'bg-slate-100 text-slate-700',
                              icon: <Info className="w-4 h-4 text-slate-500 shrink-0" />,
                              label: 'Structural Factor',
                            };

                    return (
                      <div
                        key={`tk-${idx}`}
                        className={cn(
                          'rounded-xl border p-4.5 shadow-2xs flex flex-col justify-between',
                          styles.border,
                        )}
                      >
                        <div>
                          <div className="flex items-center justify-between gap-2 mb-2.5">
                            <span
                              className={cn(
                                'px-2 py-0.5 rounded-full text-[10.5px] font-semibold uppercase tracking-wider',
                                styles.badge,
                              )}
                            >
                              {styles.label}
                            </span>
                            {styles.icon}
                          </div>
                          <h3 className="font-display text-[14.5px] font-bold text-slate-900 leading-snug">
                            {tk.title}
                          </h3>
                          <div className="mt-1.5 text-[13px] text-slate-600 leading-relaxed [&_p]:text-[13px] [&_p]:leading-relaxed [&_p]:my-0">
                            <MarkdownRenderer
                              content={tk.detail}
                              onCitationClick={(cid) => onOpenCitations(cid)}
                            />
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* KPI Stat Cards Row */}
            {activeReport.kpis.length > 0 && (
              <section id="key-metrics" className="scroll-mt-20">
                <div className="flex items-center justify-between mb-3.5 px-1">
                  <h2 className="font-display text-[16px] font-bold text-slate-900">
                    Key Quantitative Indicators
                  </h2>
                  <span className="text-[12px] text-slate-400">Grounded headline metrics</span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                  {activeReport.kpis.map((kpi, idx) => {
                    const trendStyle =
                      kpi.trend === 'up'
                        ? {
                            pill: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
                            icon: <ArrowUpRight className="w-3.5 h-3.5" />,
                          }
                        : kpi.trend === 'down'
                          ? {
                              pill: 'bg-rose-50 text-rose-700 border-rose-200/80',
                              icon: <ArrowDownRight className="w-3.5 h-3.5" />,
                            }
                          : {
                              pill: 'bg-slate-100 text-slate-600 border-slate-200/80',
                              icon: <Minus className="w-3.5 h-3.5" />,
                            };

                    return (
                      <div
                        key={`kpi-${idx}`}
                        className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-5 flex flex-col justify-between hover:border-blue-200/90 transition-colors"
                      >
                        <div>
                          <div className="flex items-start justify-between gap-2">
                            <p className="text-[12px] font-semibold uppercase tracking-wider text-slate-500 leading-snug">
                              {kpi.label}
                            </p>
                            {kpi.citation_ids && kpi.citation_ids.length > 0 && (
                              <div className="flex items-center gap-0.5 shrink-0">
                                {kpi.citation_ids.slice(0, 2).map((cid) => (
                                  <button
                                    key={cid}
                                    type="button"
                                    onClick={() => onOpenCitations(cid)}
                                    className="inline-flex items-center justify-center min-w-[1.15rem] h-4.5 px-1 text-[10px] font-semibold font-mono rounded bg-blue-50 text-[#1A73E8] border border-blue-200/70 hover:bg-[#1A73E8] hover:text-white cursor-pointer"
                                  >
                                    {cid}
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>

                          <p className="font-display text-2xl sm:text-[26px] font-extrabold text-slate-950 tabular-nums tracking-tight mt-2.5">
                            {kpi.value}
                          </p>
                        </div>

                        <div className="mt-3 pt-2.5 border-t border-slate-100 space-y-1.5">
                          {kpi.delta && (
                            <span
                              className={cn(
                                'inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11.5px] font-semibold border tabular-nums',
                                trendStyle.pill,
                              )}
                            >
                              {trendStyle.icon}
                              <span>{kpi.delta}</span>
                            </span>
                          )}
                          {kpi.context && (
                            <p className="text-[12px] text-slate-500 leading-snug">{kpi.context}</p>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            )}

            {/* Standalone Interactive Data Visualizations */}
            {allTopCharts.length > 0 && (
              <section id="visual-analysis" className="scroll-mt-20 space-y-5">
                <div className="flex items-center justify-between px-1">
                  <h2 className="font-display text-[17px] font-bold text-slate-900">
                    Data &amp; Visual Analysis
                  </h2>
                  <span className="text-[12px] text-slate-400">
                    Interactive charts • Hover to inspect exact data points
                  </span>
                </div>
                <div
                  className={cn(
                    'grid grid-cols-1 gap-5',
                    allTopCharts.length >= 2 && 'lg:grid-cols-2',
                  )}
                >
                  {allTopCharts.map((chart) => (
                    <ReportChart
                      key={chart.id}
                      chart={chart}
                      onCitationClick={(cid) => onOpenCitations(cid)}
                    />
                  ))}
                </div>
              </section>
            )}

            {/* Interactive Visual Timeline */}
            {activeReport.timeline.length > 0 && (
              <div id="timeline" className="scroll-mt-20">
                <ReportTimeline
                  events={activeReport.timeline}
                  onCitationClick={(cid) => onOpenCitations(cid)}
                />
              </div>
            )}

            {/* Standalone Comparison Tables */}
            {allTopTables.length > 0 && (
              <section id="comparison-tables" className="scroll-mt-20 space-y-5">
                {allTopTables.map((table) => (
                  <ComparisonTableView
                    key={table.id}
                    table={table}
                    onCitationClick={(cid) => onOpenCitations(cid)}
                  />
                ))}
              </section>
            )}

            {/* Structured Deep-Dive Sections */}
            <div className="space-y-6">
              {activeReport.sections.map((section, idx) => {
                const secCharts = section.chart_ids
                  .map((cid) => chartMap.get(cid))
                  .filter((c): c is NonNullable<typeof c> => Boolean(c));
                const secTables = section.table_ids
                  .map((tid) => tableMap.get(tid))
                  .filter((t): t is NonNullable<typeof t> => Boolean(t));

                return (
                  <article
                    key={section.id}
                    id={`sec-${section.id}`}
                    className="scroll-mt-20 bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-6 sm:p-8"
                  >
                    <div className="flex items-start justify-between gap-3 mb-4">
                      <div>
                        <span className="font-mono text-[11.5px] font-semibold text-[#1A73E8] uppercase tracking-wider">
                          Section {String(idx + 1).padStart(2, '0')}
                        </span>
                        <h2 className="font-display text-xl sm:text-[22px] font-bold text-slate-950 mt-1 leading-snug">
                          {section.heading}
                        </h2>
                      </div>

                      {section.citation_ids && section.citation_ids.length > 0 && (
                        <div className="flex items-center flex-wrap gap-1 shrink-0 pt-1">
                          {section.citation_ids.slice(0, 5).map((cid) => (
                            <button
                              key={cid}
                              type="button"
                              onClick={() => onOpenCitations(cid)}
                              className="inline-flex items-center justify-center min-w-[1.25rem] h-5 px-1 text-[11px] font-semibold font-mono rounded bg-blue-50 text-[#1A73E8] border border-blue-200/80 hover:bg-[#1A73E8] hover:text-white cursor-pointer"
                            >
                              {cid}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    {section.summary && (
                      <p className="text-[15px] font-medium text-slate-600 bg-slate-50/90 border border-slate-200/70 rounded-xl px-4 py-3 mb-5 leading-relaxed">
                        {section.summary}
                      </p>
                    )}

                    <MarkdownRenderer
                      content={section.body_markdown}
                      onCitationClick={(cid) => onOpenCitations(cid)}
                    />

                    {section.callout && (
                      <CalloutBox
                        callout={section.callout}
                        onCitationClick={(cid) => onOpenCitations(cid)}
                      />
                    )}

                    {/* Embedded Section Charts */}
                    {secCharts.length > 0 && (
                      <div className="mt-6 space-y-5">
                        {secCharts.map((ch) => (
                          <ReportChart
                            key={ch.id}
                            chart={ch}
                            onCitationClick={(cid) => onOpenCitations(cid)}
                          />
                        ))}
                      </div>
                    )}

                    {/* Embedded Section Tables */}
                    {secTables.length > 0 && (
                      <div className="mt-6 space-y-5">
                        {secTables.map((tb) => (
                          <ComparisonTableView
                            key={tb.id}
                            table={tb}
                            onCitationClick={(cid) => onOpenCitations(cid)}
                          />
                        ))}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>

            {/* Methodology & Limitations */}
            {activeReport.methodology_and_limitations && (
              <section className="bg-slate-50/90 rounded-2xl border border-slate-200/80 p-6">
                <div className="flex items-center gap-2 mb-2.5">
                  <FileText className="w-4 h-4 text-slate-500" />
                  <h2 className="font-display text-[14.5px] font-bold text-slate-800">
                    Methodology &amp; Limitations
                  </h2>
                </div>
                <p className="text-[13.5px] text-slate-600 leading-relaxed">
                  {activeReport.methodology_and_limitations}
                </p>
              </section>
            )}

            {/* Verified Sources Footer Grid */}
            {activeReport.sources.length > 0 && (
              <section
                id="sources-index"
                className="scroll-mt-20 bg-white rounded-2xl border border-slate-200/90 shadow-editorial p-6 sm:p-7"
              >
                <div className="flex items-center justify-between gap-2 mb-4">
                  <div className="flex items-center gap-2">
                    <BookOpen className="w-4 h-4 text-[#1A73E8]" />
                    <h2 className="font-display text-[16px] font-bold text-slate-900">
                      Citations &amp; Reference Index
                    </h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => onOpenCitations(null)}
                    className="text-[12.5px] font-medium text-[#1A73E8] hover:underline cursor-pointer"
                  >
                    Open full drawer →
                  </button>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {activeReport.sources.map((src) => (
                    <button
                      key={src.id}
                      type="button"
                      onClick={() => onOpenCitations(src.id)}
                      className="text-left p-3.5 rounded-xl border border-slate-200/80 hover:border-blue-200 hover:bg-blue-50/30 transition-all flex items-start gap-3 cursor-pointer"
                    >
                      <span className="inline-flex items-center justify-center min-w-[1.5rem] h-6 px-1.5 rounded-md bg-blue-50 text-[#1A73E8] font-mono text-[11px] font-bold shrink-0">
                        {src.id}
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="text-[13px] font-semibold text-slate-800 line-clamp-1">
                          {src.title}
                        </p>
                        <p className="text-[11.5px] text-slate-500 mt-0.5 flex items-center gap-1">
                          <span className="truncate">{extractDomain(src.url, src.domain)}</span>
                          <ExternalLink className="w-2.5 h-2.5 shrink-0 text-slate-400" />
                        </p>
                      </div>
                    </button>
                  ))}
                </div>
              </section>
            )}
          </div>

          {/* Floating Sticky Table of Contents (Desktop) */}
          <aside className="hidden xl:block sticky top-[84px]">
            <div className="bg-white rounded-2xl border border-slate-200/80 p-4 shadow-2xs">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 px-2 mb-2.5">
                On This Report
              </p>
              <nav className="space-y-0.5 max-h-[calc(100vh-220px)] overflow-y-auto">
                {tocItems.map((item) => {
                  const isCurrent = activeSectionId === item.id;
                  return (
                    <a
                      key={item.id}
                      href={`#${item.id}`}
                      className={cn(
                        'block px-2.5 py-1.5 rounded-lg text-[12.5px] leading-snug transition-colors',
                        isCurrent
                          ? 'bg-blue-50 text-[#1A73E8] font-semibold'
                          : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50',
                      )}
                    >
                      <span className="line-clamp-2">{item.label}</span>
                    </a>
                  );
                })}
              </nav>
            </div>
          </aside>
        </div>
      </div>

      {/* Sticky / Docked "Amend This Report" Bar */}
      <div
        className={cn(
          'fixed bottom-0 right-0 left-0 z-20 pointer-events-none px-4 sm:px-6 pb-4 transition-all duration-200',
          sidebarOpen && 'lg:left-[296px]',
        )}
      >
        <div className="max-w-[920px] mx-auto pointer-events-auto">
          <div className="bg-white/95 backdrop-blur-md rounded-2xl border border-slate-200/95 shadow-search p-3 sm:p-3.5">
            {/* Quick Amendment Suggestions */}
            <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-2 mb-2 border-b border-slate-100">
              <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider shrink-0 mr-1">
                Amend → v{(record.current_version || 1) + 1}:
              </span>
              {amendSuggestions.map((sug) => (
                <button
                  key={sug}
                  type="button"
                  onClick={() => setAmendText(sug)}
                  className="shrink-0 px-2.5 py-1 rounded-full text-[11.5px] font-medium bg-slate-50 hover:bg-blue-50 text-slate-600 hover:text-[#1A73E8] border border-slate-200/80 hover:border-blue-200 transition-colors cursor-pointer"
                >
                  {sug}
                </button>
              ))}
            </div>

            <form onSubmit={handleAmendSubmit} className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-xl bg-blue-50 text-[#1A73E8] flex items-center justify-center shrink-0">
                <Sparkles className="w-4 h-4" />
              </div>
              <input
                type="text"
                value={amendText}
                onChange={(e) => setAmendText(e.target.value)}
                disabled={amending}
                placeholder="Amend this report (e.g. “Add a 5-year DCF sensitivity table” or “Expand on 1963 Merger negotiations”)..."
                className="flex-1 bg-transparent text-[13.5px] text-slate-900 placeholder:text-slate-400 focus:outline-none min-w-0"
              />
              <button
                type="submit"
                disabled={!amendText.trim() || amending}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1A73E8] hover:bg-[#1557B0] text-white text-[13px] font-semibold shadow-xs disabled:opacity-45 transition-colors shrink-0 cursor-pointer"
              >
                {amending ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Amending...</span>
                  </>
                ) : (
                  <>
                    <span>Amend Report</span>
                    <Send className="w-3.5 h-3.5" />
                  </>
                )}
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
};
