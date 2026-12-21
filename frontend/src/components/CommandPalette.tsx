import { useEffect, useMemo, useRef, useState } from 'react';
import {
  BadgePercent,
  BarChart3,
  Calendar,
  CarFront,
  FileArchive,
  LayoutDashboard,
  Moon,
  Receipt,
  RefreshCw,
  Router,
  Search,
  Settings,
  Sun,
  X,
} from 'lucide-react';

export interface CommandItem {
  id: string;
  label: string;
  group: string;
  hint?: string;
  icon: typeof Search;
  action: () => void;
}

interface Props {
  open: boolean;
  onClose: () => void;
  onNavigate: (tab: 'overview' | 'claims' | 'analytics' | 'settings') => void;
  onCategory: (cat: string) => void;
  onPreset: (preset: '30d' | 'month' | '90d' | 'fy' | '1y') => void;
  onSync: () => void;
  onExportZip: () => void;
  onToggleTheme: () => void;
  dark: boolean;
}

export function CommandPalette({
  open,
  onClose,
  onNavigate,
  onCategory,
  onPreset,
  onSync,
  onExportZip,
  onToggleTheme,
  dark,
}: Props) {
  const [query, setQuery] = useState('');
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setQuery('');
      setActiveIdx(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  const items: CommandItem[] = useMemo(
    () => [
      { id: 'sync', label: 'Sync Gmail Receipts', group: 'Actions', hint: 'S', icon: RefreshCw, action: onSync },
      { id: 'export', label: 'Export Claim Package (.zip)', group: 'Actions', hint: 'E', icon: FileArchive, action: onExportZip },
      { id: 'theme', label: dark ? 'Switch to Light Mode' : 'Switch to Dark Mode', group: 'Actions', icon: dark ? Sun : Moon, action: onToggleTheme },
      { id: 'nav-home', label: 'Go to Home Overview', group: 'Navigate', icon: LayoutDashboard, action: () => onNavigate('overview') },
      { id: 'nav-activity', label: 'Go to Activity Feed', group: 'Navigate', icon: Receipt, action: () => onNavigate('claims') },
      { id: 'nav-insights', label: 'Go to Spending Insights', group: 'Navigate', icon: BarChart3, action: () => onNavigate('analytics') },
      { id: 'nav-settings', label: 'Go to Settings & Privacy', group: 'Navigate', icon: Settings, action: () => onNavigate('settings') },
      { id: 'cat-commute', label: 'Filter: Commute Rides Only', group: 'Filter', icon: CarFront, action: () => { onCategory('commute'); onNavigate('claims'); } },
      { id: 'cat-broadband', label: 'Filter: Broadband Bills Only', group: 'Filter', icon: Router, action: () => { onCategory('broadband'); onNavigate('claims'); } },
      { id: 'cat-gst', label: 'Go to GST Breakdown & Insights', group: 'Filter', icon: BadgePercent, action: () => onNavigate('analytics') },
      { id: 'cat-all', label: 'Filter: Show All Receipts', group: 'Filter', icon: Receipt, action: () => onCategory('all') },
      { id: 'p-30d', label: 'Date Range: Last 30 Days', group: 'Range', icon: Calendar, action: () => onPreset('30d') },
      { id: 'p-month', label: 'Date Range: This Month', group: 'Range', icon: Calendar, action: () => onPreset('month') },
      { id: 'p-fy', label: 'Date Range: Current Financial Year', group: 'Range', icon: Calendar, action: () => onPreset('fy') },
    ],
    [dark, onCategory, onExportZip, onNavigate, onPreset, onSync, onToggleTheme]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (i) => i.label.toLowerCase().includes(q) || i.group.toLowerCase().includes(q)
    );
  }, [items, query]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  if (!open) return null;

  const run = (item: CommandItem) => {
    item.action();
    onClose();
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      onClose();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIdx((i) => Math.min(filtered.length - 1, i + 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIdx((i) => Math.max(0, i - 1));
    } else if (e.key === 'Enter' && filtered[activeIdx]) {
      e.preventDefault();
      run(filtered[activeIdx]);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] sm:pt-[16vh] px-4">
      <div
        className="fixed inset-0 bg-slate-950/45 backdrop-blur-sm"
        onClick={onClose}
      />
      <div
        onKeyDown={handleKeyDown}
        className="relative z-10 w-full max-w-lg rounded-2xl border border-black/10 dark:border-white/10 bg-white dark:bg-[#12151c] shadow-2xl overflow-hidden animate-fade-up"
      >
        <div className="flex items-center gap-3 px-4 py-3.5 border-b border-black/[0.06] dark:border-white/[0.07]">
          <Search className="h-4 w-4 text-slate-400 shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Type a command or jump to…"
            className="flex-1 bg-transparent text-sm text-[#0d1117] dark:text-white placeholder:text-slate-400 focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-white/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-80 overflow-y-auto p-2">
          {filtered.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-400">
              No matching commands.
            </div>
          ) : (
            filtered.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onMouseEnter={() => setActiveIdx(idx)}
                onClick={() => run(item)}
                className={`w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-left text-xs font-medium transition ${
                  idx === activeIdx
                    ? 'bg-[#0d1117] text-white dark:bg-white dark:text-[#0d1117]'
                    : 'text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-white/5'
                }`}
              >
                <item.icon className="h-4 w-4 shrink-0 opacity-80" />
                <span className="flex-1 truncate">{item.label}</span>
                <span
                  className={`text-[10px] font-mono ${
                    idx === activeIdx ? 'opacity-70' : 'text-slate-400'
                  }`}
                >
                  {item.group}
                </span>
              </button>
            ))
          )}
        </div>

        <div className="px-4 py-2 border-t border-black/[0.05] dark:border-white/[0.06] flex items-center justify-between text-[10px] text-slate-400">
          <span>↑↓ navigate · ↵ select · esc close</span>
          <span className="font-mono">⌘K</span>
        </div>
      </div>
    </div>
  );
}
