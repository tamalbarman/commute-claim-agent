import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  ArrowRight,
  BadgePercent,
  BarChart3,
  CarFront,
  CheckCircle2,
  ChevronRight,
  Circle,
  Copy,
  Download,
  ExternalLink,
  FileArchive,
  FileSpreadsheet,
  FileText,
  LayoutDashboard,
  Lock,
  LogOut,
  MapPin,
  Maximize2,
  MessageSquareWarning,
  Moon,
  ReceiptIndianRupee,
  RefreshCw,
  RotateCcw,
  Router,
  Search,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Trash2,
  TrendingDown,
  TrendingUp,
  Upload,
  X,
} from 'lucide-react';
import { api } from './api';
import { buildDiagnosticsText, claimNeedsReview, FEEDBACK_FORM_URL, isEmailRenderedReceipt } from './feedback';
import { BrandLogo } from './components/BrandLogo';
import { DatePresetTabs } from './components/DatePresetTabs';
import { CommandPalette } from './components/CommandPalette';
import { LegalModal, type LegalTab } from './components/LegalModal';
import { LoginGate } from './components/LoginGate';
import { ReceiptDrawer } from './components/ReceiptDrawer';
import { SeasonAmbient } from './components/SeasonAmbient';
import { SyncModal } from './components/SyncModal';
import { resolveSeason, SEASONS, type SeasonId, type SeasonPref } from './season';
import type { AppConfig, AuthState, ClaimRow, ClaimsResponse, SyncResult, TrashItem } from './types';

function formatINRParts(value: number): { whole: string; frac: string } {
  const num = Number.isFinite(value) ? value : 0;
  const [w, f] = num.toFixed(2).split('.');
  const formattedWhole = new Intl.NumberFormat('en-IN').format(Number(w));
  return { whole: `₹${formattedWhole}`, frac: `.${f}` };
}

function formatINR(value: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(value || 0);
}

function formatMonthLabel(ym: string): string {
  if (!/^\d{4}-\d{2}$/.test(ym)) return ym || 'Other';
  const [y, m] = ym.split('-').map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
}

function defaultStartISO(): string {
  const d = new Date();
  d.setFullYear(d.getFullYear() - 1);
  return d.toISOString().slice(0, 10);
}

function todayISO(): string {
  return new Date().toISOString().slice(0, 10);
}

function formatTodayLabel(): string {
  return new Date().toLocaleDateString('en-IN', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

function formatFriendlyDate(iso: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

function formatLastSignIn(prevIso: string | null): string {
  if (!prevIso) return 'First sign-in';
  const prev = new Date(prevIso);
  if (Number.isNaN(prev.getTime())) return 'First sign-in';
  const now = new Date();
  const timeStr = prev.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
  const sameDay = prev.toDateString() === now.toDateString();
  if (sameDay) return `Today, ${timeStr}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (prev.toDateString() === yesterday.toDateString()) return `Yesterday, ${timeStr}`;
  const dateStr = prev.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  return `${dateStr}, ${timeStr}`;
}

const CHART_COLORS = ['#0d1117', '#10b981', '#6366f1', '#f59e0b', '#0ea5e9', '#ec4899'];

type NavTab = 'overview' | 'claims' | 'analytics' | 'settings';
type ChartView = 'area' | 'bar';
type DatePreset = '30d' | 'month' | '90d' | 'fy' | '1y';

export default function App() {
  const [themeMode, setThemeMode] = useState<'system' | 'light' | 'dark'>(
    () => (localStorage.getItem('commutekit_theme') as 'system' | 'light' | 'dark') || 'system'
  );
  const [systemDark, setSystemDark] = useState(
    () => window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false
  );
  const dark = themeMode === 'system' ? systemDark : themeMode === 'dark';
  const setDark = (val: boolean | ((prev: boolean) => boolean)) => {
    const next = typeof val === 'function' ? val(dark) : val;
    setThemeMode(next ? 'dark' : 'light');
  };
  const [seasonPref, setSeasonPref] = useState<SeasonPref>(
    () => (localStorage.getItem('commutekit_season') as SeasonPref) || 'auto'
  );
  const activeSeason: SeasonId = resolveSeason(seasonPref);
  const seasonMeta = SEASONS[activeSeason];
  const [activeNav, setActiveNav] = useState<NavTab>('overview');
  const [chartView, setChartView] = useState<ChartView>('area');
  const [datePreset, setDatePreset] = useState<DatePreset>('1y');
  const [booting, setBooting] = useState(true);
  const [bootElapsed, setBootElapsed] = useState(0);
  const [bootError, setBootError] = useState<string | null>(null);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState(false);
  const [showLanding, setShowLanding] = useState(() => {
    const qs = new URLSearchParams(window.location.search);
    if (qs.get('app') === '1') return false;
    if (qs.get('landing') === '1') return true;
    return localStorage.getItem('commutekit_local_entered') !== '1';
  });

  const [data, setData] = useState<ClaimsResponse | null>(null);
  const [loadingClaims, setLoadingClaims] = useState(false);
  const [syncOpen, setSyncOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [activeClaim, setActiveClaim] = useState<ClaimRow | null>(null);
  const [legalTab, setLegalTab] = useState<LegalTab | null>(null);
  const [deletingAccount, setDeletingAccount] = useState(false);
  const [trashItems, setTrashItems] = useState<TrashItem[]>([]);
  const [retentionDays, setRetentionDays] = useState(30);
  const [exportBusy, setExportBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [undoIds, setUndoIds] = useState<string[] | null>(null);
  const [needsReviewOnly, setNeedsReviewOnly] = useState(false);
  const [diagCopied, setDiagCopied] = useState(false);
  const [lastSignInLabel, setLastSignInLabel] = useState<string>('First sign-in');
  const toastTimerRef = useRef<number | null>(null);

  // Filters
  const [startDate, setStartDate] = useState(defaultStartISO());
  const [endDate, setEndDate] = useState(todayISO());
  const [category, setCategory] = useState('all');
  const [provider, setProvider] = useState('all');
  const [direction, setDirection] = useState('all');
  const [scheduleMode, setScheduleMode] = useState('office_days');
  const [pickup, setPickup] = useState('');
  const [drop, setDrop] = useState('');
  const [search, setSearch] = useState('');

  // Selection
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const uploadInputRef = useRef<HTMLInputElement>(null);

  // Live OS/browser dark-mode listener
  useEffect(() => {
    const mq = window.matchMedia?.('(prefers-color-scheme: dark)');
    if (!mq) return;
    const onChange = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark);
    localStorage.setItem('commutekit_theme', themeMode);
  }, [dark, themeMode]);

  useEffect(() => {
    document.documentElement.setAttribute('data-season', activeSeason);
    localStorage.setItem('commutekit_season', seasonPref);
  }, [activeSeason, seasonPref]);

  useEffect(() => {
    if (!auth?.authenticated) return;
    try {
      const prev = localStorage.getItem('commutekit_last_login');
      const recordedThisSession = sessionStorage.getItem('commutekit_login_recorded') === '1';
      if (!recordedThisSession) {
        setLastSignInLabel(formatLastSignIn(prev));
        localStorage.setItem('commutekit_last_login', new Date().toISOString());
        sessionStorage.setItem('commutekit_login_recorded', '1');
      } else if (prev) {
        setLastSignInLabel(formatLastSignIn(prev));
      }
    } catch {
      // storage unavailable
    }
  }, [auth?.authenticated]);

  // Global Cmd+K / Ctrl+K command palette shortcut
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const err = params.get('auth_error');
    if (err === 'gmail_scope_required') {
      setAuthError(
        'Please grant read-only Gmail access on the Google consent screen (check the box to view your email messages) and try again.'
      );
    } else if (err === 'invalid_state') {
      setAuthError('Your sign-in session expired or could not be verified. Please try again.');
    } else if (err) {
      setAuthError(err);
    }
  }, []);

  const showToast = (msg: string, restoreIds?: string[]) => {
    setToast(msg);
    setUndoIds(restoreIds && restoreIds.length ? restoreIds : null);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null);
      setUndoIds(null);
    }, restoreIds && restoreIds.length ? 6500 : 4000);
  };

  const bootApp = useCallback(async () => {
    setBooting(true);
    setBootError(null);
    setBootElapsed(0);
    try {
      const [cfg, me] = await Promise.all([api.getConfig(), api.getMe()]);
      setConfig(cfg);
      setAuth(me);
      setAuthError((prev) => (prev?.includes('Unable to reach') ? null : prev));
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Unable to reach API server';
      setBootError(msg);
      setAuthError(msg);
    } finally {
      setBooting(false);
    }
  }, []);

  useEffect(() => {
    bootApp();
  }, [bootApp]);

  useEffect(() => {
    if (!booting) return;
    const t = window.setInterval(() => setBootElapsed((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [booting]);

  const fetchClaims = useCallback(async () => {
    if (!auth) return;
    if (config?.public_mode && !auth.authenticated) return;
    setLoadingClaims(true);
    try {
      const res = await api.getClaims({
        start_date: startDate,
        end_date: endDate,
        category,
        provider,
        direction,
        schedule_mode: scheduleMode,
        pickup,
        drop,
        search,
      });
      setData(res);
      setSelectedIds(new Set());
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Failed to load claims';
      if (msg.includes('(401)') || msg.toLowerCase().includes('authentication required')) {
        redirectToLanding('Your session expired. Please sign in again.');
        return;
      }
      showToast(msg);
    } finally {
      setLoadingClaims(false);
    }
  }, [auth, config, startDate, endDate, category, provider, direction, scheduleMode, pickup, drop, search]);

  const fetchTrash = useCallback(async () => {
    if (!auth) return;
    if (config?.public_mode && !auth.authenticated) return;
    try {
      const res = await api.getTrash();
      setTrashItems(res.items || []);
      setRetentionDays(res.retention_days || 30);
    } catch {
      // ignore if API not reachable yet
    }
  }, [auth, config]);

  useEffect(() => {
    fetchClaims();
    fetchTrash();
  }, [fetchClaims, fetchTrash]);

  const handleSignIn = async () => {
    setSigningIn(true);
    try {
      const { auth_url } = await api.getLoginUrl();
      window.location.href = auth_url;
    } catch (e) {
      setAuthError(e instanceof Error ? e.message : 'Failed to start OAuth login');
      setSigningIn(false);
    }
  };

  const redirectToLanding = useCallback((message?: string) => {
    localStorage.removeItem('commutekit_local_entered');
    try {
      sessionStorage.removeItem('commutekit_login_recorded');
    } catch {
      // ignore
    }
    setAuth({ authenticated: false, public_mode: Boolean(config?.public_mode), user: null });
    setData(null);
    setTrashItems([]);
    setSelectedIds(new Set());
    setActiveClaim(null);
    setActiveNav('overview');
    setShowLanding(true);
    if (window.location.search) {
      window.history.replaceState({}, '', window.location.pathname);
    }
    if (message) setAuthError(message);
  }, [config?.public_mode]);

  // Automatic idle-session timeout (resets on click, key, or scroll)
  useEffect(() => {
    if (!auth?.authenticated) return;
    const idleMs = Math.max(60_000, (auth.idle_timeout_min || 60) * 60_000);
    let timer = window.setTimeout(async () => {
      try {
        await api.logout();
      } catch {
        // ignore network error on expiry
      }
      redirectToLanding('Your session expired due to inactivity. Please sign in again.');
    }, idleMs);

    const reset = () => {
      clearTimeout(timer);
      timer = window.setTimeout(async () => {
        try {
          await api.logout();
        } catch {
          // ignore
        }
        redirectToLanding('Your session expired due to inactivity. Please sign in again.');
      }, idleMs);
    };

    const events = ['pointerdown', 'keydown', 'scroll'];
    events.forEach((ev) => window.addEventListener(ev, reset, { passive: true }));
    return () => {
      clearTimeout(timer);
      events.forEach((ev) => window.removeEventListener(ev, reset));
    };
  }, [auth?.authenticated, auth?.idle_timeout_min, redirectToLanding]);

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // still clear client state & return to landing page
    }
    redirectToLanding();
  };

  const handleDeleteAccount = async () => {
    const confirmed = window.confirm(
      'Permanently delete all your stored receipts, claim history, and revoke Google access? This cannot be undone.'
    );
    if (!confirmed) return;
    setDeletingAccount(true);
    try {
      await api.deleteAccount();
      redirectToLanding('Your account data has been deleted and Google access revoked.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Account deletion failed');
    } finally {
      setDeletingAccount(false);
    }
  };

  const handleSync = async (payload: {
    start_date: string;
    end_date: string;
    category: 'all' | 'commute' | 'broadband';
    engine_mode: string;
  }): Promise<SyncResult> => {
    const res = await api.syncGmail(payload);
    const datesChanged = payload.start_date !== startDate || payload.end_date !== endDate;
    if (datesChanged) {
      setStartDate(payload.start_date);
      setEndDate(payload.end_date);
    } else {
      await fetchClaims();
    }
    showToast(`Synced Gmail · ${res.saved} new claim(s)`);
    return res;
  };

  const handleUploadChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    try {
      const res = await api.uploadFiles(files, config?.default_engine);
      showToast(`Uploaded ${files.length} file(s) · ${res.saved} new`);
      await fetchClaims();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      if (uploadInputRef.current) uploadInputRef.current.value = '';
    }
  };

  const claims = data?.claims || [];
  const needsReviewCount = useMemo(
    () => claims.filter((c) => claimNeedsReview(c)).length,
    [claims]
  );
  const displayedClaims = useMemo(
    () => (needsReviewOnly ? claims.filter((c) => claimNeedsReview(c)) : claims),
    [claims, needsReviewOnly]
  );
  const allSelected = claims.length > 0 && selectedIds.size === claims.length;

  const groupedClaims = useMemo(() => {
    const map = new Map<string, { label: string; total: number; items: ClaimRow[] }>();
    for (const c of displayedClaims) {
      const ym = c.claim_date.slice(0, 7) || 'other';
      let group = map.get(ym);
      if (!group) {
        group = { label: formatMonthLabel(ym), total: 0, items: [] };
        map.set(ym, group);
      }
      group.total += c.amount_inr;
      group.items.push(c);
    }
    return Array.from(map.entries()).map(([key, g]) => ({ key, ...g }));
  }, [displayedClaims]);

  const toggleAll = () => {
    if (allSelected) setSelectedIds(new Set());
    else setSelectedIds(new Set(claims.map((c) => c.id)));
  };

  const toggleOne = (id: string) => {
    const next = new Set(selectedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelectedIds(next);
  };

  const selectedTotal = useMemo(
    () => claims.filter((c) => selectedIds.has(c.id)).reduce((sum, c) => sum + c.amount_inr, 0),
    [claims, selectedIds]
  );

  const activeFilterCount = [
    provider !== 'all',
    direction !== 'all',
    scheduleMode !== 'all',
    pickup.trim() !== '',
    drop.trim() !== '',
  ].filter(Boolean).length;

  const handleDeleteClaims = async (ids: string[]) => {
    if (!ids.length) return;
    try {
      const res = await api.deleteClaims(ids);
      showToast(
        `Moved ${res.deleted} receipt(s) to Recycle Bin`,
        ids
      );
      setSelectedIds(new Set());
      await Promise.all([fetchClaims(), fetchTrash()]);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Delete failed');
    }
  };

  const handleUpdateClaim = async (
    id: string,
    payload: { provider?: string; category?: string; pickup?: string; drop?: string }
  ) => {
    try {
      await api.updateClaim(id, payload);
      showToast('Updated receipt details');
      await fetchClaims();
      setActiveClaim((prev) => (prev && prev.id === id ? { ...prev, ...payload } : prev));
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Update failed');
      throw err;
    }
  };

  const handleBulkDelete = async () => {
    const ids = Array.from(selectedIds);
    if (!ids.length) return;
    await handleDeleteClaims(ids);
  };

  const handleRestoreClaims = async (ids: string[]) => {
    try {
      const res = await api.restoreClaims(ids);
      showToast(`Restored ${res.restored} receipt(s)`);
      await Promise.all([fetchClaims(), fetchTrash()]);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Restore failed');
    }
  };

  const handlePurgeClaims = async (ids: string[] = []) => {
    const label = ids.length ? 'this receipt' : `all ${trashItems.length} receipt(s) in the Recycle Bin`;
    if (!window.confirm(`Permanently delete ${label}? This cannot be undone.`)) return;
    try {
      const res = await api.purgeClaims(ids);
      showToast(`Permanently deleted ${res.purged} receipt(s)`);
      await fetchTrash();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Permanent delete failed');
    }
  };

  const handleExport = async (fmt: 'zip' | 'xlsx' | 'csv' | 'pdf') => {
    setExportBusy(fmt);
    try {
      await api.exportPackage(fmt, {
        start_date: startDate,
        end_date: endDate,
        claim_ids: Array.from(selectedIds),
        category,
        provider,
        pickup,
        drop,
        schedule_mode: scheduleMode,
        direction,
        search,
      });
      showToast(`Downloaded ${fmt.toUpperCase()} export`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Export failed');
    } finally {
      setExportBusy(null);
    }
  };

  const applyDatePreset = (preset: DatePreset) => {
    setDatePreset(preset);
    const now = new Date();
    const toISO = (d: Date) => d.toISOString().slice(0, 10);
    setEndDate(toISO(now));
    if (preset === '30d') {
      setStartDate(toISO(new Date(now.getTime() - 30 * 86400_000)));
    } else if (preset === '90d') {
      setStartDate(toISO(new Date(now.getTime() - 90 * 86400_000)));
    } else if (preset === 'month') {
      setStartDate(toISO(new Date(now.getFullYear(), now.getMonth(), 1)));
    } else if (preset === 'fy') {
      const fyYear = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
      setStartDate(`${fyYear}-04-01`);
    } else {
      const y = new Date(now);
      y.setFullYear(y.getFullYear() - 1);
      setStartDate(toISO(y));
    }
  };

  const resetFilters = () => {
    applyDatePreset('1y');
    setCategory('all');
    setProvider('all');
    setDirection('all');
    setScheduleMode('office_days');
    setPickup('');
    setDrop('');
    setSearch('');
  };

  const insightsMetrics = useMemo(() => {
    const cgst = claims.reduce((s, c) => s + (c.cgst_inr || 0), 0);
    const sgst = claims.reduce((s, c) => s + (c.sgst_inr || 0), 0);
    const igst = claims.reduce((s, c) => s + (c.igst_inr || 0), 0);
    const commuteCount = claims.filter((c) => c.category === 'commute').length;
    const broadbandCount = claims.filter((c) => c.category === 'broadband').length;
    const topProvider = data?.charts.by_provider[0] || null;
    const peakMonth =
      data?.charts.monthly.reduce(
        (best, cur) => (!best || cur.total > best.total ? cur : best),
        null as { month: string; commute: number; broadband: number; total: number } | null
      ) || null;
    const totalSpend = data?.summary.total_spend || 0;
    const gstTotal = data?.summary.gst_total || 0;
    const gstRate = totalSpend > 0 ? ((gstTotal / totalSpend) * 100).toFixed(1) : '0.0';
    const topMerchantShare =
      topProvider && totalSpend > 0 ? Math.round((topProvider.amount / totalSpend) * 100) : 0;
    const weekdayData = data?.charts.by_weekday || [];
    const peakDay =
      weekdayData.reduce(
        (best, cur) => (!best || cur.amount > best.amount ? cur : best),
        null as { day: string; amount: number; count: number } | null
      ) || null;
    const topRoutes = data?.charts.by_route || [];
    const topRoute = topRoutes[0] || null;
    const deltaPct = data?.summary.delta_pct ?? null;
    const prevTotal = data?.summary.prev_total_spend ?? 0;
    return {
      cgst,
      sgst,
      igst,
      commuteCount,
      broadbandCount,
      topProvider,
      peakMonth,
      gstRate,
      topMerchantShare,
      weekdayData,
      peakDay,
      topRoutes,
      topRoute,
      deltaPct,
      prevTotal,
    };
  }, [claims, data]);

  if (booting) {
    const statusText =
      bootElapsed < 3
        ? 'Loading workspace…'
        : bootElapsed < 10
        ? 'Connecting to CommuteKit server…'
        : 'Waking up cloud server — this only happens after idle time…';
    return (
      <div className="min-h-screen season-canvas flex items-center justify-center px-6">
        <div className="flex flex-col items-center text-center max-w-xs w-full animate-fade-up">
          <div className="relative">
            <span className="absolute -inset-3 rounded-[26px] bg-emerald-500/15 blur-xl animate-pulse" />
            <img
              src="/icon.png"
              alt="CommuteKit"
              className="relative h-14 w-14 rounded-2xl shadow-xl ring-1 ring-black/5 dark:ring-white/10 object-cover animate-float"
            />
          </div>
          <div className="mt-5 text-[15px] font-bold tracking-tight text-[#0d1117] dark:text-white">
            CommuteKit
          </div>
          <div className="mt-3 h-1 w-44 rounded-full bg-slate-200/80 dark:bg-white/10 overflow-hidden">
            <div className="boot-progress-bar h-full w-1/2 rounded-full bg-emerald-500" />
          </div>
          <p className="mt-3 text-xs font-medium text-slate-500 dark:text-slate-400 transition-all">
            {statusText}
          </p>
          {bootElapsed >= 10 && (
            <span className="mt-1.5 text-[10px] font-mono text-slate-400 tabular-nums">
              {bootElapsed}s elapsed
            </span>
          )}
        </div>
      </div>
    );
  }

  if (bootError && !config) {
    return (
      <div className="min-h-screen season-canvas flex items-center justify-center px-6">
        <div className="fintech-card max-w-sm w-full p-7 text-center space-y-4 animate-fade-up">
          <img
            src="/icon.png"
            alt="CommuteKit"
            className="h-12 w-12 rounded-2xl mx-auto shadow-md object-cover"
          />
          <div>
            <h1 className="text-base font-bold text-[#0d1117] dark:text-white">
              Connection taking too long
            </h1>
            <p className="mt-1.5 text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
              {bootError}
            </p>
          </div>
          <button
            type="button"
            onClick={bootApp}
            className="fintech-pill-primary w-full justify-center"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Retry Connection
          </button>
        </div>
      </div>
    );
  }

  if (config?.public_mode ? !auth?.authenticated : !auth?.authenticated && showLanding) {
    return (
      <LoginGate
        onSignIn={handleSignIn}
        loading={signingIn}
        oauthConfigured={Boolean(config?.oauth_configured)}
        error={authError}
        onContinueLocal={
          !config?.public_mode
            ? () => {
                localStorage.setItem('commutekit_local_entered', '1');
                setShowLanding(false);
              }
            : undefined
        }
      />
    );
  }

  const summary = data?.summary || {
    total_spend: 0,
    commute_spend: 0,
    broadband_spend: 0,
    gst_total: 0,
    avg_claim: 0,
    claim_count: 0,
  };

  const totalParts = formatINRParts(summary.total_spend);
  const commutePct = summary.total_spend
    ? Math.round((summary.commute_spend / summary.total_spend) * 100)
    : 0;
  const broadbandPct = summary.total_spend ? 100 - commutePct : 0;

  const navItems: { id: NavTab; label: string; icon: typeof LayoutDashboard }[] = [
    { id: 'overview', label: 'Home', icon: LayoutDashboard },
    { id: 'claims', label: 'Activity', icon: ReceiptIndianRupee },
    { id: 'analytics', label: 'Insights', icon: BarChart3 },
    { id: 'settings', label: 'Settings', icon: Settings },
  ];

  const greetingName = auth?.user?.name?.split(' ')[0] || 'Welcome back';

  return (
    <div className="min-h-screen season-canvas flex flex-col overflow-x-hidden relative transition-colors duration-500">
      {/* Living 4-season ambient animation (snow / blossom petals / sun-motes / autumn leaves) */}
      <SeasonAmbient season={activeSeason} />

      <input
        ref={uploadInputRef}
        type="file"
        multiple
        accept=".pdf,.txt"
        onChange={handleUploadChange}
        className="hidden"
      />

      {/* Single-Row Floating Glass Navbar (Apple / Linear style) */}
      <header className="sticky top-0 z-30 bg-white/80 dark:bg-[#0d121d]/80 backdrop-blur-xl border-b border-slate-900/[0.06] dark:border-white/[0.08]">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 h-14 sm:h-16 flex items-center justify-between gap-3">
          {/* Left: Brand */}
          <button
            type="button"
            onClick={() => setActiveNav('overview')}
            className="flex items-center gap-2 shrink-0"
          >
            <img
              src="/icon.png"
              alt="CommuteKit"
              className="h-7 w-7 sm:h-8 sm:w-8 rounded-lg sm:rounded-xl shadow-sm object-cover"
            />
            <span className="text-[15px] font-bold tracking-tight text-[#0d1117] dark:text-white">
              CommuteKit
            </span>
          </button>

          {/* Center: Sleek Pill Segmented Nav (Laptop / Desktop 1024px+) */}
          <nav className="hidden lg:inline-flex items-center gap-1 rounded-full bg-slate-900/[0.045] dark:bg-white/[0.06] p-1 border border-slate-900/[0.04] dark:border-white/[0.06]">
            {navItems.map((item) => {
              const active = activeNav === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setActiveNav(item.id)}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12.5px] font-semibold transition ${
                    active
                      ? 'bg-white text-[#0d1117] shadow-sm dark:bg-white/15 dark:text-white'
                      : 'text-slate-500 hover:text-[#0d1117] dark:text-slate-400 dark:hover:text-white'
                  }`}
                >
                  <item.icon className="h-3.5 w-3.5" />
                  <span>{item.label}</span>
                  {item.id === 'claims' && summary.claim_count > 0 && (
                    <span
                      className={`rounded-full px-1.5 text-[10px] font-bold tabular-nums ${
                        active
                          ? 'season-accent-bg text-white'
                          : 'bg-slate-200/80 text-slate-600 dark:bg-white/10 dark:text-slate-300'
                      }`}
                    >
                      {summary.claim_count}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          {/* Right: Actions */}
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setCmdOpen(true)}
              title="Quick jump (⌘K)"
              className="inline-flex items-center gap-1.5 rounded-full bg-slate-900/[0.045] dark:bg-white/[0.07] p-2 lg:px-3 lg:py-1.5 text-xs font-medium text-slate-500 dark:text-slate-300 hover:bg-slate-900/[0.08] dark:hover:bg-white/[0.12] transition"
            >
              <Search className="h-4 w-4 lg:h-3.5 lg:w-3.5" />
              <kbd className="hidden lg:inline text-[10px] font-mono opacity-75">⌘K</kbd>
            </button>

            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              title={dark ? 'Switch to light mode' : 'Switch to dark mode'}
              aria-label={dark ? 'Switch to light mode' : 'Switch to dark mode'}
              className="inline-flex items-center justify-center rounded-full bg-slate-900/[0.045] dark:bg-white/[0.07] p-2 text-slate-500 dark:text-slate-300 hover:bg-slate-900/[0.08] dark:hover:bg-white/[0.12] transition active:scale-95"
            >
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>

            <button
              type="button"
              onClick={() => setSyncOpen(true)}
              className="inline-flex fintech-pill-primary !py-1.5 !px-3 lg:!px-3.5 !text-xs whitespace-nowrap"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span className="lg:hidden">Sync</span>
              <span className="hidden lg:inline">Sync Gmail</span>
            </button>

            {auth?.authenticated ? (
              <button
                type="button"
                onClick={() => setActiveNav('settings')}
                title={auth.user?.email || 'Account Settings'}
                className="hidden lg:flex h-8 w-8 rounded-full bg-[#0d1117] dark:bg-white text-white dark:text-[#0d1117] text-xs font-bold items-center justify-center shrink-0 hover:opacity-90 transition ring-2 ring-transparent hover:ring-[var(--accent)]/40"
              >
                {(auth.user?.name || auth.user?.email || 'U')[0].toUpperCase()}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setShowLanding(true)}
                className="rounded-full border border-slate-900/10 dark:border-white/15 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:hover:bg-white/10 transition"
              >
                Sign in
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Main Content Container */}
      <div className="flex-1 min-w-0 relative z-10">
        <main
          key={activeNav}
          className="mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8 pt-4 sm:pt-6 lg:pt-7 pb-[calc(6.75rem+env(safe-area-inset-bottom))] lg:pb-16 space-y-5 sm:space-y-6 animate-fade-up"
        >
          {/* Responsive Page Greeting + Quick Date Presets (mobile, tablet & desktop) */}
          <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-3 lg:gap-4">
            <div className="min-w-0">
              <h1 className="text-[22px] sm:text-[26px] lg:text-[28px] font-bold tracking-[-0.03em] text-[#0d1117] dark:text-white leading-tight">
                {activeNav === 'overview'
                  ? greetingName
                  : activeNav === 'claims'
                  ? 'Activity'
                  : activeNav === 'analytics'
                  ? 'Insights'
                  : 'Settings'}
              </h1>
              <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums truncate">
                {activeNav === 'settings'
                  ? 'Account, extraction engine & privacy controls'
                  : activeNav === 'overview'
                  ? `${formatTodayLabel()}${auth?.authenticated ? ` · Last sign-in: ${lastSignInLabel}` : ''}`
                  : `${formatFriendlyDate(startDate)} – ${formatFriendlyDate(endDate)}`}
              </p>
            </div>
            {activeNav !== 'settings' && (
              <div className="flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-2.5 max-w-full">
                {activeNav === 'overview' && (
                  <span
                    key={`${startDate}-${endDate}`}
                    className={`text-[11px] sm:text-xs font-medium text-slate-400 dark:text-slate-500 tabular-nums animate-range-swap transition-opacity duration-200 ${
                      loadingClaims ? 'opacity-60' : 'opacity-100'
                    }`}
                  >
                    {formatFriendlyDate(startDate)} – {formatFriendlyDate(endDate)}
                  </span>
                )}
                <DatePresetTabs
                  options={[
                    { id: '30d', label: '30D' },
                    { id: 'month', label: 'Month' },
                    { id: '90d', label: '90D' },
                    { id: 'fy', label: 'FY' },
                    { id: '1y', label: '1Y' },
                  ]}
                  value={datePreset}
                  onChange={applyDatePreset}
                  loading={loadingClaims}
                />
              </div>
            )}
          </div>

          {/* Actionable Review Queue Nudge Banner (Overview) */}
          {activeNav === 'overview' && !loadingClaims && needsReviewCount > 0 && (
            <button
              type="button"
              onClick={() => {
                setNeedsReviewOnly(true);
                setActiveNav('claims');
              }}
              className="w-full flex items-center justify-between gap-3 rounded-2xl border border-amber-500/25 bg-amber-50/85 hover:bg-amber-50 dark:border-amber-400/25 dark:bg-amber-500/10 dark:hover:bg-amber-500/15 px-4 py-3 text-left transition active:scale-[0.99] animate-fade-up"
            >
              <div className="flex items-center gap-3 min-w-0">
                <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-700 dark:text-amber-300 text-xs font-bold tabular-nums">
                  {needsReviewCount}
                </span>
                <div className="min-w-0">
                  <div className="text-xs sm:text-[13px] font-semibold text-amber-950 dark:text-amber-100 truncate">
                    {needsReviewCount === 1
                      ? '1 receipt needs a quick check'
                      : `${needsReviewCount} receipts need a quick check`}
                  </div>
                  <div className="text-[11px] text-amber-800/80 dark:text-amber-300/80 truncate">
                    Missing route or email-rendered PDF — review before exporting
                  </div>
                </div>
              </div>
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-600 text-white px-3 py-1.5 text-[11px] font-semibold shrink-0">
                Review
                <ChevronRight className="h-3.5 w-3.5" />
              </span>
            </button>
          )}

          {/* SaaS Onboarding Checklist (shows when workspace is empty) */}
          {activeNav === 'overview' && !loadingClaims && claims.length === 0 && (
            <section className="fintech-card p-5 sm:p-6 animate-fade-up">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-4">
                <div>
                  <span className="text-[11px] font-bold uppercase tracking-[0.08em] text-emerald-600 dark:text-emerald-400">
                    Getting Started
                  </span>
                  <h2 className="text-base sm:text-lg font-bold tracking-tight mt-0.5">
                    Complete your setup in 3 quick steps
                  </h2>
                </div>
                <span className="text-xs font-semibold text-slate-400 tabular-nums">
                  {auth?.authenticated ? '1 / 3 done' : '0 / 3 done'}
                </span>
              </div>
              <div className="grid sm:grid-cols-3 gap-3">
                {[
                  {
                    done: Boolean(auth?.authenticated),
                    title: 'Connect Google',
                    desc: 'Read-only Gmail OAuth 2.0',
                    action: auth?.authenticated ? undefined : () => setShowLanding(true),
                    cta: 'Connect',
                  },
                  {
                    done: false,
                    title: 'Sync first receipts',
                    desc: 'Scan rides & broadband bills',
                    action: () => setSyncOpen(true),
                    cta: 'Sync Gmail',
                  },
                  {
                    done: false,
                    title: 'Export claim ZIP',
                    desc: 'PDFs + Excel + CSV bundle',
                    action: undefined,
                    cta: 'After sync',
                  },
                ].map((step) => (
                  <div
                    key={step.title}
                    className={`rounded-2xl border p-4 flex flex-col justify-between gap-3 ${
                      step.done
                        ? 'border-emerald-200 bg-emerald-50/50 dark:border-emerald-500/25 dark:bg-emerald-500/10'
                        : 'border-black/[0.06] bg-[#f7f8fa] dark:border-white/[0.07] dark:bg-white/[0.03]'
                    }`}
                  >
                    <div className="flex items-start gap-2.5">
                      {step.done ? (
                        <CheckCircle2 className="h-4.5 w-4.5 text-emerald-600 shrink-0 mt-0.5" />
                      ) : (
                        <Circle className="h-4 w-4 text-slate-300 dark:text-slate-600 shrink-0 mt-0.5" />
                      )}
                      <div>
                        <div className="text-xs font-bold text-[#0d1117] dark:text-white">
                          {step.title}
                        </div>
                        <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          {step.desc}
                        </div>
                      </div>
                    </div>
                    {step.action && (
                      <button
                        type="button"
                        onClick={step.action}
                        className="fintech-pill-primary !py-1.5 !px-3 !text-[11px] self-start"
                      >
                        {step.cta}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Settings & Privacy View */}
          {activeNav === 'settings' && (
            <section className="space-y-4 animate-fade-up">
              <div className="fintech-card p-6 space-y-5">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="flex items-center gap-3.5">
                    <div className="h-12 w-12 rounded-full bg-[#0d1117] dark:bg-white text-white dark:text-[#0d1117] text-lg font-bold flex items-center justify-center shrink-0">
                      {(auth?.user?.name || auth?.user?.email || 'G')[0].toUpperCase()}
                    </div>
                    <div>
                      <div className="text-base font-bold text-[#0d1117] dark:text-white">
                        {auth?.authenticated ? auth.user?.name || 'Google Account' : 'Local Guest Mode'}
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400">
                        {auth?.authenticated
                          ? `${auth.user?.email || ''} · Auto sign-out after ${auth.idle_timeout_min || 60}m idle`
                          : 'Sign in with Google to sync Gmail receipts.'}
                      </div>
                    </div>
                  </div>
                  {auth?.authenticated ? (
                    <button
                      type="button"
                      onClick={handleLogout}
                      className="fintech-pill-secondary !text-rose-600 dark:!text-rose-400 self-start sm:self-auto"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      Disconnect Account
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setShowLanding(true)}
                      className="fintech-pill-primary self-start sm:self-auto"
                    >
                      Connect Google
                    </button>
                  )}
                </div>

                <div className="grid sm:grid-cols-3 gap-3 pt-4 border-t border-black/[0.05] dark:border-white/[0.06]">
                  <div className="rounded-2xl bg-[#f7f8fa] dark:bg-white/[0.03] p-4">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Workspace Mode
                    </div>
                    <div className="text-sm font-bold mt-1">
                      {config?.public_mode ? 'Public Cloud (Isolated)' : 'Local Studio'}
                    </div>
                  </div>
                  <div className="rounded-2xl bg-[#f7f8fa] dark:bg-white/[0.03] p-4">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Default Extractor
                    </div>
                    <div className="text-sm font-bold mt-1 capitalize">
                      {config?.default_engine === 'hybrid'
                        ? 'Hybrid (Rules + LLM)'
                        : config?.default_engine === 'ollama'
                        ? 'Local Ollama LLM'
                        : 'Deterministic Rules'}
                    </div>
                  </div>
                  <div className="rounded-2xl bg-[#f7f8fa] dark:bg-white/[0.03] p-4">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Appearance
                    </div>
                    <div className="mt-1.5 inline-flex rounded-full bg-black/[0.06] dark:bg-white/10 p-0.5 text-[11px] font-semibold">
                      {(['system', 'light', 'dark'] as const).map((m) => (
                        <button
                          key={m}
                          type="button"
                          onClick={() => setThemeMode(m)}
                          className={`rounded-full px-2.5 py-1 capitalize transition ${
                            themeMode === m
                              ? 'bg-white text-[#0d1117] shadow-sm dark:bg-white/20 dark:text-white'
                              : 'text-slate-500 hover:text-[#0d1117] dark:text-slate-400'
                          }`}
                        >
                          {m === 'system' ? 'Auto' : m}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              <div className="fintech-card p-6 space-y-4">
                <div>
                  <h2 className="text-sm font-bold flex items-center gap-2">
                    <span>{seasonMeta.emoji}</span>
                    Seasonal Theme
                  </h2>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                    Auto adapts to the calendar ({seasonMeta.label} active · {seasonMeta.months}) —
                    designed to be calm and easy on the eyes.
                  </p>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                  {(
                    [
                      { id: 'auto', label: 'Auto', sub: `${seasonMeta.emoji} Now` },
                      { id: 'winter', label: 'Winter', sub: '❄️ Dec–Feb' },
                      { id: 'spring', label: 'Spring', sub: '🌿 Mar–May' },
                      { id: 'summer', label: 'Summer', sub: '☀️ Jun–Aug' },
                      { id: 'autumn', label: 'Autumn', sub: '🍂 Sep–Nov' },
                    ] as { id: SeasonPref; label: string; sub: string }[]
                  ).map((opt) => {
                    const active = seasonPref === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setSeasonPref(opt.id)}
                        className={`rounded-2xl border p-3 text-left transition ${
                          active
                            ? 'border-[var(--accent)] bg-[var(--accent-soft)] dark:bg-white/10 shadow-sm'
                            : 'border-black/[0.06] dark:border-white/[0.08] hover:bg-black/[0.02] dark:hover:bg-white/[0.04]'
                        }`}
                      >
                        <div className="text-xs font-bold text-[#0d1117] dark:text-white">
                          {opt.label}
                        </div>
                        <div className="text-[10px] text-slate-500 dark:text-slate-400 mt-0.5">
                          {opt.sub}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Recycle Bin (30-day soft-delete recovery) */}
              <div className="fintech-card p-6 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-bold flex items-center gap-2">
                      <Trash2 className="h-4 w-4 text-rose-500" />
                      Recycle Bin
                      {trashItems.length > 0 && (
                        <span className="rounded-full bg-rose-50 text-rose-600 dark:bg-rose-500/15 dark:text-rose-300 px-2 py-0.5 text-[10px] font-bold tabular-nums">
                          {trashItems.length}
                        </span>
                      )}
                    </h2>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      Deleted receipts are kept for <strong>{retentionDays} days</strong> before
                      automatic permanent removal.
                    </p>
                  </div>
                  {trashItems.length > 0 && (
                    <button
                      type="button"
                      onClick={() => handlePurgeClaims([])}
                      className="rounded-full border border-rose-200 bg-rose-50 px-3.5 py-1.5 text-xs font-semibold text-rose-600 hover:bg-rose-100 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-400"
                    >
                      Empty Bin
                    </button>
                  )}
                </div>

                {trashItems.length === 0 ? (
                  <div className="rounded-2xl bg-[#f7f8fa] dark:bg-white/[0.03] px-4 py-6 text-center text-xs text-slate-400">
                    Recycle Bin is empty. Deleted receipts will appear here for {retentionDays} days.
                  </div>
                ) : (
                  <div className="divide-y divide-black/[0.05] dark:divide-white/[0.06] rounded-2xl border border-black/[0.05] dark:border-white/[0.07] overflow-hidden">
                    {trashItems.map((item) => (
                      <div
                        key={item.id}
                        className="flex items-center justify-between gap-3 px-4 py-3 bg-[#fafbfc] dark:bg-white/[0.02]"
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <BrandLogo provider={item.provider} size="sm" />
                          <div className="min-w-0">
                            <div className="text-xs font-semibold truncate">
                              {item.provider}{' '}
                              <span className="font-bold tabular-nums ml-1">
                                {formatINR(item.amount_inr)}
                              </span>
                            </div>
                            <div className="text-[10px] text-slate-400 truncate">
                              {item.claim_date} ·{' '}
                              <span className="text-amber-600 dark:text-amber-400 font-medium">
                                {item.days_remaining}d left
                              </span>
                            </div>
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            type="button"
                            onClick={() => handleRestoreClaims([item.id])}
                            className="rounded-full bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300 px-3 py-1 text-[11px] font-semibold hover:bg-emerald-100 transition"
                          >
                            Restore
                          </button>
                          <button
                            type="button"
                            onClick={() => handlePurgeClaims([item.id])}
                            title="Delete forever"
                            className="rounded-full p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-500/10"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="fintech-card p-6 space-y-3">
                <h2 className="text-sm font-bold flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-emerald-500" />
                  Security &amp; Privacy Guarantees
                </h2>
                <div className="grid sm:grid-cols-2 gap-2.5 text-xs text-slate-500 dark:text-slate-400">
                  {[
                    'Read-only Gmail scope (gmail.readonly)',
                    'OAuth 2.0 PKCE (S256) with HttpOnly cookies',
                    'SHA-256 hash deduplication on every receipt',
                    'Isolated 0700 per-user storage directories',
                  ].map((item) => (
                    <div
                      key={item}
                      className="flex items-center gap-2 rounded-xl bg-[#f7f8fa] dark:bg-white/[0.03] px-3.5 py-2.5"
                    >
                      <Lock className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                      {item}
                    </div>
                  ))}
                </div>
                <div className="pt-3 border-t border-black/[0.05] dark:border-white/[0.06] flex flex-wrap items-center justify-between gap-3 text-xs">
                  <div className="flex flex-wrap items-center gap-3 text-slate-500 dark:text-slate-400">
                    <button
                      type="button"
                      onClick={() => setLegalTab('privacy')}
                      className="font-semibold hover:text-emerald-600 dark:hover:text-emerald-400 transition"
                    >
                      Privacy Policy
                    </button>
                    <span>·</span>
                    <button
                      type="button"
                      onClick={() => setLegalTab('terms')}
                      className="font-semibold hover:text-emerald-600 dark:hover:text-emerald-400 transition"
                    >
                      Terms of Service
                    </button>
                    <span>·</span>
                    <a
                      href="https://myaccount.google.com/permissions"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-semibold hover:text-emerald-600 dark:hover:text-emerald-400 transition"
                    >
                      Google Permissions ↗
                    </a>
                    {(config?.version || config?.git_sha) && (
                      <>
                        <span>·</span>
                        <span className="font-mono text-[11px] text-slate-400">
                          v{config.version || '2.0.0'}
                          {config.git_sha ? ` (${config.git_sha})` : ''}
                        </span>
                      </>
                    )}
                  </div>
                  {auth?.authenticated && (
                    <button
                      type="button"
                      onClick={handleDeleteAccount}
                      disabled={deletingAccount}
                      className="rounded-full border border-rose-200 bg-rose-50 px-3.5 py-1.5 text-xs font-semibold text-rose-600 hover:bg-rose-100 disabled:opacity-50 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-400 transition"
                    >
                      {deletingAccount ? 'Deleting…' : 'Delete Account & Data'}
                    </button>
                  )}
                </div>
              </div>
              <div className="fintech-card p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1">
                  <h2 className="text-sm font-bold flex items-center gap-2">
                    <MessageSquareWarning className="h-4 w-4 text-amber-500" />
                    Report an Issue &amp; Feedback
                  </h2>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Found a wrong provider, missing route, or sync problem? Copy your diagnostic snippet (no private emails or PDFs included) and submit it in the form.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={async () => {
                      const snippet = buildDiagnosticsText({
                        version: config?.version,
                        gitSha: config?.git_sha,
                        mode: config?.public_mode ? 'public' : 'local',
                        view: activeNav,
                      });
                      try {
                        await navigator.clipboard.writeText(snippet);
                        setDiagCopied(true);
                        setTimeout(() => setDiagCopied(false), 1800);
                      } catch {
                        showToast('Could not copy diagnostics.');
                      }
                    }}
                    className="inline-flex items-center gap-1.5 rounded-full border border-black/[0.08] dark:border-white/[0.12] px-3.5 py-2 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-black/[0.03] dark:hover:bg-white/[0.06] transition"
                  >
                    {diagCopied ? (
                      <>
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                        Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" />
                        Copy Diagnostics
                      </>
                    )}
                  </button>
                  <a
                    href={FEEDBACK_FORM_URL}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-full bg-slate-900 dark:bg-emerald-500 px-4 py-2 text-xs font-semibold text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-emerald-400 transition"
                  >
                    Open Feedback Form
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>
              </div>
            </section>
          )}

          {/* Dedicated Insights & Spend Intelligence View (Apple Card / GPay / CRED feel) */}
          {activeNav === 'analytics' && (
            <section className="space-y-4 sm:space-y-5 animate-fade-up">
              {/* CRED-style Editorial Spend Summary Hero */}
              <div className="hero-mesh rounded-[24px] p-6 sm:p-7 text-white shadow-xl border border-white/10">
                <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
                  <div>
                    <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-300/90">
                      <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
                      Spend Analysis
                    </div>
                    <div className="mt-2 flex flex-wrap items-baseline gap-3">
                      <span className="text-[36px] sm:text-[46px] font-bold tracking-[-0.04em] leading-none tabular-nums">
                        {formatINR(summary.total_spend)}
                      </span>
                      {insightsMetrics.deltaPct !== null && (
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-bold tabular-nums ${
                            insightsMetrics.deltaPct <= 0
                              ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-400/25'
                              : 'bg-amber-500/20 text-amber-200 border border-amber-400/25'
                          }`}
                        >
                          {insightsMetrics.deltaPct <= 0 ? (
                            <TrendingDown className="h-3.5 w-3.5" />
                          ) : (
                            <TrendingUp className="h-3.5 w-3.5" />
                          )}
                          {Math.abs(insightsMetrics.deltaPct)}% vs prev period
                        </span>
                      )}
                    </div>
                    <p className="mt-2 text-xs text-slate-300/80 tabular-nums">
                      {summary.claim_count} receipts · {formatINR(summary.gst_total)} GST recoverable
                      {insightsMetrics.prevTotal > 0
                        ? ` · Prev window ${formatINR(insightsMetrics.prevTotal)}`
                        : ''}
                    </p>
                  </div>
                  <div className="flex flex-col sm:flex-row sm:items-center gap-2 self-start sm:self-auto w-full sm:w-auto">
                    <div className="grid grid-cols-2 sm:flex sm:items-center gap-1.5 rounded-2xl sm:rounded-full bg-white/[0.08] border border-white/10 p-1">
                      <input
                        type="date"
                        aria-label="Insights start date"
                        value={startDate}
                        onChange={(e) => setStartDate(e.target.value)}
                        className="min-w-0 rounded-xl sm:rounded-full bg-transparent px-2.5 py-1.5 text-[11px] font-medium text-white [color-scheme:dark] focus:outline-none"
                      />
                      <span className="hidden sm:inline text-slate-400 text-[11px]">–</span>
                      <input
                        type="date"
                        aria-label="Insights end date"
                        value={endDate}
                        onChange={(e) => setEndDate(e.target.value)}
                        className="min-w-0 rounded-xl sm:rounded-full bg-transparent px-2.5 py-1.5 text-[11px] font-medium text-white [color-scheme:dark] focus:outline-none"
                      />
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => handleExport('pdf')}
                        disabled={!claims.length || exportBusy !== null}
                        className="inline-flex items-center justify-center gap-2 rounded-full bg-emerald-500 px-4 py-2.5 text-xs font-bold text-white shadow-sm hover:bg-emerald-400 active:scale-[0.97] transition disabled:opacity-40"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        {exportBusy === 'pdf' ? 'Generating…' : 'PDF Report'}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleExport('zip')}
                        disabled={!claims.length || exportBusy !== null}
                        className="inline-flex items-center justify-center gap-2 rounded-full bg-white px-4 py-2.5 text-xs font-bold text-[#0d1117] shadow-sm hover:bg-slate-100 active:scale-[0.97] transition disabled:opacity-40"
                      >
                        <FileArchive className="h-3.5 w-3.5" />
                        {exportBusy === 'zip' ? 'Building…' : 'Export Period ZIP'}
                      </button>
                    </div>
                  </div>
                </div>

                {/* GPay-style Smart Insight One-Liners */}
                {claims.length > 0 && (
                  <div className="mt-6 pt-5 border-t border-white/10 grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div className="rounded-2xl bg-white/[0.06] border border-white/[0.08] px-4 py-3">
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                        Top Merchant
                      </div>
                      <p className="text-xs font-medium text-white mt-1 leading-relaxed">
                        {insightsMetrics.topProvider
                          ? `${insightsMetrics.topProvider.provider} accounted for ${insightsMetrics.topMerchantShare}% of spend`
                          : 'No merchant data yet'}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-white/[0.06] border border-white/[0.08] px-4 py-3">
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                        Busiest Day
                      </div>
                      <p className="text-xs font-medium text-white mt-1 leading-relaxed">
                        {insightsMetrics.peakDay && insightsMetrics.peakDay.amount > 0
                          ? `${insightsMetrics.peakDay.day} led with ${formatINR(insightsMetrics.peakDay.amount)} (${insightsMetrics.peakDay.count} trips)`
                          : 'Sync more rides to see rhythm'}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-white/[0.06] border border-white/[0.08] px-4 py-3">
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                        Most Frequent Route
                      </div>
                      <p className="text-xs font-medium text-white mt-1 leading-relaxed truncate">
                        {insightsMetrics.topRoute
                          ? `${insightsMetrics.topRoute.pickup} → ${insightsMetrics.topRoute.drop}`
                          : `Avg claim: ${formatINR(summary.avg_claim)}`}
                      </p>
                    </div>
                  </div>
                )}
              </div>

              {/* Apple Card Day-of-Week Rhythm + Top Route Corridors */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5 items-stretch">
                <div className="lg:col-span-6 fintech-card p-5 sm:p-6 flex flex-col">
                  <div className="flex items-center justify-between mb-4">
                    <div>
                      <h2 className="text-[15px] font-bold">Weekly Rhythm</h2>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Spend distribution by day of week
                      </p>
                    </div>
                    {insightsMetrics.peakDay && insightsMetrics.peakDay.amount > 0 && (
                      <span className="rounded-full season-soft-bg season-accent-text px-2.5 py-1 text-[10px] font-bold">
                        Peak: {insightsMetrics.peakDay.day}
                      </span>
                    )}
                  </div>
                  <div className="h-52 mt-auto">
                    {insightsMetrics.weekdayData.some((d) => d.amount > 0) ? (
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={insightsMetrics.weekdayData} barSize={28}>
                          <XAxis
                            dataKey="day"
                            axisLine={false}
                            tickLine={false}
                            tick={{ fontSize: 11, fill: '#94a3b8' }}
                          />
                          <YAxis hide />
                          <Tooltip
                            cursor={{ fill: dark ? 'rgba(255,255,255,0.04)' : 'rgba(15,23,42,0.04)', radius: 8 }}
                            contentStyle={{
                              borderRadius: 14,
                              border: '1px solid rgba(148,163,184,0.2)',
                              backgroundColor: dark ? 'rgba(18,21,28,0.95)' : 'rgba(255,255,255,0.96)',
                              fontSize: 12,
                            }}
                            formatter={(val: number) => formatINR(val)}
                          />
                          <Bar dataKey="amount" name="Spend" radius={[10, 10, 10, 10]}>
                            {insightsMetrics.weekdayData.map((entry) => {
                              const isPeak = insightsMetrics.peakDay?.day === entry.day && entry.amount > 0;
                              return (
                                <Cell
                                  key={entry.day}
                                  fill={
                                    isPeak
                                      ? dark
                                        ? seasonMeta.accentDarkHex
                                        : seasonMeta.accentHex
                                      : dark
                                      ? 'rgba(255,255,255,0.14)'
                                      : '#e2e8f0'
                                  }
                                />
                              );
                            })}
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                    ) : (
                      <div className="h-full flex items-center justify-center text-xs text-slate-400">
                        No weekday spend data yet.
                      </div>
                    )}
                  </div>
                </div>

                <div className="lg:col-span-6 fintech-card p-5 sm:p-6 flex flex-col">
                  <div className="flex items-center justify-between mb-4">
                    <div>
                      <h2 className="text-[15px] font-bold">Top Route Corridors</h2>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Tap any route to filter matching rides
                      </p>
                    </div>
                    <MapPin className="h-4 w-4 text-slate-400" />
                  </div>
                  {insightsMetrics.topRoutes.length > 0 ? (
                    <div className="space-y-2.5 flex-1">
                      {insightsMetrics.topRoutes.map((r) => (
                        <button
                          key={`${r.pickup}-${r.drop}`}
                          type="button"
                          onClick={() => {
                            setPickup(r.pickup);
                            setDrop(r.drop);
                            setCategory('commute');
                            setActiveNav('claims');
                          }}
                          className="w-full text-left flex items-center justify-between gap-3 rounded-2xl bg-[#f7f8fa] dark:bg-white/[0.03] hover:bg-[#eef0f4] dark:hover:bg-white/[0.06] px-4 py-3 transition"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1.5 text-xs font-semibold text-[#0d1117] dark:text-white min-w-0">
                              <span className="truncate">{r.pickup}</span>
                              <ArrowRight className="h-3 w-3 shrink-0 text-slate-400" />
                              <span className="truncate">{r.drop}</span>
                            </div>
                            <div className="text-[10px] text-slate-400 mt-0.5 tabular-nums">
                              {r.count} {r.count === 1 ? 'trip' : 'trips'} · Avg {formatINR(r.avg)}
                            </div>
                          </div>
                          <div className="text-xs font-bold tabular-nums text-[#0d1117] dark:text-white shrink-0">
                            {formatINR(r.amount)}
                          </div>
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div className="flex-1 flex items-center justify-center text-xs text-slate-400 py-8">
                      No pickup-to-drop routes extracted yet.
                    </div>
                  )}
                </div>
              </div>

              {/* Distinct Analytics KPIs */}
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
                {[
                  {
                    label: 'Average Claim',
                    value: formatINR(summary.avg_claim),
                    sub: `Across ${summary.claim_count} receipts`,
                  },
                  {
                    label: 'Effective GST',
                    value: `${insightsMetrics.gstRate}%`,
                    sub: `${formatINR(summary.gst_total)} total tax`,
                  },
                  {
                    label: 'Top Merchant',
                    value: insightsMetrics.topProvider?.provider || '—',
                    sub: insightsMetrics.topProvider
                      ? `${insightsMetrics.topProvider.count} receipt(s) · ${formatINR(insightsMetrics.topProvider.amount)}`
                      : 'No data yet',
                  },
                  {
                    label: 'Peak Month',
                    value: insightsMetrics.peakMonth?.month || '—',
                    sub: insightsMetrics.peakMonth
                      ? formatINR(insightsMetrics.peakMonth.total)
                      : 'No data yet',
                  },
                ].map((k) => (
                  <div key={k.label} className="fintech-card p-4 sm:p-5">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.06em] text-slate-400">
                      {k.label}
                    </div>
                    <div className="text-xl sm:text-2xl font-bold tracking-tight tabular-nums mt-1.5 truncate">
                      {k.value}
                    </div>
                    <div className="text-[11px] text-slate-400 mt-1 truncate">{k.sub}</div>
                  </div>
                ))}
              </div>

              {/* Tax Breakdown & Category Mix */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5">
                <div className="lg:col-span-5 fintech-card p-5 sm:p-6 space-y-4">
                  <div>
                    <h2 className="text-[15px] font-bold">GST Tax Intelligence</h2>
                    <p className="text-xs text-slate-400 mt-0.5">
                      Extracted component-by-component split
                    </p>
                  </div>
                  <div className="space-y-2.5 text-xs tabular-nums">
                    {[
                      { label: 'CGST (Central)', val: insightsMetrics.cgst, color: seasonMeta.accentHex },
                      { label: 'SGST (State)', val: insightsMetrics.sgst, color: seasonMeta.secondaryHex },
                      { label: 'IGST (Integrated)', val: insightsMetrics.igst, color: '#8b5cf6' },
                    ].map((row) => {
                      const pct =
                        summary.gst_total > 0 ? Math.round((row.val / summary.gst_total) * 100) : 0;
                      return (
                        <div key={row.label} className="space-y-1">
                          <div className="flex justify-between">
                            <span className="font-medium text-slate-600 dark:text-slate-300">
                              {row.label}
                            </span>
                            <span className="font-bold">
                              {formatINR(row.val)}{' '}
                              <span className="text-slate-400 font-normal">({pct}%)</span>
                            </span>
                          </div>
                          <div className="h-2 rounded-full bg-slate-100 dark:bg-white/[0.06] overflow-hidden">
                            <div
                              className="h-full rounded-full transition-all duration-500"
                              style={{ width: `${pct}%`, backgroundColor: row.color }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                  <div className="pt-3 border-t border-black/[0.05] dark:border-white/[0.06] flex justify-between text-xs font-bold tabular-nums">
                    <span>Total GST Recoverable</span>
                    <span>{formatINR(summary.gst_total)}</span>
                  </div>
                </div>

                {/* Ranked Merchant Leaderboard */}
                <div className="lg:col-span-7 fintech-card p-5 sm:p-6 space-y-4">
                  <div className="flex items-center justify-between">
                    <div>
                      <h2 className="text-[15px] font-bold">Merchant Leaderboard</h2>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Tap any merchant to inspect its receipts
                      </p>
                    </div>
                    <span className="text-[11px] font-semibold text-slate-400">
                      {insightsMetrics.commuteCount} rides · {insightsMetrics.broadbandCount} bills
                    </span>
                  </div>
                  {data?.charts.by_provider.length ? (
                    <div className="space-y-2.5">
                      {data.charts.by_provider.map((p) => {
                        const pct = summary.total_spend
                          ? Math.round((p.amount / summary.total_spend) * 100)
                          : 0;
                        return (
                          <button
                            key={p.provider}
                            type="button"
                            onClick={() => {
                              setProvider(p.provider);
                              setActiveNav('claims');
                            }}
                            className="w-full text-left flex items-center gap-3 rounded-xl px-2.5 py-2 -mx-2.5 hover:bg-[#f4f5f7] dark:hover:bg-white/[0.05] transition"
                          >
                            <BrandLogo provider={p.provider} size="sm" />
                            <div className="min-w-0 flex-1">
                              <div className="flex justify-between text-xs mb-1">
                                <span className="font-semibold truncate">
                                  {p.provider}{' '}
                                  <span className="text-slate-400 font-normal">({p.count})</span>
                                </span>
                                <span className="font-bold tabular-nums shrink-0 ml-2">
                                  {formatINR(p.amount)}
                                </span>
                              </div>
                              <div className="h-1.5 rounded-full bg-slate-100 dark:bg-white/[0.06] overflow-hidden">
                                <div
                                  className="h-full rounded-full transition-all duration-500"
                                  style={{
                                    width: `${Math.max(pct, 3)}%`,
                                    backgroundColor: dark ? seasonMeta.accentDarkHex : seasonMeta.accentHex,
                                  }}
                                />
                              </div>
                            </div>
                            <span className="text-[11px] font-semibold text-slate-400 w-9 text-right tabular-nums shrink-0">
                              {pct}%
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="py-10 text-center text-xs text-slate-400">
                      Sync Gmail to unlock merchant rankings and GST insights.
                    </div>
                  )}
                </div>
              </div>
            </section>
          )}

          {/* Hero Balance + Quick Breakdown (Mercury / Revolut Signature — pixel-aligned equal height) */}
          {activeNav === 'overview' && (
            <section className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5 items-stretch">
              {/* Primary Balance Card */}
              <div className="lg:col-span-8 fintech-card p-6 sm:p-7 flex flex-col justify-between h-full">
                <div>
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">
                      Total Claimable
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                      {summary.claim_count} receipt{summary.claim_count === 1 ? '' : 's'}
                    </span>
                  </div>

                  <div className="mt-3 flex items-baseline tracking-[-0.04em] tabular-nums">
                    <span className="text-[40px] sm:text-[52px] font-bold leading-none text-[#0d1117] dark:text-white">
                      {totalParts.whole}
                    </span>
                    <span className="text-2xl sm:text-3xl font-semibold text-slate-300 dark:text-slate-600 ml-0.5">
                      {totalParts.frac}
                    </span>
                  </div>

                  {/* Signature Pill Action Row (Sync lives once in nav/bottom bar) */}
                  <div className="mt-6 flex flex-wrap gap-2.5">
                    <button
                      type="button"
                      onClick={() => handleExport('zip')}
                      disabled={!claims.length || exportBusy !== null}
                      className="fintech-pill-primary"
                    >
                      <FileArchive className="h-3.5 w-3.5" />
                      {exportBusy === 'zip' ? 'Building…' : 'Export ZIP'}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleExport('xlsx')}
                      disabled={!claims.length || exportBusy !== null}
                      className="fintech-pill-secondary"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" />
                      Excel
                    </button>
                    {!config?.public_mode && (
                      <button
                        type="button"
                        onClick={() => uploadInputRef.current?.click()}
                        className="fintech-pill-secondary"
                      >
                        <Upload className="h-3.5 w-3.5" />
                        Upload
                      </button>
                    )}
                  </div>
                </div>

                {/* Split Allocation Bar */}
                <div className="mt-7 pt-5 border-t border-black/[0.05] dark:border-white/[0.06]">
                  <div className="h-2 rounded-full bg-slate-100 dark:bg-white/[0.07] overflow-hidden flex">
                    <div
                      className="h-full transition-all duration-500"
                      style={{ width: `${commutePct}%`, backgroundColor: dark ? seasonMeta.accentDarkHex : seasonMeta.accentHex }}
                    />
                    <div
                      className="h-full transition-all duration-500"
                      style={{ width: `${broadbandPct}%`, backgroundColor: seasonMeta.secondaryHex }}
                    />
                  </div>
                  <div className="mt-2.5 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                    <span className="inline-flex items-center gap-1.5">
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: dark ? seasonMeta.accentDarkHex : seasonMeta.accentHex }}
                      />
                      Commute · <strong className="text-[#0d1117] dark:text-white">{commutePct}%</strong>
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: seasonMeta.secondaryHex }}
                      />
                      Broadband · <strong className="text-[#0d1117] dark:text-white">{broadbandPct}%</strong>
                    </span>
                  </div>
                </div>
              </div>

              {/* Right Category Stack (equal height matching hero bottom edge) */}
              <div className="lg:col-span-4 grid grid-cols-1 sm:grid-cols-3 lg:flex lg:flex-col gap-3 sm:gap-4 h-full">
                {[
                  {
                    label: 'Commute Rides',
                    value: formatINR(summary.commute_spend),
                    meta: `Avg ${formatINR(summary.avg_claim)} / claim`,
                    icon: CarFront,
                    bg: 'bg-blue-50 text-blue-600 ring-1 ring-blue-200/70 dark:bg-blue-500/15 dark:text-blue-300 dark:ring-blue-400/20',
                  },
                  {
                    label: 'Broadband Bills',
                    value: formatINR(summary.broadband_spend),
                    meta: 'Fiber & Wi-Fi',
                    icon: Router,
                    bg: 'bg-teal-50 text-teal-600 ring-1 ring-teal-200/70 dark:bg-teal-500/15 dark:text-teal-300 dark:ring-teal-400/20',
                  },
                  {
                    label: 'GST Extracted',
                    value: formatINR(summary.gst_total),
                    meta: 'CGST + SGST + IGST',
                    icon: BadgePercent,
                    bg: 'bg-violet-50 text-violet-600 ring-1 ring-violet-200/70 dark:bg-violet-500/15 dark:text-violet-300 dark:ring-violet-400/20',
                  },
                ].map((tile) => (
                  <div
                    key={tile.label}
                    className="fintech-card fintech-card-interactive px-5 py-4 flex items-center justify-between gap-3 lg:flex-1 hover:-translate-y-0.5 transition"
                  >
                    <div className="flex items-center gap-3.5 min-w-0">
                      <div className={`h-11 w-11 rounded-2xl flex items-center justify-center shrink-0 ${tile.bg}`}>
                        <tile.icon className="h-5 w-5" />
                      </div>
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-500 dark:text-slate-400 truncate">
                          {tile.label}
                        </div>
                        <div className="text-[10px] text-slate-400 truncate">{tile.meta}</div>
                      </div>
                    </div>
                    <div className="text-lg font-bold tracking-tight tabular-nums text-[#0d1117] dark:text-white shrink-0">
                      {tile.value}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Charts (equal height 8/4 split) */}
          {activeNav !== 'claims' && activeNav !== 'settings' && (
            <section className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5 items-stretch">
              <div className="lg:col-span-8 fintech-card p-5 sm:p-6 flex flex-col h-full">
                <div className="flex items-center justify-between gap-3 mb-5">
                  <div>
                    <h2 className="text-[15px] font-bold text-[#0d1117] dark:text-white">
                      Cashflow Trend
                    </h2>
                    <p className="text-xs text-slate-400 mt-0.5">Monthly reimbursable spend</p>
                  </div>
                  <div className="inline-flex rounded-full bg-[#f0f2f5] p-1 dark:bg-white/[0.06]">
                    {(['area', 'bar'] as ChartView[]).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => setChartView(mode)}
                        className={`rounded-full px-3 py-1 text-[11px] font-semibold capitalize transition ${
                          chartView === mode
                            ? 'bg-white text-[#0d1117] shadow-sm dark:bg-white/15 dark:text-white'
                            : 'text-slate-500 hover:text-[#0d1117] dark:text-slate-400'
                        }`}
                      >
                        {mode === 'area' ? 'Trend' : 'Bars'}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="h-60 sm:h-64">
                  {data?.charts.monthly.length ? (
                    <ResponsiveContainer width="100%" height="100%">
                      {chartView === 'area' ? (
                        <AreaChart data={data.charts.monthly}>
                          <defs>
                            <linearGradient id="totalFill" x1="0" y1="0" x2="0" y2="1">
                              <stop
                                offset="0%"
                                stopColor={dark ? seasonMeta.accentDarkHex : seasonMeta.accentHex}
                                stopOpacity={0.24}
                              />
                              <stop
                                offset="100%"
                                stopColor={dark ? seasonMeta.accentDarkHex : seasonMeta.accentHex}
                                stopOpacity={0}
                              />
                            </linearGradient>
                          </defs>
                          <CartesianGrid
                            vertical={false}
                            strokeDasharray="3 3"
                            stroke={dark ? 'rgba(255,255,255,0.06)' : 'rgba(13,17,23,0.06)'}
                          />
                          <XAxis
                            dataKey="month"
                            axisLine={false}
                            tickLine={false}
                            tick={{ fontSize: 11, fill: '#94a3b8' }}
                          />
                          <YAxis
                            axisLine={false}
                            tickLine={false}
                            width={42}
                            tick={{ fontSize: 11, fill: '#94a3b8' }}
                            tickFormatter={(v) => `₹${v >= 1000 ? `${(v / 1000).toFixed(0)}k` : v}`}
                          />
                          <Tooltip
                            contentStyle={{
                              borderRadius: 14,
                              border: '1px solid rgba(148,163,184,0.2)',
                              backgroundColor: dark ? 'rgba(18,21,28,0.95)' : 'rgba(255,255,255,0.96)',
                              boxShadow: '0 12px 30px -10px rgba(13,17,23,0.18)',
                              fontSize: 12,
                            }}
                            formatter={(val: number) => formatINR(val)}
                          />
                          <Area
                            type="monotone"
                            dataKey="total"
                            name="Total Spend"
                            stroke={dark ? seasonMeta.accentDarkHex : seasonMeta.accentHex}
                            strokeWidth={2.5}
                            fill="url(#totalFill)"
                          />
                        </AreaChart>
                      ) : (
                        <BarChart data={data.charts.monthly} barSize={26}>
                          <CartesianGrid
                            vertical={false}
                            strokeDasharray="3 3"
                            stroke={dark ? 'rgba(255,255,255,0.06)' : 'rgba(13,17,23,0.06)'}
                          />
                          <XAxis
                            dataKey="month"
                            axisLine={false}
                            tickLine={false}
                            tick={{ fontSize: 11, fill: '#94a3b8' }}
                          />
                          <YAxis
                            axisLine={false}
                            tickLine={false}
                            width={42}
                            tick={{ fontSize: 11, fill: '#94a3b8' }}
                            tickFormatter={(v) => `₹${v >= 1000 ? `${(v / 1000).toFixed(0)}k` : v}`}
                          />
                          <Tooltip
                            contentStyle={{
                              borderRadius: 14,
                              border: '1px solid rgba(148,163,184,0.2)',
                              backgroundColor: dark ? 'rgba(18,21,28,0.95)' : 'rgba(255,255,255,0.96)',
                              fontSize: 12,
                            }}
                            formatter={(val: number) => formatINR(val)}
                          />
                          <Bar
                            dataKey="commute"
                            name="Commute"
                            stackId="a"
                            fill={dark ? seasonMeta.accentDarkHex : seasonMeta.accentHex}
                          />
                          <Bar
                            dataKey="broadband"
                            name="Broadband"
                            stackId="a"
                            fill={seasonMeta.secondaryHex}
                            radius={[6, 6, 0, 0]}
                          />
                        </BarChart>
                      )}
                    </ResponsiveContainer>
                  ) : (
                    <div className="h-full flex flex-col items-center justify-center text-center">
                      <BarChart3 className="h-8 w-8 text-slate-300 dark:text-slate-700 mb-2" />
                      <p className="text-sm font-semibold text-slate-500">No spending data yet</p>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Sync Gmail to visualize your monthly spend.
                      </p>
                    </div>
                  )}
                </div>
              </div>

              <div className="lg:col-span-4 fintech-card p-5 sm:p-6 flex flex-col">
                <h2 className="text-[15px] font-bold text-[#0d1117] dark:text-white">
                  Top Merchants
                </h2>
                <p className="text-xs text-slate-400 mt-0.5 mb-2">Share of total claims</p>

                {data?.charts.by_provider.length ? (
                  <>
                    <div className="relative h-40 mb-3">
                      <ResponsiveContainer width="100%" height="100%">
                        <PieChart>
                          <Pie
                            data={data.charts.by_provider.slice(0, 6)}
                            dataKey="amount"
                            nameKey="provider"
                            innerRadius={48}
                            outerRadius={66}
                            paddingAngle={3}
                            stroke="none"
                          >
                            {data.charts.by_provider.slice(0, 6).map((_, i) => (
                              <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                            ))}
                          </Pie>
                          <Tooltip formatter={(val: number) => formatINR(val)} />
                        </PieChart>
                      </ResponsiveContainer>
                      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                          {data.charts.by_provider.length} {data.charts.by_provider.length === 1 ? 'source' : 'sources'}
                        </span>
                        <span className="text-sm font-bold tabular-nums text-[#0d1117] dark:text-white mt-0.5">
                          {formatINR(summary.total_spend)}
                        </span>
                      </div>
                    </div>
                    <div className="space-y-2.5 flex-1 overflow-y-auto max-h-40 pr-1">
                      {data.charts.by_provider.slice(0, 6).map((p, i) => {
                        const pct = summary.total_spend
                          ? Math.round((p.amount / summary.total_spend) * 100)
                          : 0;
                        const activeMerchant = provider.toLowerCase() === p.provider.toLowerCase();
                        return (
                          <button
                            key={p.provider}
                            type="button"
                            onClick={() =>
                              setProvider(activeMerchant ? 'all' : p.provider)
                            }
                            className={`w-full flex items-center justify-between text-xs rounded-lg px-2 py-1.5 -mx-2 transition ${
                              activeMerchant
                                ? 'bg-[#0d1117] text-white dark:bg-white dark:text-[#0d1117]'
                                : 'hover:bg-[#f4f5f7] dark:hover:bg-white/[0.05]'
                            }`}
                          >
                            <div className="flex items-center gap-2 min-w-0">
                              <span
                                className="h-2.5 w-2.5 rounded-full shrink-0"
                                style={{ backgroundColor: CHART_COLORS[i % CHART_COLORS.length] }}
                              />
                              <span className="font-semibold truncate">
                                {p.provider}
                              </span>
                              <span className="text-[10px] opacity-60">{pct}%</span>
                            </div>
                            <span className="font-bold tabular-nums">
                              {formatINR(p.amount)}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </>
                ) : (
                  <div className="flex-1 flex items-center justify-center text-xs text-slate-400 py-10">
                    No merchants yet.
                  </div>
                )}
              </div>
            </section>
          )}

          {/* Curated Recent Activity Preview (Home — Apple Wallet calm) */}
          {activeNav === 'overview' && (
            <section className="fintech-card overflow-hidden">
              <div className="px-5 sm:px-6 py-4 border-b border-black/[0.05] dark:border-white/[0.06] flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-[15px] font-bold text-[#0d1117] dark:text-white">
                    Recent Activity
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    {claims.length > 0
                      ? `Latest ${Math.min(6, claims.length)} of ${claims.length} synced receipts${scheduleMode === 'office_days' ? ' · Weekends excluded' : ''}`
                      : 'Your synced rides & broadband bills will appear here'}
                  </p>
                </div>
                {claims.length > 0 && (
                  <div className="flex items-center gap-2 shrink-0">
                    <label className="inline-flex items-center gap-1.5 rounded-full bg-slate-900/[0.04] dark:bg-white/[0.06] px-3 py-1.5 text-xs font-semibold text-[#0d1117] dark:text-slate-200 cursor-pointer hover:bg-slate-900/[0.08] dark:hover:bg-white/[0.12] transition">
                      <input
                        type="checkbox"
                        checked={allSelected}
                        onChange={toggleAll}
                        className="h-3.5 w-3.5 rounded border-slate-300 text-[#0d1117] focus:ring-[#0d1117]"
                      />
                      Select all
                    </label>
                    <button
                      type="button"
                      onClick={() => setActiveNav('claims')}
                      className="inline-flex items-center gap-1 rounded-full bg-slate-900/[0.045] dark:bg-white/[0.08] px-3 py-1.5 text-xs font-semibold text-[#0d1117] dark:text-white hover:bg-slate-900/[0.08] dark:hover:bg-white/[0.14] transition shrink-0"
                    >
                      See all
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
              </div>

              {loadingClaims ? (
                <div className="divide-y divide-black/[0.04] dark:divide-white/[0.05] px-5 sm:px-6">
                  {[0, 1, 2].map((i) => (
                    <div key={i} className="flex items-center gap-4 py-4 animate-pulse">
                      <div className="h-10 w-10 rounded-xl bg-slate-200 dark:bg-white/10 shrink-0" />
                      <div className="flex-1 space-y-2">
                        <div className="h-3.5 w-32 rounded bg-slate-200 dark:bg-white/10" />
                        <div className="h-2.5 w-48 rounded bg-slate-100 dark:bg-white/5" />
                      </div>
                      <div className="h-4 w-16 rounded bg-slate-200 dark:bg-white/10" />
                    </div>
                  ))}
                </div>
              ) : claims.length === 0 ? (
                <div className="py-12 px-4 text-center">
                  <div className="inline-flex h-12 w-12 items-center justify-center rounded-full bg-[#f0f2f5] text-slate-400 mb-3 dark:bg-white/[0.06]">
                    <ReceiptIndianRupee className="h-5 w-5" />
                  </div>
                  <p className="text-sm font-semibold text-[#0d1117] dark:text-white">
                    No receipts yet
                  </p>
                  <p className="text-xs text-slate-400 mt-1">
                    Tap <strong>Sync Gmail</strong> to automatically pull your bills &amp; rides.
                  </p>
                </div>
              ) : (
                <div className="divide-y divide-black/[0.04] dark:divide-white/[0.05]">
                  {claims.slice(0, 6).map((c) => {
                    const gst = c.cgst_inr + c.sgst_inr + c.igst_inr;
                    const checked = selectedIds.has(c.id);
                    return (
                      <div
                        key={c.id}
                        onClick={() => toggleOne(c.id)}
                        className={`group flex items-center gap-3 sm:gap-4 px-5 sm:px-6 py-3.5 cursor-pointer transition active:bg-slate-100/70 ${
                          checked
                            ? 'bg-emerald-50/45 dark:bg-emerald-500/[0.08]'
                            : 'hover:bg-[#f9fafb] dark:hover:bg-white/[0.03]'
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleOne(c.id)}
                          onClick={(e) => e.stopPropagation()}
                          aria-label={`Select ${c.provider} receipt on ${c.claim_date}`}
                          className="h-4 w-4 rounded border-slate-300 text-[#0d1117] focus:ring-[#0d1117] shrink-0"
                        />
                        <BrandLogo provider={c.provider} size="md" />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="text-[14px] font-semibold text-[#0d1117] dark:text-white truncate">
                              {c.provider}
                            </span>
                            <span
                              className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[10px] font-semibold capitalize ${
                                c.category === 'broadband'
                                  ? 'bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300'
                                  : 'bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300'
                              }`}
                            >
                              {c.category}
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 tabular-nums">
                            <span>{c.claim_date}</span>
                            {c.ride_time && <span>· {c.ride_time}</span>}
                            {c.trip_direction && c.trip_direction !== '-' && (
                              <span className="inline-flex rounded bg-slate-100 px-1 py-0 text-[10px] font-semibold text-slate-600 dark:bg-white/10 dark:text-slate-300">
                                {c.trip_direction}
                              </span>
                            )}
                          </div>
                          {(c.pickup || c.drop) ? (
                            <div
                              title={`${c.pickup || 'Not detected'} → ${c.drop || 'Not detected'}`}
                              className="mt-1 flex items-center gap-1 text-[11px] text-slate-600 dark:text-slate-300 min-w-0"
                            >
                              <span className="truncate font-medium">{c.pickup || '—'}</span>
                              <ArrowRight className="h-3 w-3 shrink-0 text-slate-400" />
                              <span className="truncate">{c.drop || '—'}</span>
                            </div>
                          ) : (
                            c.category === 'commute' && (
                              <div className="mt-1 text-[10px] text-amber-600/90 dark:text-amber-400/90">
                                Address not detected — click Expand to inspect
                              </div>
                            )
                          )}
                        </div>
                        <div className="text-right shrink-0">
                          <div className="text-[14px] font-bold tracking-tight tabular-nums text-[#0d1117] dark:text-white">
                            {formatINR(c.amount_inr)}
                          </div>
                          {gst > 0 && (
                            <div className="text-[10px] text-slate-400 tabular-nums mt-0.5">
                              GST {formatINR(gst)}
                            </div>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setActiveClaim(c);
                          }}
                          title="View bill details"
                          aria-label={`View ${c.provider} bill`}
                          className="inline-flex items-center gap-1 rounded-lg border border-black/[0.08] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#0d1117] hover:bg-slate-50 dark:border-white/10 dark:bg-white/[0.06] dark:text-slate-200 dark:hover:bg-white/[0.12] transition shrink-0"
                        >
                          <Maximize2 className="h-3.5 w-3.5" />
                          <span className="hidden sm:inline">Expand</span>
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* Month-Grouped Activity / Claims Feed */}
          {activeNav === 'claims' && (
            <section className="fintech-card overflow-hidden">
              <div className="p-4 sm:p-5 border-b border-black/[0.05] dark:border-white/[0.06] space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  {/* Pill Tabs */}
                  <div className="inline-flex rounded-full bg-[#f0f2f5] p-1 dark:bg-white/[0.06]">
                    {[
                      { id: 'all', label: 'All' },
                      { id: 'commute', label: 'Commute' },
                      { id: 'broadband', label: 'Broadband' },
                    ].map((tab) => (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => setCategory(tab.id)}
                        className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                          category === tab.id
                            ? 'bg-white text-[#0d1117] shadow-sm dark:bg-white/15 dark:text-white'
                            : 'text-slate-500 hover:text-[#0d1117] dark:text-slate-400 dark:hover:text-white'
                        }`}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>

                  {/* Exports */}
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => handleExport('csv')}
                      disabled={!claims.length || exportBusy !== null}
                      className="rounded-full bg-[#f0f2f5] px-3 py-1.5 text-xs font-semibold text-[#0d1117] hover:bg-[#e5e8ed] disabled:opacity-40 dark:bg-white/[0.07] dark:text-slate-200 inline-flex items-center gap-1.5"
                    >
                      <Download className="h-3.5 w-3.5" />
                      CSV
                    </button>
                    <button
                      type="button"
                      onClick={() => handleExport('xlsx')}
                      disabled={!claims.length || exportBusy !== null}
                      className="rounded-full bg-[#f0f2f5] px-3 py-1.5 text-xs font-semibold text-[#0d1117] hover:bg-[#e5e8ed] disabled:opacity-40 dark:bg-white/[0.07] dark:text-slate-200 inline-flex items-center gap-1.5"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" />
                      Excel
                    </button>
                  </div>
                </div>

                {/* Search & Date (mobile-safe, zero horizontal overflow) */}
                <div className="space-y-2.5">
                  <div className="flex items-center gap-2">
                    <div className="relative flex-1 min-w-0">
                      <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                      <input
                        type="text"
                        placeholder="Search merchant, route…"
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        className="w-full min-w-0 rounded-full bg-[#f4f5f7] pl-10 pr-4 py-2.5 sm:py-2 text-base sm:text-xs text-[#0d1117] placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-[var(--ring)] dark:bg-white/[0.06] dark:text-white"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowFilters((v) => !v)}
                      className={`shrink-0 inline-flex items-center justify-center gap-1.5 rounded-full px-3.5 py-2.5 sm:py-2 text-xs font-semibold transition ${
                        showFilters || activeFilterCount > 0
                          ? 'text-white season-accent-bg shadow-sm'
                          : 'bg-[#f4f5f7] text-slate-600 hover:bg-[#e8eaee] dark:bg-white/[0.06] dark:text-slate-300'
                      }`}
                    >
                      <SlidersHorizontal className="h-3.5 w-3.5" />
                      <span className="hidden sm:inline">Filters</span>
                      {activeFilterCount > 0 && (
                        <span className="rounded-full bg-white/25 text-white px-1.5 text-[10px]">
                          {activeFilterCount}
                        </span>
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={() => setNeedsReviewOnly((v) => !v)}
                      title="Show receipts rendered from email or missing a commute route"
                      className={`shrink-0 inline-flex items-center justify-center gap-1.5 rounded-full px-3 py-2.5 sm:py-2 text-xs font-semibold transition ${
                        needsReviewOnly
                          ? 'bg-amber-500 text-white shadow-sm'
                          : 'bg-[#f4f5f7] text-slate-600 hover:bg-[#e8eaee] dark:bg-white/[0.06] dark:text-slate-300'
                      }`}
                    >
                      <span className="hidden sm:inline">Needs Review</span>
                      <span className="sm:hidden">Review</span>
                      {needsReviewCount > 0 && (
                        <span
                          className={`rounded-full px-1.5 text-[10px] tabular-nums ${
                            needsReviewOnly
                              ? 'bg-white/25 text-white'
                              : 'bg-amber-100 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300'
                          }`}
                        >
                          {needsReviewCount}
                        </span>
                      )}
                    </button>
                  </div>

                  {/* Clean 2-column date range on mobile */}
                  <div className="grid grid-cols-2 sm:flex sm:items-center gap-2">
                    <label className="min-w-0 flex flex-col gap-0.5 sm:flex-row sm:items-center sm:gap-1.5">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 pl-2 sm:hidden">
                        From
                      </span>
                      <input
                        type="date"
                        value={startDate}
                        onChange={(e) => setStartDate(e.target.value)}
                        className="w-full min-w-0 rounded-xl sm:rounded-full bg-[#f4f5f7] px-3 py-2 text-xs font-medium text-[#0d1117] dark:bg-white/[0.06] dark:text-slate-200"
                      />
                    </label>
                    <span className="hidden sm:inline text-slate-300 text-xs">–</span>
                    <label className="min-w-0 flex flex-col gap-0.5 sm:flex-row sm:items-center sm:gap-1.5">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 pl-2 sm:hidden">
                        To
                      </span>
                      <input
                        type="date"
                        value={endDate}
                        onChange={(e) => setEndDate(e.target.value)}
                        className="w-full min-w-0 rounded-xl sm:rounded-full bg-[#f4f5f7] px-3 py-2 text-xs font-medium text-[#0d1117] dark:bg-white/[0.06] dark:text-slate-200"
                      />
                    </label>
                  </div>
                </div>

                {/* Active Filter Chips */}
                {(provider !== 'all' ||
                  direction !== 'all' ||
                  scheduleMode !== 'all' ||
                  pickup.trim() !== '' ||
                  drop.trim() !== '' ||
                  search.trim() !== '') && (
                  <div className="flex flex-wrap items-center gap-1.5 pt-1">
                    {provider !== 'all' && (
                      <button
                        type="button"
                        onClick={() => setProvider('all')}
                        className="inline-flex items-center gap-1 rounded-full bg-[#0d1117] text-white dark:bg-white dark:text-[#0d1117] px-2.5 py-1 text-[11px] font-semibold"
                      >
                        {provider} <X className="h-3 w-3" />
                      </button>
                    )}
                    {direction !== 'all' && (
                      <button
                        type="button"
                        onClick={() => setDirection('all')}
                        className="inline-flex items-center gap-1 rounded-full bg-[#f0f2f5] dark:bg-white/10 px-2.5 py-1 text-[11px] font-semibold"
                      >
                        {direction} Trip <X className="h-3 w-3" />
                      </button>
                    )}
                    {scheduleMode !== 'all' && (
                      <button
                        type="button"
                        onClick={() => setScheduleMode('all')}
                        className="inline-flex items-center gap-1 rounded-full bg-[#f0f2f5] dark:bg-white/10 px-2.5 py-1 text-[11px] font-semibold"
                      >
                        {scheduleMode === 'office_days'
                          ? 'Mon–Fri (Excl. Sat/Sun)'
                          : scheduleMode === 'late_night'
                            ? 'Late night'
                            : scheduleMode.replace('_', ' ')}{' '}
                        <X className="h-3 w-3" />
                      </button>
                    )}
                    {pickup.trim() && (
                      <button
                        type="button"
                        onClick={() => setPickup('')}
                        className="inline-flex items-center gap-1 rounded-full bg-[#f0f2f5] dark:bg-white/10 px-2.5 py-1 text-[11px] font-semibold"
                      >
                        From: {pickup} <X className="h-3 w-3" />
                      </button>
                    )}
                    {drop.trim() && (
                      <button
                        type="button"
                        onClick={() => setDrop('')}
                        className="inline-flex items-center gap-1 rounded-full bg-[#f0f2f5] dark:bg-white/10 px-2.5 py-1 text-[11px] font-semibold"
                      >
                        To: {drop} <X className="h-3 w-3" />
                      </button>
                    )}
                    {search.trim() && (
                      <button
                        type="button"
                        onClick={() => setSearch('')}
                        className="inline-flex items-center gap-1 rounded-full bg-[#f0f2f5] dark:bg-white/10 px-2.5 py-1 text-[11px] font-semibold"
                      >
                        “{search}” <X className="h-3 w-3" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={resetFilters}
                      className="text-[11px] font-semibold text-slate-400 hover:text-[#0d1117] dark:hover:text-white px-2"
                    >
                      Clear all
                    </button>
                  </div>
                )}

                {showFilters && (
                  <div className="pt-2 grid grid-cols-2 sm:flex sm:flex-wrap items-center gap-2">
                    <select
                      value={provider}
                      onChange={(e) => setProvider(e.target.value)}
                      className="w-full sm:w-auto min-w-0 rounded-xl sm:rounded-full bg-[#f4f5f7] px-3 py-2 sm:py-1.5 text-xs font-medium text-[#0d1117] dark:bg-white/[0.06] dark:text-slate-200"
                    >
                      <option value="all">All merchants</option>
                      {(data?.filters.providers || []).map((p) => (
                        <option key={p} value={p}>
                          {p}
                        </option>
                      ))}
                    </select>
                    <select
                      value={direction}
                      onChange={(e) => setDirection(e.target.value)}
                      className="w-full sm:w-auto min-w-0 rounded-xl sm:rounded-full bg-[#f4f5f7] px-3 py-2 sm:py-1.5 text-xs font-medium text-[#0d1117] dark:bg-white/[0.06] dark:text-slate-200"
                    >
                      <option value="all">Any direction</option>
                      <option value="Up">Up trip</option>
                      <option value="Down">Down trip</option>
                    </select>
                    <input
                      type="text"
                      placeholder="Pickup contains…"
                      value={pickup}
                      onChange={(e) => setPickup(e.target.value)}
                      className="w-full sm:w-36 min-w-0 rounded-xl sm:rounded-full bg-[#f4f5f7] px-3 py-2 sm:py-1.5 text-xs text-[#0d1117] dark:bg-white/[0.06] dark:text-slate-200"
                    />
                    <input
                      type="text"
                      placeholder="Drop contains…"
                      value={drop}
                      onChange={(e) => setDrop(e.target.value)}
                      className="w-full sm:w-36 min-w-0 rounded-xl sm:rounded-full bg-[#f4f5f7] px-3 py-2 sm:py-1.5 text-xs text-[#0d1117] dark:bg-white/[0.06] dark:text-slate-200"
                    />
                    <select
                      value={scheduleMode}
                      onChange={(e) => setScheduleMode(e.target.value)}
                      className="w-full sm:w-auto min-w-0 rounded-xl sm:rounded-full bg-[#f4f5f7] px-3 py-2 sm:py-1.5 text-xs font-medium text-[#0d1117] dark:bg-white/[0.06] dark:text-slate-200"
                    >
                      <option value="office_days">Mon–Fri (Excl. Sat/Sun)</option>
                      <option value="all">All days (Incl. Sat/Sun)</option>
                      <option value="late_night">Late night</option>
                    </select>
                    <button
                      type="button"
                      onClick={resetFilters}
                      className="justify-self-end sm:ml-auto inline-flex items-center gap-1 text-xs font-semibold text-slate-400 hover:text-[#0d1117] dark:hover:text-white px-2 py-1.5"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Reset
                    </button>
                  </div>
                )}
              </div>

              {/* Select-all strip */}
              {claims.length > 0 && (
                <div className="px-4 sm:px-6 py-2.5 bg-[#fafbfc] dark:bg-white/[0.02] border-b border-black/[0.04] dark:border-white/[0.05] flex items-center justify-between text-xs text-slate-500">
                  <label className="inline-flex items-center gap-2.5 cursor-pointer font-medium">
                    <input
                      type="checkbox"
                      checked={allSelected}
                      onChange={toggleAll}
                      className="h-4 w-4 rounded border-slate-300 text-[#0d1117] focus:ring-[#0d1117]"
                    />
                    Select all ({claims.length})
                  </label>
                  <span className="tabular-nums font-semibold text-[#0d1117] dark:text-white">
                    {formatINR(summary.total_spend)}
                  </span>
                </div>
              )}

              {/* Grouped Feed (clean on mobile AND desktop) */}
              {loadingClaims ? (
                <div className="divide-y divide-black/[0.04] dark:divide-white/[0.05] px-4 sm:px-6">
                  {[0, 1, 2, 3].map((i) => (
                    <div key={i} className="flex items-center gap-4 py-4 animate-pulse">
                      <div className="h-4 w-4 rounded bg-slate-200 dark:bg-white/10" />
                      <div className="h-10 w-10 rounded-xl bg-slate-200 dark:bg-white/10 shrink-0" />
                      <div className="flex-1 space-y-2">
                        <div className="h-3.5 w-32 rounded bg-slate-200 dark:bg-white/10" />
                        <div className="h-2.5 w-48 rounded bg-slate-100 dark:bg-white/5" />
                      </div>
                      <div className="h-4 w-16 rounded bg-slate-200 dark:bg-white/10" />
                    </div>
                  ))}
                </div>
              ) : groupedClaims.length === 0 ? (
                <div className="py-16 px-4 text-center">
                  <div className="inline-flex h-12 w-12 items-center justify-center rounded-full bg-[#f0f2f5] text-slate-400 mb-3 dark:bg-white/[0.06]">
                    <ReceiptIndianRupee className="h-5 w-5" />
                  </div>
                  <p className="text-sm font-semibold text-[#0d1117] dark:text-white">
                    No receipts yet
                  </p>
                  <p className="text-xs text-slate-400 mt-1">
                    Tap <strong>Sync Gmail</strong> to automatically pull your bills &amp; rides.
                  </p>
                </div>
              ) : (
                <div>
                  {groupedClaims.map((group) => (
                    <div key={group.key}>
                      <div className="px-4 sm:px-6 py-2.5 bg-[#f7f8fa] dark:bg-white/[0.025] border-y border-black/[0.03] dark:border-white/[0.04] flex items-center justify-between">
                        <span className="text-[11px] font-bold uppercase tracking-[0.06em] text-slate-500 dark:text-slate-400">
                          {group.label} · {group.items.length}
                        </span>
                        <span className="text-xs font-bold tabular-nums text-slate-600 dark:text-slate-300">
                          {formatINR(group.total)}
                        </span>
                      </div>
                      <div className="divide-y divide-black/[0.04] dark:divide-white/[0.05]">
                        {group.items.map((c) => {
                          const gst = c.cgst_inr + c.sgst_inr + c.igst_inr;
                          const checked = selectedIds.has(c.id);
                          return (
                            <div
                              key={c.id}
                              onClick={() => toggleOne(c.id)}
                              className={`group flex items-center gap-3 sm:gap-4 px-4 sm:px-6 py-3.5 cursor-pointer transition active:bg-slate-100/70 ${
                                checked
                                  ? 'bg-emerald-50/45 dark:bg-emerald-500/[0.08]'
                                  : 'hover:bg-[#f9fafb] dark:hover:bg-white/[0.025]'
                              }`}
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => toggleOne(c.id)}
                                onClick={(e) => e.stopPropagation()}
                                aria-label={`Select ${c.provider} receipt on ${c.claim_date}`}
                                className="h-4 w-4 rounded border-slate-300 text-[#0d1117] focus:ring-[#0d1117] shrink-0"
                              />
                              <BrandLogo provider={c.provider} size="md" />
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="text-[14px] font-semibold text-[#0d1117] dark:text-white truncate">
                                    {c.provider}
                                  </span>
                                  <span
                                    className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[10px] font-semibold capitalize ${
                                      c.category === 'broadband'
                                        ? 'bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300'
                                        : 'bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300'
                                    }`}
                                  >
                                    {c.category}
                                  </span>
                                  {c.trip_direction && (
                                    <span className="inline-flex rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-white/10 dark:text-slate-300">
                                      {c.trip_direction}
                                    </span>
                                  )}
                                </div>

                                <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                                  <span className="tabular-nums font-medium">{c.claim_date}</span>
                                  {c.ride_time && <span className="tabular-nums">· {c.ride_time}</span>}
                                  {c.invoice_id && c.invoice_id !== '-' && (
                                    <span className="font-mono text-[10px] text-slate-400">
                                      · #{c.invoice_id}
                                    </span>
                                  )}
                                  <span
                                    className={`inline-flex items-center rounded px-1.5 py-px text-[9px] font-semibold uppercase tracking-wide ${
                                      isEmailRenderedReceipt(c.source_file)
                                        ? 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300'
                                        : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                                    }`}
                                  >
                                    {isEmailRenderedReceipt(c.source_file) ? 'Email PDF' : 'Original PDF'}
                                  </span>
                                </div>

                                {(c.pickup || c.drop) ? (
                                  <div
                                    title={`${c.pickup || 'Not detected'} → ${c.drop || 'Not detected'}`}
                                    className="mt-1 flex flex-wrap items-center gap-x-1 gap-y-0.5 text-[11px] leading-snug text-slate-600 dark:text-slate-300 min-w-0"
                                  >
                                    <span className="font-medium break-words">{c.pickup || '—'}</span>
                                    <ArrowRight className="h-3 w-3 shrink-0 text-slate-400" />
                                    <span className="break-words">{c.drop || '—'}</span>
                                  </div>
                                ) : c.category === 'commute' ? (
                                  <div className="mt-1 text-[10px] text-amber-600/90 dark:text-amber-400/90">
                                    Address not detected — click Expand to inspect
                                  </div>
                                ) : (
                                  c.source_file && (
                                    <div className="mt-1 font-mono text-[10px] text-slate-400 truncate">
                                      {c.source_file}
                                    </div>
                                  )
                                )}

                                {c.gstin && c.gstin !== '-' && (
                                  <div className="mt-0.5 font-mono text-[10px] text-slate-400 truncate">
                                    GSTIN: {c.gstin}
                                  </div>
                                )}
                              </div>
                              <div className="text-right shrink-0">
                                <div className="text-[15px] font-bold tracking-tight tabular-nums text-[#0d1117] dark:text-white">
                                  {formatINR(c.amount_inr)}
                                </div>
                                {gst > 0 ? (
                                  <div className="text-[10px] text-slate-400 tabular-nums mt-0.5">
                                    GST {formatINR(gst)}
                                  </div>
                                ) : (
                                  <div className="text-[10px] text-slate-300 dark:text-slate-600 mt-0.5">
                                    No GST
                                  </div>
                                )}
                              </div>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setActiveClaim(c);
                                }}
                                title="View bill details"
                                aria-label={`View ${c.provider} bill`}
                                className="inline-flex items-center gap-1 rounded-lg border border-black/[0.08] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#0d1117] hover:bg-slate-50 dark:border-white/10 dark:bg-white/[0.06] dark:text-slate-200 dark:hover:bg-white/[0.12] transition shrink-0"
                              >
                                <Maximize2 className="h-3.5 w-3.5" />
                                <span className="hidden sm:inline">Expand</span>
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </main>
      </div>

      {/* Floating Pill Selection Dock (one-thumb export CTA) */}
      {selectedIds.size > 0 && (
        <div className="fixed bottom-[calc(76px+env(safe-area-inset-bottom))] lg:bottom-7 left-1/2 -translate-x-1/2 z-40 w-[calc(100%-1.5rem)] sm:w-[calc(100%-2rem)] max-w-md flex items-center justify-between gap-2.5 rounded-full bg-[#0d1117]/95 dark:bg-white/95 backdrop-blur-xl px-3.5 sm:px-4 py-2 text-white dark:text-[#0d1117] shadow-2xl animate-fade-up">
          <div className="text-xs flex items-center gap-2 min-w-0 pl-0.5">
            <span className="inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-emerald-500 text-white px-1.5 text-[11px] font-bold shrink-0 tabular-nums">
              {selectedIds.size}
            </span>
            <div className="min-w-0 leading-tight">
              <div className="font-bold tabular-nums text-[13px] truncate">
                {formatINR(selectedTotal)}
              </div>
              <div className="text-[10px] opacity-60 hidden sm:block">selected</div>
            </div>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={handleBulkDelete}
              title="Delete selected receipts"
              aria-label="Delete selected receipts"
              className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-rose-500/20 text-rose-300 dark:bg-rose-500/15 dark:text-rose-600 hover:bg-rose-500/35 active:scale-95 transition"
            >
              <Trash2 className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => handleExport('zip')}
              disabled={exportBusy !== null}
              className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full bg-emerald-500 hover:bg-emerald-400 px-3.5 py-1.5 text-xs font-bold text-white active:scale-[0.96] disabled:opacity-50 transition"
            >
              <FileArchive className="h-3.5 w-3.5" />
              Export {selectedIds.size}
            </button>
            <button
              type="button"
              onClick={() => setSelectedIds(new Set())}
              className="inline-flex h-9 w-9 items-center justify-center rounded-full opacity-65 hover:opacity-100 active:scale-95 transition"
              aria-label="Clear selection"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {/* Mobile / Tablet Bottom Navigation Bar */}
      <nav className="lg:hidden fixed bottom-0 inset-x-0 z-30 border-t border-slate-900/[0.07] bg-white/95 backdrop-blur-xl pb-[env(safe-area-inset-bottom)] shadow-[0_-4px_20px_-8px_rgba(15,23,42,0.12)] dark:border-white/[0.08] dark:bg-[#0f1623]/95">
        <div className="grid grid-cols-5 h-[62px] px-1">
          <button
            type="button"
            onClick={() => setActiveNav('overview')}
            className={`flex flex-col items-center justify-center gap-1 text-[10px] font-semibold transition ${
              activeNav === 'overview' ? 'season-accent-text' : 'text-slate-400'
            }`}
          >
            <LayoutDashboard className="h-5 w-5" />
            Home
          </button>
          <button
            type="button"
            onClick={() => setActiveNav('claims')}
            className={`relative flex flex-col items-center justify-center gap-1 text-[10px] font-semibold transition ${
              activeNav === 'claims' ? 'season-accent-text' : 'text-slate-400'
            }`}
          >
            <ReceiptIndianRupee className="h-5 w-5" />
            Activity
            {summary.claim_count > 0 && (
              <span className="absolute top-1.5 right-2 rounded-full season-accent-bg text-white text-[9px] font-bold px-1.5 leading-tight tabular-nums">
                {summary.claim_count}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setSyncOpen(true)}
            className="flex flex-col items-center justify-center gap-1 text-[10px] font-semibold season-accent-text"
          >
            <div className="h-8 w-8 rounded-full season-accent-bg text-white flex items-center justify-center shadow-sm -mt-1">
              <RefreshCw className="h-4 w-4" />
            </div>
          </button>
          <button
            type="button"
            onClick={() => setActiveNav('analytics')}
            className={`flex flex-col items-center justify-center gap-1 text-[10px] font-semibold transition ${
              activeNav === 'analytics' ? 'season-accent-text' : 'text-slate-400'
            }`}
          >
            <BarChart3 className="h-5 w-5" />
            Insights
          </button>
          <button
            type="button"
            onClick={() => setActiveNav('settings')}
            className={`flex flex-col items-center justify-center gap-1 text-[10px] font-semibold transition ${
              activeNav === 'settings' ? 'season-accent-text' : 'text-slate-400'
            }`}
          >
            <Settings className="h-5 w-5" />
            Settings
          </button>
        </div>
      </nav>

      {/* Toast */}
      {toast && (
        <div className="fixed top-[calc(4rem+env(safe-area-inset-top))] lg:top-auto lg:bottom-7 right-4 left-4 sm:left-auto z-50 inline-flex items-center justify-center sm:justify-start gap-2.5 rounded-full bg-[#0d1117]/95 dark:bg-white/95 backdrop-blur-xl text-white dark:text-[#0d1117] pl-4 pr-3 py-2.5 text-xs font-semibold shadow-2xl animate-fade-up">
          <CheckCircle2 className="h-4 w-4 text-emerald-400 dark:text-emerald-600 shrink-0" />
          <span>{toast}</span>
          {undoIds && undoIds.length > 0 && (
            <button
              type="button"
              onClick={async () => {
                const ids = undoIds;
                setUndoIds(null);
                await handleRestoreClaims(ids);
              }}
              className="inline-flex items-center gap-1 rounded-full bg-emerald-500/25 dark:bg-emerald-600/20 text-emerald-300 dark:text-emerald-700 px-2.5 py-0.5 text-[11px] font-bold hover:bg-emerald-500/40 transition shrink-0"
            >
              Undo
            </button>
          )}
          {/fail|error|unable|denied/i.test(toast) && (
            <a
              href={FEEDBACK_FORM_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 rounded-full bg-white/15 dark:bg-black/10 px-2.5 py-0.5 text-[11px] font-semibold hover:bg-white/25 dark:hover:bg-black/20 transition shrink-0"
            >
              Report
              <ExternalLink className="h-3 w-3" />
            </a>
          )}
          <button
            type="button"
            onClick={() => setToast(null)}
            aria-label="Dismiss notification"
            className="ml-1 rounded-full p-0.5 opacity-60 hover:opacity-100 transition"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <ReceiptDrawer
        claim={activeClaim}
        onClose={() => setActiveClaim(null)}
        selected={activeClaim ? selectedIds.has(activeClaim.id) : false}
        onToggleSelect={toggleOne}
        onDelete={async (id) => handleDeleteClaims([id])}
        onUpdate={handleUpdateClaim}
        hasNextReview={Boolean(
          activeClaim &&
            claims.some((c) => c.id !== activeClaim.id && claimNeedsReview(c))
        )}
        onSaveAndNext={async (id, payload) => {
          await handleUpdateClaim(id, payload);
          const next = claims.find((c) => c.id !== id && claimNeedsReview(c)) || null;
          setActiveClaim(next);
        }}
        appVersion={config?.version}
        gitSha={config?.git_sha}
        mode={config?.public_mode ? 'public' : 'local'}
      />

      <SyncModal
        open={syncOpen}
        onClose={() => setSyncOpen(false)}
        config={config}
        onSync={handleSync}
      />

      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onNavigate={setActiveNav}
        onCategory={setCategory}
        onPreset={applyDatePreset}
        onSync={() => setSyncOpen(true)}
        onExportZip={() => handleExport('zip')}
        onToggleTheme={() => setDark((d) => !d)}
        dark={dark}
      />
      <LegalModal tab={legalTab} onChangeTab={setLegalTab} onClose={() => setLegalTab(null)} />
    </div>
  );
}
