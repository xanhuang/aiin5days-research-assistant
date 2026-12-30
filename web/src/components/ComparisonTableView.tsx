import React, { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, ArrowUpDown, Search, Table2 } from 'lucide-react';
import type { ComparisonTable } from '@/types/research';
import { cn } from '@/utils/format';

interface ComparisonTableViewProps {
  table: ComparisonTable;
  onCitationClick?: (id: number) => void;
}

function parseSortableValue(val: string | number): number | string {
  if (typeof val === 'number') return val;
  const cleaned = String(val).replace(/[$,%+,]/g, '').trim();
  const multMatch = cleaned.match(/^(-?\d+(?:\.\d+)?)\s*([KMBT])$/i);
  if (multMatch) {
    const base = parseFloat(multMatch[1]);
    const suffix = multMatch[2].toUpperCase();
    const mult =
      suffix === 'T' ? 1e12 : suffix === 'B' ? 1e9 : suffix === 'M' ? 1e6 : 1e3;
    return base * mult;
  }
  const num = Number(cleaned);
  if (!Number.isNaN(num) && cleaned !== '') return num;
  return String(val).toLowerCase();
}

export const ComparisonTableView: React.FC<ComparisonTableViewProps> = ({
  table,
  onCitationClick,
}) => {
  const [sortCol, setSortCol] = useState<number | null>(null);
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [filterText, setFilterText] = useState('');

  const handleSort = (colIdx: number) => {
    if (sortCol === colIdx) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortCol(colIdx);
      setSortDir('asc');
    }
  };

  const processedRows = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    let rows = table.rows;
    if (q) {
      rows = rows.filter((row) =>
        row.some((cell) => String(cell ?? '').toLowerCase().includes(q)),
      );
    }
    if (sortCol !== null) {
      rows = [...rows].sort((a, b) => {
        const va = parseSortableValue(a[sortCol] ?? '');
        const vb = parseSortableValue(b[sortCol] ?? '');
        if (typeof va === 'number' && typeof vb === 'number') {
          return sortDir === 'asc' ? va - vb : vb - va;
        }
        return sortDir === 'asc'
          ? String(va).localeCompare(String(vb))
          : String(vb).localeCompare(String(va));
      });
    }
    return rows;
  }, [table.rows, filterText, sortCol, sortDir]);

  if (!table.columns.length) return null;

  return (
    <div className="bg-white rounded-2xl border border-slate-200/90 shadow-editorial overflow-hidden">
      <div className="px-5 sm:px-6 py-4 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-7 h-7 rounded-lg bg-slate-100 text-slate-600 flex items-center justify-center shrink-0">
            <Table2 className="w-3.5 h-3.5" />
          </div>
          <h3 className="font-display text-[15.5px] font-semibold text-slate-900 truncate">
            {table.title}
          </h3>
        </div>

        <div className="flex items-center gap-2.5">
          {table.rows.length >= 4 && (
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="Filter rows..."
                className="pl-7 pr-2.5 py-1 text-[12px] bg-slate-50 border border-slate-200 rounded-lg text-slate-700 placeholder:text-slate-400 focus:outline-none focus:bg-white focus:border-[#1A73E8] w-[150px]"
              />
            </div>
          )}

          {table.citation_ids && table.citation_ids.length > 0 && (
            <div className="flex items-center gap-1">
              {table.citation_ids.map((cid) => (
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

      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-slate-50/90 border-b border-slate-200/80">
              {table.columns.map((col, idx) => {
                const isSorted = sortCol === idx;
                return (
                  <th
                    key={`${table.id}-col-${idx}`}
                    onClick={() => handleSort(idx)}
                    className="px-5 py-3 text-[11.5px] font-semibold uppercase tracking-wider text-slate-500 hover:text-slate-900 select-none cursor-pointer whitespace-nowrap transition-colors"
                  >
                    <span className="inline-flex items-center gap-1.5">
                      <span>{col}</span>
                      {isSorted ? (
                        sortDir === 'asc' ? (
                          <ArrowUp className="w-3 h-3 text-[#1A73E8]" />
                        ) : (
                          <ArrowDown className="w-3 h-3 text-[#1A73E8]" />
                        )
                      ) : (
                        <ArrowUpDown className="w-3 h-3 text-slate-300" />
                      )}
                    </span>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-[13.5px]">
            {processedRows.map((row, rIdx) => (
              <tr
                key={`${table.id}-row-${rIdx}`}
                className="hover:bg-blue-50/35 transition-colors"
              >
                {table.columns.map((_, cIdx) => {
                  const val = row[cIdx] ?? '—';
                  const isNumericLike =
                    typeof val === 'number' ||
                    /^[-+$€£]?\d[\d,.]*%?([KMBT])?$/i.test(String(val).trim());
                  return (
                    <td
                      key={`${table.id}-cell-${rIdx}-${cIdx}`}
                      className={cn(
                        'px-5 py-3.5 text-slate-700 align-top',
                        cIdx === 0 && 'font-semibold text-slate-900',
                        isNumericLike && 'font-mono tabular-nums text-[13px]',
                      )}
                    >
                      {String(val)}
                    </td>
                  );
                })}
              </tr>
            ))}
            {processedRows.length === 0 && (
              <tr>
                <td
                  colSpan={table.columns.length}
                  className="px-5 py-6 text-center text-[13px] text-slate-400"
                >
                  No rows match “{filterText}”.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
