import type { AppConfig, AuthState, ClaimsResponse, SyncResult, TrashItem } from './types';

const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: 'include',
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(init?.headers || {}),
    },
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  const contentType = res.headers.get('content-type') || '';
  if (!contentType.includes('application/json')) {
    throw new Error(
      'Unable to reach the ClaimPulse API server (received HTML instead of JSON). Verify VITE_API_URL or that the backend is running.'
    );
  }
  return res.json() as Promise<T>;
}

export const api = {
  getConfig: () => request<AppConfig>('/api/config'),
  getMe: () => request<AuthState>('/api/auth/me'),
  getLoginUrl: () => request<{ auth_url: string }>('/api/auth/login'),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  deleteAccount: () => request<{ deleted: boolean; ok: boolean }>('/api/account', { method: 'DELETE' }),

  getClaims: (params: Record<string, string>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v && v !== 'all') qs.set(k, v);
    });
    return request<ClaimsResponse>(`/api/claims?${qs.toString()}`);
  },

  syncGmail: (payload: {
    start_date: string;
    end_date: string;
    category: 'all' | 'commute' | 'broadband';
    engine_mode?: string;
  }) =>
    request<SyncResult>('/api/sync', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  uploadFiles: (files: File[], engineMode?: string) => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f));
    const qs = engineMode ? `?engine_mode=${encodeURIComponent(engineMode)}` : '';
    return request<SyncResult>(`/api/upload${qs}`, {
      method: 'POST',
      body: fd,
    });
  },

  deleteClaims: (claimIds: string[]) =>
    request<{ deleted: number; retention_days: number }>('/api/claims/delete', {
      method: 'POST',
      body: JSON.stringify({ claim_ids: claimIds }),
    }),

  updateClaim: (
    claimId: string,
    payload: { provider?: string; category?: string; pickup?: string; drop?: string }
  ) =>
    request<{ ok: boolean; id: string }>(`/api/claims/${encodeURIComponent(claimId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  getClaimFileUrl: (claimId: string) =>
    `${API_BASE}/api/claims/${encodeURIComponent(claimId)}/file`,

  getTrash: () =>
    request<{ items: TrashItem[]; retention_days: number }>('/api/claims/trash'),

  restoreClaims: (claimIds: string[]) =>
    request<{ restored: number }>('/api/claims/restore', {
      method: 'POST',
      body: JSON.stringify({ claim_ids: claimIds }),
    }),

  purgeClaims: (claimIds: string[] = []) =>
    request<{ purged: number }>('/api/claims/purge', {
      method: 'POST',
      body: JSON.stringify({ claim_ids: claimIds }),
    }),

  async exportPackage(
    fmt: 'zip' | 'xlsx' | 'csv' | 'pdf',
    payload: {
      start_date: string;
      end_date: string;
      claim_ids: string[];
      category?: string;
      provider?: string;
      pickup?: string;
      drop?: string;
      schedule_mode?: string;
      direction?: string;
      search?: string;
    }
  ) {
    const res = await fetch(`${API_BASE}/api/export/${fmt}`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw new Error(`Export failed (${res.status})`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    const prefix = fmt === 'pdf' ? 'ClaimPulse_Spend_Analysis' : 'Claim';
    a.download = `${prefix}_${payload.start_date}_to_${payload.end_date}.${fmt}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
};
