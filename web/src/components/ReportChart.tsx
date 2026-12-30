import React, { useEffect, useMemo, useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { BarChart3, Lightbulb, LineChart as LineIcon, PieChart as PieIcon, TrendingUp } from 'lucide-react';
import type { ChartSpec, ChartType } from '@/types/research';
import { CHART_PALETTE, cn, formatChartValue } from '@/utils/format';

interface ReportChartProps {
  chart: ChartSpec;
  onCitationClick?: (id: number) => void;
}

interface CustomTooltipProps {
  active?: boolean;
  payload?: Array<{
    name?: string;
    value?: number | string;
    color?: string;
    dataKey?: string;
  }>;
  label?: string;
  unit?: string;
}

const EditorialTooltip: React.FC<CustomTooltipProps> = ({ active, payload, label, unit }) => {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div className="bg-white/98 backdrop-blur-xs border border-slate-200 rounded-xl shadow-lg px-3.5 py-2.5 text-[12.5px] min-w-[160px]">
      {label !== undefined && label !== '' && (
        <p className="font-semibold text-slate-900 mb-1.5 pb-1 border-b border-slate-100">
          {label}
        </p>
      )}
      <div className="space-y-1">
        {payload.map((entry, idx) => (
          <div key={`${entry.dataKey}-${idx}`} className="flex items-center justify-between gap-4">
            <span className="inline-flex items-center gap-1.5 text-slate-600">
              <span
                className="w-2.5 h-2.5 rounded-full shrink-0"
                style={{ backgroundColor: entry.color || CHART_PALETTE[idx % CHART_PALETTE.length] }}
              />
              <span className="truncate max-w-[150px]">{entry.name}</span>
            </span>
            <span className="font-mono font-semibold text-slate-900 tabular-nums">
              {formatChartValue(entry.value, unit)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

export const ReportChart: React.FC<ReportChartProps> = ({ chart, onCitationClick }) => {
  const [activeType, setActiveType] = useState<ChartType>(chart.chart_type);

  useEffect(() => {
    setActiveType(chart.chart_type);
  }, [chart.id, chart.chart_type]);

  const supportsToggle = useMemo(
    () => chart.chart_type === 'bar' || chart.chart_type === 'line' || chart.chart_type === 'area',
    [chart.chart_type],
  );

  const pieData = useMemo(() => {
    if (activeType !== 'pie' || chart.data.length === 0) return [];
    const valKey = chart.series[0]?.key || Object.keys(chart.data[0]).find((k) => k !== chart.x_key) || 'value';
    return chart.data
      .map((row, idx) => ({
        name: String(row[chart.x_key] ?? `Item ${idx + 1}`),
        value: Number(row[valKey]) || 0,
        color: CHART_PALETTE[idx % CHART_PALETTE.length],
      }))
      .filter((d) => d.value > 0);
  }, [activeType, chart]);

  if (!chart.data || chart.data.length === 0) return null;

  return (
    <figure className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial overflow-hidden flex flex-col">
      {/* Chart Header */}
      <div className="px-5 sm:px-6 pt-5 pb-3 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center flex-wrap gap-2">
            <h3 className="font-display text-[16px] font-semibold text-slate-900 leading-snug">
              {chart.title}
            </h3>
            {chart.unit && (
              <span className="px-2 py-0.5 rounded-md text-[11px] font-mono font-medium bg-slate-100 text-slate-600 border border-slate-200/70">
                {chart.unit}
              </span>
            )}
          </div>
          {chart.subtitle && (
            <p className="text-[13px] text-slate-500 mt-1 leading-snug">{chart.subtitle}</p>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {supportsToggle && (
            <div className="inline-flex items-center p-0.5 rounded-lg bg-slate-100 border border-slate-200/80">
              {(
                [
                  { type: 'bar' as ChartType, icon: BarChart3, label: 'Bar' },
                  { type: 'line' as ChartType, icon: LineIcon, label: 'Line' },
                  { type: 'area' as ChartType, icon: TrendingUp, label: 'Area' },
                ] as const
              ).map(({ type, icon: Icon, label }) => (
                <button
                  key={type}
                  type="button"
                  title={`${label} chart`}
                  onClick={() => setActiveType(type)}
                  className={cn(
                    'p-1.5 rounded-md transition-colors cursor-pointer',
                    activeType === type
                      ? 'bg-white text-[#1A73E8] shadow-2xs'
                      : 'text-slate-500 hover:text-slate-800',
                  )}
                >
                  <Icon className="w-3.5 h-3.5" />
                </button>
              ))}
            </div>
          )}

          {chart.chart_type === 'pie' && (
            <span className="p-1.5 rounded-lg bg-slate-100 text-slate-500">
              <PieIcon className="w-3.5 h-3.5" />
            </span>
          )}

          {chart.citation_ids && chart.citation_ids.length > 0 && (
            <div className="flex items-center gap-1">
              {chart.citation_ids.map((cid) => (
                <button
                  key={cid}
                  type="button"
                  onClick={() => onCitationClick?.(cid)}
                  className="inline-flex items-center justify-center min-w-[1.25rem] h-5 px-1 text-[11px] font-semibold font-mono rounded bg-blue-50 text-[#1A73E8] border border-blue-200/80 hover:bg-[#1A73E8] hover:text-white transition-colors cursor-pointer"
                >
                  {cid}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Chart Canvas */}
      <div className="px-3 sm:px-5 pt-2 pb-4 w-full h-[300px]">
        <ResponsiveContainer width="100%" height="100%">
          {activeType === 'bar' ? (
            <BarChart data={chart.data} margin={{ top: 10, right: 16, left: 4, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
              <XAxis
                dataKey={chart.x_key}
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={{ stroke: '#E2E8F0' }}
                tickLine={false}
              />
              <YAxis
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={false}
                tickLine={false}
                width={52}
              />
              <Tooltip
                cursor={{ fill: 'rgba(37, 99, 235, 0.05)' }}
                content={<EditorialTooltip unit={chart.unit} />}
              />
              {chart.series.length > 1 && (
                <Legend
                  iconType="circle"
                  iconSize={8}
                  wrapperStyle={{ fontSize: 12, paddingTop: 8, color: '#475569' }}
                />
              )}
              {chart.series.map((s, idx) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={s.label}
                  fill={s.color || CHART_PALETTE[idx % CHART_PALETTE.length]}
                  radius={[6, 6, 0, 0]}
                  maxBarSize={44}
                />
              ))}
            </BarChart>
          ) : activeType === 'line' ? (
            <LineChart data={chart.data} margin={{ top: 10, right: 16, left: 4, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
              <XAxis
                dataKey={chart.x_key}
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={{ stroke: '#E2E8F0' }}
                tickLine={false}
              />
              <YAxis
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={false}
                tickLine={false}
                width={52}
              />
              <Tooltip content={<EditorialTooltip unit={chart.unit} />} />
              {chart.series.length > 1 && (
                <Legend
                  iconType="circle"
                  iconSize={8}
                  wrapperStyle={{ fontSize: 12, paddingTop: 8, color: '#475569' }}
                />
              )}
              {chart.series.map((s, idx) => (
                <Line
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label}
                  stroke={s.color || CHART_PALETTE[idx % CHART_PALETTE.length]}
                  strokeWidth={2.5}
                  dot={{ r: 3.5, strokeWidth: 2, fill: '#FFFFFF' }}
                  activeDot={{ r: 5.5, strokeWidth: 0 }}
                />
              ))}
            </LineChart>
          ) : activeType === 'area' ? (
            <AreaChart data={chart.data} margin={{ top: 10, right: 16, left: 4, bottom: 8 }}>
              <defs>
                {chart.series.map((s, idx) => {
                  const color = s.color || CHART_PALETTE[idx % CHART_PALETTE.length];
                  return (
                    <linearGradient key={`grad-${s.key}`} id={`grad-${chart.id}-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor={color} stopOpacity={0.22} />
                      <stop offset="95%" stopColor={color} stopOpacity={0.01} />
                    </linearGradient>
                  );
                })}
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
              <XAxis
                dataKey={chart.x_key}
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={{ stroke: '#E2E8F0' }}
                tickLine={false}
              />
              <YAxis
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={false}
                tickLine={false}
                width={52}
              />
              <Tooltip content={<EditorialTooltip unit={chart.unit} />} />
              {chart.series.length > 1 && (
                <Legend
                  iconType="circle"
                  iconSize={8}
                  wrapperStyle={{ fontSize: 12, paddingTop: 8, color: '#475569' }}
                />
              )}
              {chart.series.map((s, idx) => {
                const color = s.color || CHART_PALETTE[idx % CHART_PALETTE.length];
                return (
                  <Area
                    key={s.key}
                    type="monotone"
                    dataKey={s.key}
                    name={s.label}
                    stroke={color}
                    strokeWidth={2.25}
                    fill={`url(#grad-${chart.id}-${s.key})`}
                  />
                );
              })}
            </AreaChart>
          ) : activeType === 'pie' ? (
            <PieChart>
              <Pie
                data={pieData}
                dataKey="value"
                nameKey="name"
                cx="50%"
                cy="48%"
                innerRadius={58}
                outerRadius={98}
                paddingAngle={2.5}
              >
                {pieData.map((entry, idx) => (
                  <Cell key={`cell-${idx}`} fill={entry.color} stroke="#FFFFFF" strokeWidth={2} />
                ))}
              </Pie>
              <Tooltip content={<EditorialTooltip unit={chart.unit} />} />
              <Legend
                iconType="circle"
                iconSize={8}
                wrapperStyle={{ fontSize: 12, color: '#475569' }}
              />
            </PieChart>
          ) : (
            <ComposedChart data={chart.data} margin={{ top: 10, right: 16, left: 4, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
              <XAxis
                dataKey={chart.x_key}
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={{ stroke: '#E2E8F0' }}
                tickLine={false}
              />
              <YAxis
                tick={{ fill: '#64748B', fontSize: 12 }}
                axisLine={false}
                tickLine={false}
                width={52}
              />
              <Tooltip content={<EditorialTooltip unit={chart.unit} />} />
              <Legend
                iconType="circle"
                iconSize={8}
                wrapperStyle={{ fontSize: 12, paddingTop: 8, color: '#475569' }}
              />
              {chart.series.map((s, idx) => {
                const color = s.color || CHART_PALETTE[idx % CHART_PALETTE.length];
                const seriesType = s.type || (idx === 0 ? 'bar' : 'line');
                if (seriesType === 'bar') {
                  return (
                    <Bar
                      key={s.key}
                      dataKey={s.key}
                      name={s.label}
                      fill={color}
                      radius={[5, 5, 0, 0]}
                      maxBarSize={40}
                    />
                  );
                }
                if (seriesType === 'area') {
                  return (
                    <Area
                      key={s.key}
                      type="monotone"
                      dataKey={s.key}
                      name={s.label}
                      stroke={color}
                      fill={color}
                      fillOpacity={0.14}
                      strokeWidth={2}
                    />
                  );
                }
                return (
                  <Line
                    key={s.key}
                    type="monotone"
                    dataKey={s.key}
                    name={s.label}
                    stroke={color}
                    strokeWidth={2.5}
                    dot={{ r: 3.5, fill: '#FFFFFF', strokeWidth: 2 }}
                  />
                );
              })}
            </ComposedChart>
          )}
        </ResponsiveContainer>
      </div>

      {/* Analytical Insight Footer */}
      {chart.insight && (
        <figcaption className="px-5 sm:px-6 py-3.5 bg-slate-50/80 border-t border-slate-100 flex items-start gap-2.5">
          <Lightbulb className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
          <p className="text-[13px] italic text-slate-600 leading-relaxed">{chart.insight}</p>
        </figcaption>
      )}
    </figure>
  );
};
