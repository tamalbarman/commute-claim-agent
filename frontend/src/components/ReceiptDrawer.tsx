import { useState } from 'react';
import { ArrowRight, Calendar, Check, Clock, Copy, ExternalLink, FileText, Hash, MessageSquareWarning, Receipt, ShieldCheck, Trash2, X } from 'lucide-react';
import { buildDiagnosticsText, FEEDBACK_FORM_URL } from '../feedback';
import { BrandLogo } from './BrandLogo';
import type { ClaimRow } from '../types';

interface Props {
  claim: ClaimRow | null;
  onClose: () => void;
  selected: boolean;
  onToggleSelect: (id: string) => void;
  onDelete: (id: string) => Promise<void>;
  appVersion?: string;
  gitSha?: string | null;
  mode?: string;
}

function fmtINR(val: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(val || 0);
}

export function ReceiptDrawer({
  claim,
  onClose,
  selected,
  onToggleSelect,
  onDelete,
  appVersion,
  gitSha,
  mode,
}: Props) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  if (!claim) return null;

  const copyValue = async (key: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 1600);
    } catch {
      // clipboard unavailable
    }
  };

  const handleConfirmDelete = async () => {
    setDeleting(true);
    try {
      await onDelete(claim.id);
      setConfirming(false);
      onClose();
    } finally {
      setDeleting(false);
    }
  };

  const gstTotal = claim.cgst_inr + claim.sgst_inr + claim.igst_inr;
  const taxable = claim.taxable_amount_inr || Math.max(0, claim.amount_inr - gstTotal);

  return (
    <div className="fixed inset-0 z-50 flex items-end md:items-stretch md:justify-end">
      <div
        className="fixed inset-0 bg-slate-950/40 backdrop-blur-[2px] transition-opacity"
        onClick={onClose}
      />
      <aside className="relative z-10 w-full md:max-w-md bg-white dark:bg-[#11141c] rounded-t-3xl md:rounded-none max-h-[90dvh] md:max-h-full md:h-full shadow-2xl border-t md:border-t-0 md:border-l border-slate-200/80 dark:border-white/10 flex flex-col">
        {/* Mobile grab handle */}
        <div className="md:hidden flex justify-center pt-2.5 pb-1">
          <span className="h-1 w-10 rounded-full bg-slate-300 dark:bg-white/20" />
        </div>
        {/* Header */}
        <div className="px-6 py-5 border-b border-slate-100 dark:border-white/[0.06] flex items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <BrandLogo provider={claim.provider} size="lg" />
            <div>
              <div className="flex items-center gap-2">
                <span
                  className={`inline-flex items-center rounded-md px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                    claim.category === 'broadband'
                      ? 'bg-sky-50 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300'
                      : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                  }`}
                >
                  {claim.category}
                </span>
                {claim.trip_direction && (
                  <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-white/10 dark:text-slate-300">
                    {claim.trip_direction} Trip
                  </span>
                )}
              </div>
              <h2 className="text-lg font-bold text-slate-900 dark:text-white mt-1.5 leading-tight">
                {claim.provider}
              </h2>
              <div className="flex items-center gap-1.5 mt-0.5">
                <p className="text-xs text-slate-500 dark:text-slate-400 font-mono">
                  {claim.invoice_id !== '-' ? claim.invoice_id : 'No invoice ID detected'}
                </p>
                {claim.invoice_id !== '-' && (
                  <button
                    type="button"
                    onClick={() => copyValue('invoice', claim.invoice_id)}
                    title="Copy invoice ID"
                    className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10 transition"
                  >
                    {copiedKey === 'invoice' ? (
                      <Check className="h-3 w-3 text-emerald-500" />
                    ) : (
                      <Copy className="h-3 w-3" />
                    )}
                  </button>
                )}
              </div>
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

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {/* Amount banner */}
          <div className="rounded-2xl hero-mesh p-5 text-white">
            <div className="text-[11px] uppercase tracking-wider text-slate-300/80 font-medium">
              Total Claimable Amount
            </div>
            <div className="text-3xl font-bold tracking-tight tabular-nums mt-1">
              {fmtINR(claim.amount_inr)}
            </div>
            <div className="mt-3 flex items-center gap-4 text-xs text-slate-300">
              <span className="inline-flex items-center gap-1.5">
                <Calendar className="h-3.5 w-3.5 text-indigo-300" />
                {claim.claim_date}
              </span>
              {claim.ride_time && (
                <span className="inline-flex items-center gap-1.5">
                  <Clock className="h-3.5 w-3.5 text-sky-300" />
                  {claim.ride_time}
                </span>
              )}
            </div>
          </div>

          {/* Route */}
          {(claim.pickup || claim.drop) && (
            <div className="space-y-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Trip Route
              </h3>
              <div className="rounded-xl border border-slate-200/70 bg-slate-50/60 p-4 dark:border-white/[0.07] dark:bg-white/[0.03] space-y-2">
                <div className="flex items-start gap-2.5 text-xs">
                  <span className="mt-1 h-2 w-2 rounded-full bg-emerald-500 shrink-0" />
                  <div>
                    <div className="text-[10px] uppercase tracking-wide text-slate-400">Pickup</div>
                    <div className="font-medium text-slate-800 dark:text-slate-100">
                      {claim.pickup || 'Not detected'}
                    </div>
                  </div>
                </div>
                <div className="pl-0.5 text-slate-300 dark:text-slate-600">
                  <ArrowRight className="h-3 w-3 rotate-90" />
                </div>
                <div className="flex items-start gap-2.5 text-xs">
                  <span className="mt-1 h-2 w-2 rounded-full bg-indigo-500 shrink-0" />
                  <div>
                    <div className="text-[10px] uppercase tracking-wide text-slate-400">Drop</div>
                    <div className="font-medium text-slate-800 dark:text-slate-100">
                      {claim.drop || 'Not detected'}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* GST Breakdown */}
          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Tax Breakdown
            </h3>
            <div className="rounded-xl border border-slate-200/70 bg-white divide-y divide-slate-100 dark:border-white/[0.07] dark:bg-white/[0.02] dark:divide-white/[0.06] text-xs">
              {[
                { label: 'Taxable Base', val: fmtINR(taxable) },
                { label: 'CGST', val: fmtINR(claim.cgst_inr) },
                { label: 'SGST', val: fmtINR(claim.sgst_inr) },
                { label: 'IGST', val: fmtINR(claim.igst_inr) },
              ].map((row) => (
                <div key={row.label} className="flex items-center justify-between px-4 py-2.5">
                  <span className="text-slate-500 dark:text-slate-400">{row.label}</span>
                  <span className="font-medium tabular-nums text-slate-900 dark:text-white">
                    {row.val}
                  </span>
                </div>
              ))}
              <div className="flex items-center justify-between px-4 py-3 bg-slate-50/70 dark:bg-white/[0.03] font-semibold">
                <span className="text-slate-700 dark:text-slate-200">Total Tax (GST)</span>
                <span className="tabular-nums text-slate-900 dark:text-white">
                  {fmtINR(gstTotal)}
                </span>
              </div>
            </div>
          </div>

          {/* Metadata */}
          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Receipt Metadata
            </h3>
            <div className="rounded-xl border border-slate-200/70 bg-slate-50/60 p-4 space-y-2.5 text-xs dark:border-white/[0.07] dark:bg-white/[0.03]">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-slate-500">
                  <Hash className="h-3.5 w-3.5" />
                  GSTIN
                </span>
                <span className="font-mono text-slate-800 dark:text-slate-200">
                  {claim.gstin || '-'}
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-slate-500 shrink-0">
                  <FileText className="h-3.5 w-3.5" />
                  Source
                </span>
                <span className="font-mono text-[11px] text-slate-700 dark:text-slate-300 truncate max-w-[220px]">
                  {claim.source_file || '-'}
                </span>
              </div>
              {claim.file_hash && (
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-slate-500">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" />
                    SHA-256
                  </span>
                  <span className="font-mono text-[11px] text-slate-500">
                    {claim.file_hash.slice(0, 14)}…
                  </span>
                </div>
              )}
            </div>
          </div>
          {/* Report Issue */}
          <div className="rounded-xl border border-dashed border-slate-200 dark:border-white/[0.1] p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 text-slate-500 dark:text-slate-400">
              <MessageSquareWarning className="h-3.5 w-3.5 text-amber-500 shrink-0" />
              Wrong provider or missing route?
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  copyValue(
                    'diagnostics',
                    buildDiagnosticsText({
                      version: appVersion,
                      gitSha,
                      mode,
                      view: 'receipt-drawer',
                      provider: claim.provider,
                      category: claim.category,
                      claimDate: claim.claim_date,
                      hasRoute: Boolean(claim.pickup || claim.drop),
                      isEmailRenderedPdf: (claim.source_file || '').toLowerCase().includes('email_receipt_'),
                    })
                  )
                }
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:bg-white/[0.04] dark:text-slate-300 transition"
              >
                {copiedKey === 'diagnostics' ? (
                  <>
                    <Check className="h-3 w-3 text-emerald-500" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" />
                    Copy info
                  </>
                )}
              </button>
              <a
                href={FEEDBACK_FORM_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-600 dark:bg-white/10 dark:hover:bg-white/20 transition"
              >
                Report
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="px-5 sm:px-6 py-4 pb-[max(1rem,env(safe-area-inset-bottom))] border-t border-slate-100 dark:border-white/[0.06] flex items-center gap-2.5">
          {confirming ? (
            <>
              <span className="text-xs font-semibold text-rose-600 dark:text-rose-400 flex-1">
                Move to Recycle Bin?
              </span>
              <button
                type="button"
                onClick={() => setConfirming(false)}
                disabled={deleting}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmDelete}
                disabled={deleting}
                className="rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
              >
                {deleting ? 'Deleting…' : 'Confirm'}
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => onToggleSelect(claim.id)}
                className={`flex-1 inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition ${
                  selected
                    ? 'bg-emerald-600 text-white hover:bg-emerald-500'
                    : 'bg-slate-900 text-white hover:bg-indigo-600 dark:bg-indigo-600 dark:hover:bg-indigo-500'
                }`}
              >
                <Receipt className="h-3.5 w-3.5" />
                {selected ? 'Included in Export' : 'Select for Export'}
              </button>
              <button
                type="button"
                onClick={() => setConfirming(true)}
                title="Delete receipt"
                className="rounded-xl border border-rose-200 bg-rose-50 p-2.5 text-rose-600 hover:bg-rose-100 transition dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-400"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
