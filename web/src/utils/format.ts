export const CHART_PALETTE = [
  '#2563EB', // Primary Blue
  '#0D9488', // Teal
  '#7C3AED', // Violet
  '#D97706', // Amber
  '#E11D48', // Rose
  '#0284C7', // Sky
  '#059669', // Emerald
];

export const DEFAULT_PROFILE_ID = 'default-researcher';
const PROFILES_STORAGE_KEY = 'deepresearch_profiles_v1';
const ACTIVE_PROFILE_STORAGE_KEY = 'deepresearch_active_profile_v1';

export interface ResearcherProfile {
  id: string;
  label: string;
  role?: string;
}

export const DEFAULT_PROFILES: ResearcherProfile[] = [
  { id: 'default-researcher', label: 'Default Researcher', role: 'General Analyst' },
  { id: 'equity-analyst', label: 'Equity Analyst', role: 'Financial & Valuation' },
  { id: 'policy-historian', label: 'Policy & History', role: 'Archival & Geopolitics' },
];

export function loadProfiles(): ResearcherProfile[] {
  try {
    const raw = localStorage.getItem(PROFILES_STORAGE_KEY);
    if (!raw) return DEFAULT_PROFILES;
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed) && parsed.length > 0) {
      return parsed;
    }
  } catch {
    // ignore storage errors
  }
  return DEFAULT_PROFILES;
}

export function saveProfiles(profiles: ResearcherProfile[]): void {
  try {
    localStorage.setItem(PROFILES_STORAGE_KEY, JSON.stringify(profiles));
  } catch {
    // ignore
  }
}

export function loadActiveProfileId(): string {
  try {
    return localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || DEFAULT_PROFILE_ID;
  } catch {
    return DEFAULT_PROFILE_ID;
  }
}

export function saveActiveProfileId(profileId: string): void {
  try {
    localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, profileId);
  } catch {
    // ignore
  }
}

export function slugifyProfileId(label: string): string {
  return (
    label
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 32) || `researcher-${Date.now().toString(36)}`
  );
}

export function formatDurationMs(ms?: number | null): string {
  if (ms === undefined || ms === null || Number.isNaN(ms)) return '—';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const mins = Math.floor(seconds / 60);
  const remSec = Math.round(seconds % 60);
  return `${mins}m ${remSec}s`;
}

export function formatCompactNumber(num?: number | null): string {
  if (num === undefined || num === null || Number.isNaN(num)) return '—';
  if (Math.abs(num) >= 1_000_000) {
    return `${(num / 1_000_000).toFixed(2)}M`;
  }
  if (Math.abs(num) >= 1_000) {
    return `${(num / 1_000).toFixed(1)}K`;
  }
  return num.toLocaleString();
}

export function formatCurrencyUsd(amount?: number | null): string {
  if (amount === undefined || amount === null || Number.isNaN(amount)) return '$0.00';
  if (amount > 0 && amount < 0.01) return `$${amount.toFixed(4)}`;
  return `$${amount.toFixed(2)}`;
}

export function formatRelativeTime(isoString?: string | null): string {
  if (!isoString) return '';
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  const diffMs = Date.now() - date.getTime();
  const diffSec = Math.floor(diffMs / 1000);
  if (diffSec < 10) return 'just now';
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

export function formatDateReadable(isoString?: string | null): string {
  if (!isoString) return '';
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

export function formatTimestampTime(isoString?: string | null): string {
  if (!isoString) return '';
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleTimeString('en-US', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function extractDomain(url?: string | null, fallback?: string): string {
  if (fallback && fallback.trim()) return fallback.replace(/^www\./, '');
  if (!url) return 'source';
  try {
    const u = new URL(url);
    return u.hostname.replace(/^www\./, '');
  } catch {
    return url.slice(0, 32);
  }
}

export function formatChartValue(value: unknown, unit?: string): string {
  if (value === null || value === undefined) return '—';
  const num = typeof value === 'number' ? value : Number(value);
  if (Number.isNaN(num)) return String(value);

  const formatted =
    Math.abs(num) >= 1000 && !unit?.includes('Year')
      ? num.toLocaleString('en-US', { maximumFractionDigits: 2 })
      : Number.isInteger(num)
        ? String(num)
        : num.toFixed(2).replace(/\.?0+$/, '');

  if (!unit) return formatted;
  const trimmed = unit.trim();
  if (trimmed === '%' || trimmed === 'pct') return `${formatted}%`;
  if (trimmed === '$' || trimmed === 'USD') return `$${formatted}`;
  if (trimmed.startsWith('$')) return `${trimmed}${formatted}`;
  if (trimmed.length <= 4 && !trimmed.includes(' ')) return `${formatted}${trimmed}`;
  return `${formatted} ${trimmed}`;
}

export function cn(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(' ');
}
