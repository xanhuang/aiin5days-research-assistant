import React, { useEffect, useRef, useState } from 'react';
import {
  Activity,
  Brain,
  Check,
  ChevronDown,
  PanelLeft,
  Plus,
  Search,
  Sparkles,
  User,
} from 'lucide-react';
import { cn, type ResearcherProfile } from '@/utils/format';

export type ActiveTab = 'research' | 'observability';

interface TopNavProps {
  activeTab: ActiveTab;
  onTabChange: (tab: ActiveTab) => void;
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
  memoryCount: number;
  onOpenMemory: () => void;
  profiles: ResearcherProfile[];
  activeProfileId: string;
  onSelectProfile: (profileId: string) => void;
  onAddProfile: (label: string, role?: string) => void;
  onBrandClick: () => void;
  backendMode?: string;
}

export const TopNav: React.FC<TopNavProps> = ({
  activeTab,
  onTabChange,
  sidebarOpen,
  onToggleSidebar,
  memoryCount,
  onOpenMemory,
  profiles,
  activeProfileId,
  onSelectProfile,
  onAddProfile,
  onBrandClick,
  backendMode,
}) => {
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [addingProfile, setAddingProfile] = useState(false);
  const [newProfileName, setNewProfileName] = useState('');
  const [newProfileRole, setNewProfileRole] = useState('');
  const menuRef = useRef<HTMLDivElement>(null);

  const activeProfile =
    profiles.find((p) => p.id === activeProfileId) ??
    profiles[0] ?? { id: activeProfileId, label: activeProfileId };

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setProfileMenuOpen(false);
        setAddingProfile(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

  const handleCreateProfile = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newProfileName.trim()) return;
    onAddProfile(newProfileName.trim(), newProfileRole.trim() || 'Custom Workspace');
    setNewProfileName('');
    setNewProfileRole('');
    setAddingProfile(false);
    setProfileMenuOpen(false);
  };

  return (
    <header className="sticky top-0 z-30 h-15 bg-white/90 backdrop-blur-md border-b border-slate-200/90">
      <div className="h-full px-4 lg:px-6 flex items-center justify-between gap-3">
        {/* Left: Sidebar toggle + Brand */}
        <div className="flex items-center gap-2.5 min-w-0">
          <button
            type="button"
            onClick={onToggleSidebar}
            title={sidebarOpen ? 'Hide Research History' : 'Show Research History'}
            className={cn(
              'p-2 rounded-lg border transition-colors cursor-pointer',
              sidebarOpen
                ? 'bg-slate-100 text-slate-900 border-slate-200'
                : 'bg-white text-slate-600 border-transparent hover:bg-slate-100 hover:text-slate-900',
            )}
          >
            <PanelLeft className="w-4 h-4" />
          </button>

          <button
            type="button"
            onClick={onBrandClick}
            className="flex items-center gap-2.5 group cursor-pointer focus:outline-none"
          >
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-[#1A73E8] to-[#2563EB] flex items-center justify-center shadow-xs group-hover:shadow-sm transition-shadow">
              <Sparkles className="w-4 h-4 text-white" />
            </div>
            <div className="flex items-baseline gap-2 text-left">
              <span className="font-display font-bold text-[16px] tracking-tight text-slate-900">
                DeepResearch
              </span>
              <span className="hidden sm:inline-block text-[11px] font-medium px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 border border-slate-200/70">
                AI Research Assistant
              </span>
            </div>
          </button>
        </div>

        {/* Center: Segmented View Switcher */}
        <nav
          aria-label="Primary View"
          className="flex items-center bg-slate-100/90 p-1 rounded-xl border border-slate-200/80"
        >
          <button
            type="button"
            onClick={() => onTabChange('research')}
            className={cn(
              'flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-[13px] font-medium transition-all cursor-pointer',
              activeTab === 'research'
                ? 'bg-white text-slate-900 shadow-xs ring-1 ring-slate-200/70'
                : 'text-slate-600 hover:text-slate-900',
            )}
          >
            <Search className="w-3.5 h-3.5 text-[#1A73E8]" />
            <span>Research</span>
          </button>
          <button
            type="button"
            onClick={() => onTabChange('observability')}
            className={cn(
              'flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-[13px] font-medium transition-all cursor-pointer',
              activeTab === 'observability'
                ? 'bg-white text-slate-900 shadow-xs ring-1 ring-slate-200/70'
                : 'text-slate-600 hover:text-slate-900',
            )}
          >
            <Activity className="w-3.5 h-3.5 text-teal-600" />
            <span>Observability</span>
          </button>
        </nav>

        {/* Right: Memory Bank + Researcher Profile */}
        <div className="flex items-center gap-2">
          {backendMode === 'local' && (
            <span
              title="Connected to local dev server"
              className="hidden xl:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-amber-50 text-amber-700 border border-amber-200/80"
            >
              <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />
              Local Mode
            </span>
          )}

          <button
            type="button"
            onClick={onOpenMemory}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[13px] font-medium bg-white hover:bg-blue-50/70 text-slate-700 hover:text-[#1A73E8] border border-slate-200 hover:border-blue-200 transition-colors cursor-pointer"
            title="Inspect recalled Vertex AI Memory Bank preferences"
          >
            <Brain className="w-3.5 h-3.5 text-[#7C3AED]" />
            <span className="hidden md:inline">Memory Bank</span>
            <span className="inline-flex items-center justify-center min-w-[1.25rem] h-5 px-1.5 text-[11px] font-semibold font-mono rounded-full bg-violet-50 text-violet-700 border border-violet-200/70 tabular-nums">
              {memoryCount}
            </span>
          </button>

          {/* Researcher Profile Selector */}
          <div className="relative" ref={menuRef}>
            <button
              type="button"
              onClick={() => setProfileMenuOpen((v) => !v)}
              className="inline-flex items-center gap-2 pl-2 pr-2.5 py-1.5 rounded-full text-[13px] font-medium bg-white hover:bg-slate-50 text-slate-700 border border-slate-200 transition-colors cursor-pointer"
            >
              <span className="w-6 h-6 rounded-full bg-blue-50 text-[#1A73E8] border border-blue-200/80 flex items-center justify-center text-[11px] font-semibold">
                {activeProfile.label.slice(0, 1).toUpperCase()}
              </span>
              <span className="hidden sm:inline max-w-[130px] truncate">{activeProfile.label}</span>
              <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
            </button>

            {profileMenuOpen && (
              <div className="absolute right-0 mt-2 w-72 bg-white rounded-xl border border-slate-200 shadow-lg py-2 z-50 animate-fade-up">
                <div className="px-3.5 py-2 border-b border-slate-100">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Researcher Profile
                  </p>
                  <p className="text-[12px] text-slate-500 mt-0.5">
                    Isolates report history &amp; Memory Bank context per workspace.
                  </p>
                </div>

                <div className="py-1.5 max-h-60 overflow-y-auto">
                  {profiles.map((profile) => {
                    const selected = profile.id === activeProfileId;
                    return (
                      <button
                        key={profile.id}
                        type="button"
                        onClick={() => {
                          onSelectProfile(profile.id);
                          setProfileMenuOpen(false);
                        }}
                        className={cn(
                          'w-full px-3.5 py-2 flex items-center justify-between gap-2 text-left transition-colors cursor-pointer',
                          selected ? 'bg-blue-50/70' : 'hover:bg-slate-50',
                        )}
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div
                            className={cn(
                              'w-7 h-7 rounded-full flex items-center justify-center text-[12px] font-semibold shrink-0',
                              selected
                                ? 'bg-[#1A73E8] text-white'
                                : 'bg-slate-100 text-slate-600',
                            )}
                          >
                            <User className="w-3.5 h-3.5" />
                          </div>
                          <div className="min-w-0">
                            <p className="text-[13px] font-medium text-slate-900 truncate">
                              {profile.label}
                            </p>
                            <p className="text-[11px] text-slate-500 font-mono truncate">
                              {profile.id}
                            </p>
                          </div>
                        </div>
                        {selected && <Check className="w-4 h-4 text-[#1A73E8] shrink-0" />}
                      </button>
                    );
                  })}
                </div>

                <div className="border-t border-slate-100 pt-1.5 px-3">
                  {!addingProfile ? (
                    <button
                      type="button"
                      onClick={() => setAddingProfile(true)}
                      className="w-full flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-[12.5px] font-medium text-[#1A73E8] hover:bg-blue-50 transition-colors cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      New Researcher Profile
                    </button>
                  ) : (
                    <form onSubmit={handleCreateProfile} className="space-y-2 py-1.5">
                      <input
                        type="text"
                        value={newProfileName}
                        onChange={(e) => setNewProfileName(e.target.value)}
                        placeholder="Profile name (e.g. Macro Strategist)"
                        autoFocus
                        className="w-full px-2.5 py-1.5 text-[12.5px] rounded-lg border border-slate-200 focus:outline-none focus:border-[#1A73E8] focus:ring-2 focus:ring-blue-100"
                      />
                      <input
                        type="text"
                        value={newProfileRole}
                        onChange={(e) => setNewProfileRole(e.target.value)}
                        placeholder="Focus role (optional)"
                        className="w-full px-2.5 py-1.5 text-[12.5px] rounded-lg border border-slate-200 focus:outline-none focus:border-[#1A73E8] focus:ring-2 focus:ring-blue-100"
                      />
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => setAddingProfile(false)}
                          className="px-2.5 py-1 text-[12px] text-slate-600 hover:text-slate-900 cursor-pointer"
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          disabled={!newProfileName.trim()}
                          className="px-3 py-1 rounded-md text-[12px] font-medium bg-[#1A73E8] text-white hover:bg-[#1557B0] disabled:opacity-40 cursor-pointer"
                        >
                          Create
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
};
