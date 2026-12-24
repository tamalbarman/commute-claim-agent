import { ExternalLink, ShieldCheck, X } from 'lucide-react';

export type LegalTab = 'privacy' | 'terms';

interface Props {
  tab: LegalTab | null;
  onChangeTab: (tab: LegalTab) => void;
  onClose: () => void;
}

export function LegalModal({ tab, onChangeTab, onClose }: Props) {
  if (!tab) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-slate-950/55 backdrop-blur-sm sm:p-4"
      onClick={onClose}
    >
      <div
        className="w-full sm:max-w-xl rounded-t-3xl sm:rounded-2xl border border-slate-200/80 bg-white shadow-2xl overflow-hidden dark:border-white/10 dark:bg-[#11141c] max-h-[88dvh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-6 py-4 border-b border-slate-100 dark:border-white/[0.06] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center dark:bg-emerald-500/15 dark:text-emerald-400">
              <ShieldCheck className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                {tab === 'privacy' ? 'Privacy Policy' : 'Terms of Service'}
              </h2>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                ClaimPulse · Effective December 2026
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="px-6 pt-3 flex gap-1.5 border-b border-slate-100 dark:border-white/[0.06]">
          {(
            [
              { id: 'privacy', label: 'Privacy Policy' },
              { id: 'terms', label: 'Terms of Service' },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => onChangeTab(item.id)}
              className={`px-3 py-2 text-xs font-semibold border-b-2 transition ${
                tab === item.id
                  ? 'border-emerald-500 text-[#0d1117] dark:text-white'
                  : 'border-transparent text-slate-400 hover:text-slate-700 dark:hover:text-slate-200'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="p-6 overflow-y-auto space-y-4 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
          {tab === 'privacy' ? (
            <>
              <p>
                ClaimPulse is built to help you organize commute and broadband reimbursement
                receipts with minimal data access and strict isolation.
              </p>
              <div>
                <h3 className="font-bold text-slate-900 dark:text-white mb-1">
                  1. Google Gmail Access (Read-Only)
                </h3>
                <p>
                  We request only the <code className="font-mono text-[11px]">gmail.readonly</code>{' '}
                  scope along with basic profile info (<code className="font-mono text-[11px]">openid</code>,{' '}
                  <code className="font-mono text-[11px]">email</code>,{' '}
                  <code className="font-mono text-[11px]">profile</code>) via OAuth 2.0 PKCE. We
                  never send, delete, label, or modify emails.
                </p>
              </div>
              <div>
                <h3 className="font-bold text-slate-900 dark:text-white mb-1">
                  2. What We Store
                </h3>
                <p>
                  Only matching commute and broadband receipt metadata (date, provider, amount, GST
                  split, route, and invoice ID) and downloaded receipt files are stored inside an
                  isolated per-user directory (<code className="font-mono text-[11px]">0700</code>{' '}
                  permissions). Non-matching emails and personal correspondence are never stored.
                </p>
              </div>
              <div>
                <h3 className="font-bold text-slate-900 dark:text-white mb-1">
                  3. Google API Limited Use Policy
                </h3>
                <p>
                  ClaimPulse&apos;s use and transfer of information received from Google APIs
                  adheres to the Google API Services User Data Policy, including the Limited Use
                  requirements. We do not sell user data or use it for advertising.
                </p>
              </div>
              <div>
                <h3 className="font-bold text-slate-900 dark:text-white mb-1">
                  4. Deletion &amp; Revocation
                </h3>
                <p>
                  You can permanently delete all stored claims and revoke access at any time from{' '}
                  <strong>Settings → Delete Account &amp; Data</strong>, or revoke permissions
                  directly in your{' '}
                  <a
                    href="https://myaccount.google.com/permissions"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-0.5 font-semibold text-emerald-600 dark:text-emerald-400 hover:underline"
                  >
                    Google Account Permissions
                    <ExternalLink className="h-3 w-3" />
                  </a>
                  .
                </p>
              </div>
            </>
          ) : (
            <>
              <p>
                By using ClaimPulse, you agree to the following simple terms provided under the
                open-source MIT License.
              </p>
              <div>
                <h3 className="font-bold text-slate-900 dark:text-white mb-1">
                  1. Verification Before Submission
                </h3>
                <p>
                  ClaimPulse extracts amounts, GST splits, dates, and routes automatically from
                  receipts. Always review your exported Excel, CSV, PDF, or ZIP claim package for
                  accuracy and compliance with your employer&apos;s reimbursement policy before
                  submitting.
                </p>
              </div>
              <div>
                <h3 className="font-bold text-slate-900 dark:text-white mb-1">
                  2. Acceptable Use
                </h3>
                <p>
                  You may only connect Google accounts and upload receipts that you are authorized
                  to access.
                </p>
              </div>
              <div>
                <h3 className="font-bold text-slate-900 dark:text-white mb-1">
                  3. Availability &amp; Liability
                </h3>
                <p>
                  ClaimPulse is provided &ldquo;as is&rdquo; without warranty of any kind. You are
                  responsible for keeping backups of exported reimbursement packages and original
                  receipts.
                </p>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
