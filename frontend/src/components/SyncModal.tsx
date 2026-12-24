import { useState } from 'react';
import { CheckCircle2, Mail, RefreshCw, Sparkles, X } from 'lucide-react';
import type { AppConfig, SyncResult } from '../types';

interface Props {
  open: boolean;
  onClose: () => void;
  config: AppConfig | null;
  onSync: (payload: {
    start_date: string;
    end_date: string;
    category: 'all' | 'commute' | 'broadband';
    engine_mode: string;
  }) => Promise<SyncResult>;
}

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export function SyncModal({ open, onClose, config, onSync }: Props) {
  const today = new Date();
  const thirtyDaysAgo = new Date(today.getTime() - 30 * 86400_000);

  const [startDate, setStartDate] = useState(isoDate(thirtyDaysAgo));
  const [endDate, setEndDate] = useState(isoDate(today));
  const [category, setCategory] = useState<'all' | 'commute' | 'broadband'>('all');
  const [engineMode, setEngineMode] = useState<'rule' | 'hybrid' | 'ollama'>(
    config?.default_engine || 'rule'
  );
  const [activePreset, setActivePreset] = useState<string>('30d');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SyncResult | null>(null);

  if (!open) return null;

  const applyPreset = (id: string, days: number | 'month' | 'fy') => {
    setActivePreset(id);
    const now = new Date();
    if (days === 'month') {
      setStartDate(isoDate(new Date(now.getFullYear(), now.getMonth(), 1)));
      setEndDate(isoDate(now));
    } else if (days === 'fy') {
      const fyYear = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
      setStartDate(`${fyYear}-04-01`);
      setEndDate(isoDate(now));
    } else {
      setStartDate(isoDate(new Date(now.getTime() - days * 86400_000)));
      setEndDate(isoDate(now));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await onSync({
        start_date: startDate,
        end_date: endDate,
        category,
        engine_mode: config?.public_mode ? (config.default_engine || 'rule') : engineMode,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sync failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-slate-950/50 backdrop-blur-sm sm:p-4">
      <div className="w-full sm:max-w-md rounded-t-3xl sm:rounded-2xl border-t sm:border border-slate-200/80 bg-white shadow-2xl overflow-hidden dark:border-white/10 dark:bg-[#11141c] pb-[env(safe-area-inset-bottom)] sm:pb-0 max-h-[92dvh] overflow-y-auto">
        <div className="sm:hidden flex justify-center pt-2.5 pb-1">
          <span className="h-1 w-10 rounded-full bg-slate-300 dark:bg-white/20" />
        </div>
        {/* Top bar */}
        <div className="px-6 py-5 border-b border-slate-100 dark:border-white/[0.06] flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center dark:bg-indigo-500/15 dark:text-indigo-400">
              <Mail className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                Sync Gmail Receipts
              </h2>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Attachments &amp; official ride/bill emails
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-5">
          {/* Presets */}
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Quick range
            </div>
            <div className="grid grid-cols-4 gap-1.5 rounded-xl bg-slate-100/80 p-1 dark:bg-white/[0.04]">
              {[
                { id: '30d', label: '30 days', action: () => applyPreset('30d', 30) },
                { id: 'month', label: 'Month', action: () => applyPreset('month', 'month') },
                { id: '90d', label: '90 days', action: () => applyPreset('90d', 90) },
                { id: 'fy', label: 'Curr FY', action: () => applyPreset('fy', 'fy') },
              ].map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={p.action}
                  className={`rounded-lg py-1.5 text-xs font-medium transition ${
                    activePreset === p.id
                      ? 'bg-white text-slate-900 shadow-sm dark:bg-white/15 dark:text-white'
                      : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white'
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              From
              <input
                type="date"
                value={startDate}
                onChange={(e) => {
                  setStartDate(e.target.value);
                  setActivePreset('custom');
                }}
                required
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs font-medium text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-white/10 dark:bg-white/[0.04] dark:text-white"
              />
            </label>
            <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              To
              <input
                type="date"
                value={endDate}
                onChange={(e) => {
                  setEndDate(e.target.value);
                  setActivePreset('custom');
                }}
                required
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs font-medium text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-white/10 dark:bg-white/[0.04] dark:text-white"
              />
            </label>
          </div>

          <div className={config?.public_mode ? 'grid grid-cols-1 gap-3' : 'grid grid-cols-2 gap-3'}>
            <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Category
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value as 'all' | 'commute' | 'broadband')}
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs font-medium text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-white/10 dark:bg-white/[0.04] dark:text-white"
              >
                <option value="all">All receipts</option>
                <option value="commute">Commute only</option>
                <option value="broadband">Broadband only</option>
              </select>
            </label>
            {!config?.public_mode && (
              <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Extractor
                <select
                  value={engineMode}
                  onChange={(e) => setEngineMode(e.target.value as 'rule' | 'hybrid' | 'ollama')}
                  className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs font-medium text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-white/10 dark:bg-white/[0.04] dark:text-white"
                >
                  <option value="rule">Deterministic Rules</option>
                  {config?.engines.hybrid && <option value="hybrid">Smart Hybrid (LLM)</option>}
                  {config?.engines.ollama && <option value="ollama">Local Ollama</option>}
                </select>
              </label>
            )}
          </div>

          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300">
              {error}
            </div>
          )}

          {result && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/90 px-3.5 py-3 text-xs text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300 flex items-start gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-600 dark:text-emerald-400" />
              <div className="space-y-0.5">
                <div>
                  Found <strong>{result.discovered}</strong> receipt(s) · Saved{' '}
                  <strong>{result.saved}</strong> new · Skipped {result.skipped_cached} cached (
                  {result.duration_sec}s)
                </div>
                {((result.skipped_unrecognized || 0) > 0 || result.failed.length > 0) && (
                  <div className="text-[11px] text-emerald-700/90 dark:text-emerald-300/80">
                    {(result.skipped_unrecognized || 0) > 0 && (
                      <span>
                        Ignored {result.skipped_unrecognized} non-commute/broadband doc(s)
                      </span>
                    )}
                    {(result.skipped_unrecognized || 0) > 0 && result.failed.length > 0 && ' · '}
                    {result.failed.length > 0 && (
                      <span>{result.failed.length} could not be parsed</span>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-xs font-semibold text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:text-slate-300 dark:hover:bg-white/5"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={busy}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-xs font-semibold text-white shadow-sm shadow-indigo-500/25 hover:brightness-110 active:scale-[0.99] disabled:opacity-50"
            >
              {busy ? (
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              {busy ? 'Scanning Gmail...' : 'Start Sync'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
