import { useEffect, useState } from 'react';
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  FileArchive,
  Lock,
  Mail,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { BrandLogo, KOLKATA_BRANDS } from './BrandLogo';
import { LegalModal, type LegalTab } from './LegalModal';
import { Reveal } from './Reveal';

interface Props {
  onSignIn: () => void;
  loading: boolean;
  oauthConfigured: boolean;
  error?: string | null;
  onContinueLocal?: () => void;
}

function GoogleIcon() {
  return (
    <svg className="h-[18px] w-[18px] shrink-0" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
      />
      <path
        fill="#34A853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
      />
      <path
        fill="#FBBC05"
        d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
      />
      <path
        fill="#EA4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
      />
    </svg>
  );
}

interface SampleReceipt {
  id: string;
  provider: string;
  from: string;
  subject: string;
  rawSnippet: string;
  category: string;
  date: string;
  time: string;
  route: string;
  invoice: string;
  base: string;
  cgst: string;
  sgst: string;
  total: string;
}

const SAMPLES: SampleReceipt[] = [
  {
    id: 'uber',
    provider: 'Uber',
    from: 'noreply@uber.com',
    subject: 'Your Thursday morning trip with Uber',
    rawSnippet:
      'Total Fare ₹640.00 · Trip: Salt Lake Sec V → NSCBI Airport · 08:14 AM · CGST ₹15.24 + SGST ₹15.24 · Invoice #UBR-94821',
    category: 'Commute',
    date: '18 Dec',
    time: '08:14 AM',
    route: 'Salt Lake Sec V → Airport',
    invoice: 'UBR-94821',
    base: '₹609.52',
    cgst: '₹15.24',
    sgst: '₹15.24',
    total: '₹640.00',
  },
  {
    id: 'jiofiber',
    provider: 'JioFiber',
    from: 'bills@jio.com',
    subject: 'Your JioFiber monthly tax invoice is ready',
    rawSnippet:
      'Plan: 150 Mbps Unlimited · Amount Due ₹1,179.00 · Taxable ₹999.15 · CGST (9%) ₹89.92 + SGST (9%) ₹89.93 · Bill #JF-261204',
    category: 'Broadband',
    date: '12 Dec',
    time: 'Monthly Bill',
    route: 'Home Office Internet',
    invoice: 'JF-261204',
    base: '₹999.15',
    cgst: '₹89.92',
    sgst: '₹89.93',
    total: '₹1,179.00',
  },
  {
    id: 'yatri',
    provider: 'Yatri Sathi',
    from: 'receipts@yatrisathi.in',
    subject: 'Ride Receipt — Park Street to New Town',
    rawSnippet:
      'Fare Paid ₹315.00 · Pickup: Park Street Metro · Drop: Action Area II · 09:02 PM · GST included · Trip #YS-77410',
    category: 'Commute',
    date: '09 Dec',
    time: '09:02 PM',
    route: 'Park Street → New Town',
    invoice: 'YS-77410',
    base: '₹300.00',
    cgst: '₹7.50',
    sgst: '₹7.50',
    total: '₹315.00',
  },
  {
    id: 'rapido',
    provider: 'Rapido',
    from: 'support@rapido.bike',
    subject: 'Your Rapido Auto Ride Invoice',
    rawSnippet:
      'Total Paid ₹142.00 · Karunamoyee → Ecospace · 09:41 AM · CGST ₹3.38 + SGST ₹3.38 · Ride ID #RPD-50291',
    category: 'Commute',
    date: '05 Dec',
    time: '09:41 AM',
    route: 'Karunamoyee → Ecospace',
    invoice: 'RPD-50291',
    base: '₹135.24',
    cgst: '₹3.38',
    sgst: '₹3.38',
    total: '₹142.00',
  },
];

export function LoginGate({ onSignIn, loading, oauthConfigured, error, onContinueLocal }: Props) {
  const [legalTab, setLegalTab] = useState<LegalTab | null>(null);
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [mode, setMode] = useState<'parsed' | 'raw'>('parsed');
  const [paused, setPaused] = useState(false);

  // Subtle auto-cycle through samples like Stripe/Google interactive demos
  useEffect(() => {
    if (paused) return;
    const id = window.setInterval(() => {
      setSelectedIdx((i) => (i + 1) % SAMPLES.length);
      setMode('parsed');
    }, 4500);
    return () => clearInterval(id);
  }, [paused]);

  const active = SAMPLES[selectedIdx];

  return (
    <div className="min-h-screen bg-white dark:bg-[#090b10] text-[#0d1117] dark:text-white overflow-x-hidden">
      {/* Minimal Sticky Top Navigation */}
      <header className="sticky top-0 z-40 border-b border-black/[0.06] dark:border-white/[0.07] bg-white/85 dark:bg-[#090b10]/85 backdrop-blur-xl">
        <div className="mx-auto max-w-[1200px] px-5 sm:px-8 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <img src="/icon.png" alt="ClaimPulse" className="h-8 w-8 rounded-xl object-cover" />
            <span className="text-[15px] font-bold tracking-[-0.02em]">ClaimPulse</span>
          </div>

          <nav className="hidden md:flex items-center gap-8 text-[13px] font-medium text-slate-500 dark:text-slate-400">
            <a href="#how" className="hover:text-[#0d1117] dark:hover:text-white transition">
              Architecture
            </a>
            <a href="#apps" className="hover:text-[#0d1117] dark:hover:text-white transition">
              Supported Apps
            </a>
            <a href="#about" className="hover:text-[#0d1117] dark:hover:text-white transition">
              About
            </a>
            <a href="#privacy" className="hover:text-[#0d1117] dark:hover:text-white transition">
              Privacy
            </a>
          </nav>
        </div>
      </header>

      <main>
        {/* CHAPTER 1: ASYMMETRIC SPLIT HERO + LIVE INTERACTIVE DEMO */}
        <section className="mx-auto max-w-[1200px] px-5 sm:px-8 pt-12 sm:pt-20 pb-16 sm:pb-24">
          <div className="grid lg:grid-cols-12 gap-12 lg:gap-10 items-center">
            {/* Left Editorial Copy */}
            <div className="lg:col-span-6 space-y-6 animate-fade-up">
              <h1 className="text-[42px] sm:text-[62px] lg:text-[68px] font-bold tracking-[-0.045em] leading-[1.02] text-[#0d1117] dark:text-white">
                Receipts in.
                <br />
                <span className="text-emerald-600 dark:text-emerald-400">Claims out.</span>
              </h1>

              <p className="text-[16px] sm:text-[19px] text-slate-500 dark:text-slate-400 max-w-md leading-[1.55]">
                Connect Gmail once. ClaimPulse extracts fares, GST splits, and routes from your
                ride &amp; broadband bills — then builds a clean claim ZIP in seconds.
              </p>

              {error && (
                <div className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300 max-w-md">
                  Sign-in error: {error}
                </div>
              )}

              {!oauthConfigured && (
                <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300 max-w-md">
                  Set <code className="font-mono font-semibold">GOOGLE_CLIENT_ID</code> and{' '}
                  <code className="font-mono font-semibold">GOOGLE_CLIENT_SECRET</code> in{' '}
                  <code className="font-mono">.env</code> to enable Google Sign-In.
                </div>
              )}

              <div className="pt-2 flex flex-col sm:flex-row sm:items-center gap-3">
                <button
                  type="button"
                  onClick={onSignIn}
                  disabled={loading || !oauthConfigured}
                  className="inline-flex items-center justify-center gap-3 rounded-full bg-[#0d1117] dark:bg-white text-white dark:text-[#0d1117] px-7 py-3.5 text-[14px] font-semibold shadow-lg shadow-slate-900/10 hover:opacity-90 active:scale-[0.98] transition disabled:opacity-45"
                >
                  <span className="h-6 w-6 rounded-full bg-white flex items-center justify-center">
                    <GoogleIcon />
                  </span>
                  <span>{loading ? 'Redirecting…' : 'Continue with Google'}</span>
                  <ArrowRight className="h-4 w-4 opacity-60" />
                </button>

                {onContinueLocal && (
                  <button
                    type="button"
                    onClick={onContinueLocal}
                    className="inline-flex items-center justify-center gap-1.5 rounded-full px-5 py-3.5 text-[14px] font-semibold text-slate-600 hover:text-[#0d1117] hover:bg-slate-100 dark:text-slate-300 dark:hover:text-white dark:hover:bg-white/10 transition"
                  >
                    Open Local
                    <ArrowUpRight className="h-4 w-4 opacity-60" />
                  </button>
                )}
              </div>

              <div className="pt-2 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-xs text-slate-400 font-medium">
                <span className="inline-flex items-center gap-1.5">
                  <Lock className="h-3.5 w-3.5" /> Read-only Gmail
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" /> OAuth 2.0 PKCE
                </span>
                <span>Open source · Free</span>
              </div>
            </div>

            {/* Right Interactive "Show, Don't Tell" Transformer */}
            <div
              className="lg:col-span-6 animate-fade-up"
              style={{ animationDelay: '100ms' }}
              onMouseEnter={() => setPaused(true)}
              onMouseLeave={() => setPaused(false)}
            >
              <div className="rounded-[28px] bg-[#f4f5f7] dark:bg-[#12151c] border border-black/[0.06] dark:border-white/[0.08] p-4 sm:p-6 shadow-[0_24px_70px_-24px_rgba(13,17,23,0.18)]">
                {/* Interactive Provider Switcher */}
                <div className="flex items-center justify-between gap-2 pb-4 border-b border-black/[0.06] dark:border-white/[0.07]">
                  <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
                    {SAMPLES.map((s, idx) => (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => {
                          setSelectedIdx(idx);
                          setPaused(true);
                        }}
                        className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold whitespace-nowrap transition ${
                          idx === selectedIdx
                            ? 'bg-white text-[#0d1117] shadow-sm dark:bg-white/15 dark:text-white'
                            : 'text-slate-500 hover:text-[#0d1117] dark:text-slate-400'
                        }`}
                      >
                        <BrandLogo provider={s.provider} size="sm" className="!h-5 !w-5 !rounded-md !border-0 !shadow-none" />
                        <span className="hidden sm:inline">{s.provider}</span>
                      </button>
                    ))}
                  </div>

                  {/* Raw vs Extracted toggle */}
                  <div className="inline-flex rounded-full bg-black/[0.05] dark:bg-white/[0.07] p-0.5 shrink-0">
                    <button
                      type="button"
                      onClick={() => setMode('raw')}
                      className={`rounded-full px-2.5 py-1 text-[10px] font-semibold transition ${
                        mode === 'raw'
                          ? 'bg-white text-[#0d1117] shadow-sm dark:bg-white/20 dark:text-white'
                          : 'text-slate-500'
                      }`}
                    >
                      Email
                    </button>
                    <button
                      type="button"
                      onClick={() => setMode('parsed')}
                      className={`rounded-full px-2.5 py-1 text-[10px] font-semibold transition ${
                        mode === 'parsed'
                          ? 'bg-[#0d1117] text-white dark:bg-emerald-500 dark:text-[#0d1117]'
                          : 'text-slate-500'
                      }`}
                    >
                      Claim
                    </button>
                  </div>
                </div>

                {/* Live Transformer Body */}
                <div key={`${active.id}-${mode}`} className="pt-5 animate-fade-up min-h-[268px] flex flex-col justify-between">
                  {mode === 'raw' ? (
                    <div className="rounded-2xl bg-white dark:bg-[#0a0c10] border border-black/[0.06] dark:border-white/[0.08] p-5 space-y-4 flex-1">
                      <div className="flex items-center gap-2 text-xs text-slate-400 font-mono">
                        <Mail className="h-3.5 w-3.5" />
                        <span className="truncate">{active.from}</span>
                      </div>
                      <div className="text-[15px] font-bold tracking-tight">
                        {active.subject}
                      </div>
                      <p className="text-xs sm:text-[13px] font-mono leading-relaxed text-slate-500 dark:text-slate-400 bg-[#f7f8fa] dark:bg-white/[0.03] rounded-xl p-4">
                        {active.rawSnippet}
                      </p>
                      <button
                        type="button"
                        onClick={() => setMode('parsed')}
                        className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-600 dark:text-emerald-400 hover:underline"
                      >
                        See extracted claim <ArrowRight className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : (
                    <div className="rounded-2xl bg-white dark:bg-[#0a0c10] border border-black/[0.06] dark:border-white/[0.08] p-5 sm:p-6 flex flex-col justify-between flex-1">
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-center gap-3">
                          <BrandLogo provider={active.provider} size="md" />
                          <div>
                            <div className="text-base font-bold leading-tight">{active.provider}</div>
                            <div className="text-xs text-slate-400 mt-0.5">
                              {active.date} · {active.time}
                            </div>
                          </div>
                        </div>
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 dark:bg-emerald-500/15 px-2.5 py-1 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                          <Check className="h-3 w-3" /> Verified
                        </span>
                      </div>

                      <div className="mt-5 py-4 border-y border-black/[0.05] dark:border-white/[0.06] flex items-baseline justify-between gap-2">
                        <div>
                          <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400">
                            {active.category} · {active.invoice}
                          </div>
                          <div className="text-xs sm:text-sm font-medium text-slate-600 dark:text-slate-300 mt-1">
                            {active.route}
                          </div>
                        </div>
                        <div className="text-2xl sm:text-3xl font-bold tracking-[-0.03em] tabular-nums shrink-0">
                          {active.total}
                        </div>
                      </div>

                      <div className="mt-4 grid grid-cols-3 gap-2 text-xs tabular-nums">
                        <div className="rounded-xl bg-[#f7f8fa] dark:bg-white/[0.04] px-3 py-2">
                          <div className="text-[10px] text-slate-400">Taxable</div>
                          <div className="font-semibold mt-0.5">{active.base}</div>
                        </div>
                        <div className="rounded-xl bg-[#f7f8fa] dark:bg-white/[0.04] px-3 py-2">
                          <div className="text-[10px] text-slate-400">CGST</div>
                          <div className="font-semibold mt-0.5">{active.cgst}</div>
                        </div>
                        <div className="rounded-xl bg-[#f7f8fa] dark:bg-white/[0.04] px-3 py-2">
                          <div className="text-[10px] text-slate-400">SGST</div>
                          <div className="font-semibold mt-0.5">{active.sgst}</div>
                        </div>
                      </div>
                    </div>
                  )}
                </div>

                <div className="pt-3.5 flex items-center justify-between text-[11px] text-slate-400">
                  <span>Click any provider above to preview live extraction</span>
                  <span className="font-mono text-emerald-600 dark:text-emerald-400">SHA-256</span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* CHAPTER 2: FULL-BLEED DARK OBSIDIAN STORY BAND (Apple / Stripe style) */}
        <section id="how" className="bg-[#0a0c10] text-white py-20 sm:py-28">
          <div className="mx-auto max-w-[1200px] px-5 sm:px-8">
            <Reveal>
              <div className="max-w-2xl mb-14 sm:mb-20">
                <p className="text-xs font-semibold uppercase tracking-[0.14em] text-emerald-400 mb-3">
                  How it works
                </p>
                <h2 className="text-3xl sm:text-5xl font-bold tracking-[-0.035em] leading-[1.08]">
                  Zero spreadsheets. Zero missed bills.
                </h2>
              </div>
            </Reveal>

            <div className="divide-y divide-white/10 border-y border-white/10">
              {[
                {
                  num: '01',
                  icon: Mail,
                  title: 'Connect with read-only OAuth',
                  desc: 'PKCE-secured Google Sign-In scans only matching ride and broadband receipts. Never sends, edits, or deletes email.',
                },
                {
                  num: '02',
                  icon: Zap,
                  title: 'Extract GST, routes & timing',
                  desc: 'Deterministic rules run first for instant accuracy, with optional Gemini or Groq fallback for tricky PDF layouts.',
                },
                {
                  num: '03',
                  icon: FileArchive,
                  title: 'Export one clean claim ZIP',
                  desc: 'Filter by Up/Down trips, office days, or financial year — download original PDFs, formatted Excel, and CSV together.',
                },
              ].map((step, i) => (
                <Reveal key={step.num} delay={i * 80}>
                  <div className="py-8 sm:py-10 grid md:grid-cols-12 gap-4 md:gap-8 items-center">
                    <div className="md:col-span-2 flex items-center gap-3 text-slate-500 font-mono text-sm">
                      <span>{step.num}</span>
                      <step.icon className="h-4 w-4 text-emerald-400" />
                    </div>
                    <h3 className="md:col-span-4 text-xl sm:text-2xl font-semibold tracking-tight">
                      {step.title}
                    </h3>
                    <p className="md:col-span-6 text-sm sm:text-base text-slate-400 leading-relaxed">
                      {step.desc}
                    </p>
                  </div>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        {/* CHAPTER 3: QUIET EDITORIAL PROVIDERS BAND */}
        <section id="apps" className="mx-auto max-w-[1200px] px-5 sm:px-8 py-20 sm:py-24">
          <Reveal>
            <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 mb-12">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400 mb-2">
                  Supported Apps
                </p>
                <h2 className="text-2xl sm:text-4xl font-bold tracking-[-0.03em]">
                  Ready for the receipts in your inbox.
                </h2>
              </div>
              <p className="text-sm text-slate-500 max-w-sm">
                Works automatically with PDF attachments, linked invoices, and email-body ride
                receipts.
              </p>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 border-t border-l border-black/[0.06] dark:border-white/[0.07]">
              {KOLKATA_BRANDS.map((brand) => (
                <a
                  key={brand.id}
                  href={brand.website}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="group p-6 sm:p-7 border-r border-b border-black/[0.06] dark:border-white/[0.07] hover:bg-[#f7f8fa] dark:hover:bg-white/[0.03] transition flex flex-col justify-between gap-5"
                >
                  <div className="flex items-center justify-between">
                    <BrandLogo provider={brand.name} size="md" />
                    <ArrowUpRight className="h-4 w-4 text-slate-300 group-hover:text-[#0d1117] dark:group-hover:text-white transition" />
                  </div>
                  <div>
                    <div className="text-sm font-bold">{brand.name}</div>
                    <div className="text-xs text-slate-400 mt-0.5">{brand.tagline}</div>
                  </div>
                </a>
              ))}
            </div>
          </Reveal>
        </section>

        {/* CHAPTER 4: ABOUT & MAKER'S STORY */}
        <section
          id="about"
          className="border-t border-black/[0.06] dark:border-white/[0.07] bg-white dark:bg-[#090b10] py-20 sm:py-28"
        >
          <div className="mx-auto max-w-[1200px] px-5 sm:px-8">
            <Reveal>
              <div className="grid lg:grid-cols-12 gap-10 lg:gap-14 items-start">
                {/* Creator Card */}
                <div className="lg:col-span-4 space-y-5">
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.14em] text-emerald-600 dark:text-emerald-400 mb-2">
                      About the Creator
                    </p>
                    <h2 className="text-2xl sm:text-4xl font-bold tracking-[-0.03em] leading-[1.1]">
                      Built out of a real month-end headache.
                    </h2>
                  </div>

                  <div className="rounded-3xl border border-black/[0.06] dark:border-white/[0.08] bg-[#f7f8fa] dark:bg-white/[0.03] p-6 space-y-4">
                    <div className="flex items-center gap-3.5">
                      <img
                        src="/creator.png"
                        alt="Tamal Barman"
                        className="h-14 w-14 rounded-2xl object-cover object-top shadow-sm ring-1 ring-emerald-500/25 shrink-0"
                      />
                      <div>
                        <div className="text-sm font-bold text-[#0d1117] dark:text-white">
                          Tamal Barman
                        </div>
                        <div className="text-xs text-slate-500 dark:text-slate-400">
                          Creator &amp; Inventor of ClaimPulse
                        </div>
                      </div>
                    </div>
                    <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                      Designed and engineered ClaimPulse from scratch to turn messy inbox bills
                      into effortless, audit-ready reimbursement packages — with privacy first.
                    </p>
                    <div className="flex flex-wrap items-center gap-4 pt-1">
                      <a
                        href="https://www.linkedin.com/in/tammalbarman/"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0A66C2] dark:text-sky-400 hover:opacity-80 transition"
                      >
                        <svg className="h-3.5 w-3.5 fill-current shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                          <path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 15.5v-5.3a3.26 3.26 0 0 0-3.26-3.26c-.85 0-1.84.52-2.28 1.3v-1.11h-2.79v8.37h2.79v-4.93c0-.77.62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.75M6.88 8.56a1.68 1.68 0 0 0 1.68-1.68c0-.93-.75-1.69-1.68-1.69a1.69 1.69 0 0 0-1.69 1.69c0 .93.76 1.68 1.69 1.68m1.39 9.94v-8.37H5.5v8.37h2.77z" />
                        </svg>
                        <span>LinkedIn</span>
                        <ArrowUpRight className="h-3.5 w-3.5" />
                      </a>
                      <a
                        href="https://github.com/tamalbarman/commute-claim-agent"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0d1117] dark:text-white hover:text-emerald-600 dark:hover:text-emerald-400 transition"
                      >
                        <span>GitHub</span>
                        <ArrowUpRight className="h-3.5 w-3.5" />
                      </a>
                    </div>
                  </div>
                </div>

                {/* Origin Story Beats */}
                <div className="lg:col-span-8 divide-y divide-black/[0.06] dark:divide-white/[0.08] border-t border-black/[0.06] dark:border-white/[0.08]">
                  {[
                    {
                      tag: '01 · The Problem',
                      title: 'Every month-end felt like manual data entry.',
                      body: 'Hunting through Gmail for Uber, Ola, Rapido, Yatri Sathi, and JioFiber invoices — downloading PDFs one by one and copying fares, dates, GST splits, and routes into spreadsheets — wasted hours every single month.',
                    },
                    {
                      tag: '02 · The Idea',
                      title: 'Let software read the receipts so you never have to.',
                      body: 'Every ride and broadband bill was already sitting in Gmail. The idea behind ClaimPulse was simple: use read-only Google OAuth 2.0 to find receipts automatically, combine deterministic parsing with safe AI fallback, and keep every file isolated under the user’s control.',
                    },
                    {
                      tag: '03 · Today',
                      title: 'From a personal script to a complete claim studio.',
                      body: 'What began as a quick automation for my own commute claims grew into ClaimPulse — featuring real-time spend analytics, top route corridors, branded PDF statements, Excel/CSV reports, and one-click ZIP claim bundles.',
                    },
                  ].map((chapter) => (
                    <div key={chapter.tag} className="py-7 sm:py-8 grid sm:grid-cols-12 gap-3 sm:gap-6">
                      <div className="sm:col-span-3 font-mono text-[11px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 pt-1">
                        {chapter.tag}
                      </div>
                      <div className="sm:col-span-9 space-y-2">
                        <h3 className="text-lg sm:text-xl font-bold tracking-tight text-[#0d1117] dark:text-white">
                          {chapter.title}
                        </h3>
                        <p className="text-sm text-slate-500 dark:text-slate-400 leading-relaxed">
                          {chapter.body}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </Reveal>
          </div>
        </section>

        {/* CHAPTER 5: PRIVACY & FINAL MINIMAL CTA */}
        <section id="privacy" className="border-t border-black/[0.06] dark:border-white/[0.07] bg-[#f7f8fa] dark:bg-[#0d1017] py-20 sm:py-28">
          <Reveal>
            <div className="mx-auto max-w-2xl px-5 sm:px-8 text-center space-y-6">
              <div className="inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-[#0d1117] dark:bg-white text-emerald-400 dark:text-emerald-600 shadow-sm">
                <ShieldCheck className="h-6 w-6" />
              </div>
              <h2 className="text-3xl sm:text-5xl font-bold tracking-[-0.035em] leading-[1.08]">
                Private by default.
                <br />
                Built to be trusted.
              </h2>
              <p className="text-sm sm:text-base text-slate-500 dark:text-slate-400 leading-relaxed">
                Isolated per-user workspaces, HttpOnly session cookies, prompt-injection quarantine,
                and strict PDF caps — zero data leaves your control.
              </p>
              <div className="pt-2 flex flex-col sm:flex-row items-center justify-center gap-3">
                <button
                  type="button"
                  onClick={onSignIn}
                  disabled={loading || !oauthConfigured}
                  className="w-full sm:w-auto inline-flex items-center justify-center gap-3 rounded-full bg-[#0d1117] dark:bg-white text-white dark:text-[#0d1117] px-8 py-3.5 text-sm font-semibold shadow-lg hover:opacity-90 active:scale-[0.98] transition disabled:opacity-45"
                >
                  <span className="h-6 w-6 rounded-full bg-white flex items-center justify-center">
                    <GoogleIcon />
                  </span>
                  <span>{loading ? 'Redirecting…' : 'Start free with Google'}</span>
                </button>
              </div>
            </div>
          </Reveal>
        </section>
      </main>

      <footer className="border-t border-black/[0.06] dark:border-white/[0.07] bg-white dark:bg-[#090b10] py-8">
        <div className="mx-auto max-w-[1200px] px-5 sm:px-8 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-slate-400">
          <div className="flex items-center gap-2 font-semibold text-slate-700 dark:text-slate-200">
            <img src="/icon.png" alt="ClaimPulse" className="h-5 w-5 rounded-md object-cover" />
            ClaimPulse
          </div>
          <div>
            Created by{' '}
            <a
              href="https://www.linkedin.com/in/tammalbarman/"
              target="_blank"
              rel="noopener noreferrer"
              className="font-semibold text-slate-700 dark:text-slate-200 hover:text-emerald-600 dark:hover:text-emerald-400 transition"
            >
              Tamal Barman
            </a>{' '}
            ·{' '}
            <a
              href="https://github.com/tamalbarman/commute-claim-agent"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-emerald-600 dark:hover:text-emerald-400 transition"
            >
              GitHub
            </a>{' '}
            ·{' '}
            <button
              type="button"
              onClick={() => setLegalTab('privacy')}
              className="hover:text-emerald-600 dark:hover:text-emerald-400 transition"
            >
              Privacy
            </button>{' '}
            ·{' '}
            <button
              type="button"
              onClick={() => setLegalTab('terms')}
              className="hover:text-emerald-600 dark:hover:text-emerald-400 transition"
            >
              Terms
            </button>{' '}
            · MIT License
          </div>
        </div>
      </footer>
      <LegalModal tab={legalTab} onChangeTab={setLegalTab} onClose={() => setLegalTab(null)} />
    </div>
  );
}
