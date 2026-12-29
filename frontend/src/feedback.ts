export const FEEDBACK_FORM_URL: string =
  (import.meta.env.VITE_FEEDBACK_FORM_URL as string | undefined)?.trim() ||
  'https://forms.gle/d2hCgZcstk3bTDwL7';

export interface DiagnosticsContext {
  version?: string;
  gitSha?: string | null;
  mode?: string;
  view?: string;
  error?: string;
  provider?: string;
  category?: string;
  claimDate?: string;
  hasRoute?: boolean;
  isEmailRenderedPdf?: boolean;
}

/**
 * Builds a privacy-safe diagnostic snippet for bug reports.
 * Intentionally excludes user emails, receipt PDFs, raw text, and OAuth tokens.
 */
export function buildDiagnosticsText(ctx: DiagnosticsContext): string {
  const lines: string[] = [
    `App: ClaimPulse v${ctx.version || '2.0.0'}${ctx.gitSha ? ` (${ctx.gitSha})` : ''}`,
    `Mode: ${ctx.mode || 'unknown'}`,
    `Time: ${new Date().toISOString()}`,
  ];
  if (ctx.view) lines.push(`View: ${ctx.view}`);
  if (ctx.provider) lines.push(`Provider: ${ctx.provider}`);
  if (ctx.category) lines.push(`Category: ${ctx.category}`);
  if (ctx.claimDate) lines.push(`Claim Date: ${ctx.claimDate}`);
  if (typeof ctx.hasRoute === 'boolean') lines.push(`Has Route: ${ctx.hasRoute ? 'yes' : 'no'}`);
  if (typeof ctx.isEmailRenderedPdf === 'boolean') {
    lines.push(`Receipt Type: ${ctx.isEmailRenderedPdf ? 'email-rendered PDF' : 'attached/uploaded PDF'}`);
  }
  if (ctx.error) lines.push(`Error: ${ctx.error.slice(0, 240)}`);
  return lines.join('\n');
}

export function isEmailRenderedReceipt(sourceFile?: string | null): boolean {
  const low = (sourceFile || '').toLowerCase();
  return low.includes('email_receipt_') || low.endsWith('.txt');
}

export function claimNeedsReview(claim: {
  source_file?: string | null;
  category?: string | null;
  pickup?: string | null;
  drop?: string | null;
}): boolean {
  if (isEmailRenderedReceipt(claim.source_file)) return true;
  if ((claim.category || '').toLowerCase() === 'commute') {
    const p = (claim.pickup || '').trim();
    const d = (claim.drop || '').trim();
    if (!p || !d || p === '-' || d === '-') return true;
  }
  return false;
}
