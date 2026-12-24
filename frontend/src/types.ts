export interface UserProfile {
  email?: string;
  name?: string;
  picture?: string;
}

export interface AuthState {
  authenticated: boolean;
  public_mode: boolean;
  user: UserProfile | null;
  session_expires_in_sec?: number;
  idle_timeout_min?: number;
}

export interface AppConfig {
  public_mode: boolean;
  oauth_configured: boolean;
  default_engine: 'rule' | 'hybrid' | 'ollama';
  engines: {
    rule: boolean;
    hybrid: boolean;
    ollama: boolean;
  };
  llm_provider?: string | null;
  version?: string;
  git_sha?: string | null;
}

export interface ClaimRow {
  id: string;
  claim_date: string;
  category: string;
  provider: string;
  invoice_id: string;
  amount_inr: number;
  taxable_amount_inr: number;
  cgst_inr: number;
  sgst_inr: number;
  igst_inr: number;
  gstin: string;
  source_file: string;
  file_hash: string;
  pickup: string;
  drop: string;
  ride_time: string;
  trip_direction: string;
}

export interface ClaimsResponse {
  claims: ClaimRow[];
  summary: {
    total_spend: number;
    commute_spend: number;
    broadband_spend: number;
    gst_total: number;
    avg_claim: number;
    claim_count: number;
    prev_total_spend?: number;
    delta_pct?: number | null;
  };
  charts: {
    monthly: { month: string; commute: number; broadband: number; total: number }[];
    by_provider: { provider: string; amount: number; count: number }[];
    by_category: { category: string; amount: number }[];
    by_weekday?: { day: string; amount: number; count: number }[];
    by_route?: { pickup: string; drop: string; count: number; amount: number; avg: number }[];
  };
  filters: {
    providers: string[];
    start_date: string;
    end_date: string;
  };
}

export interface SyncResult {
  discovered: number;
  parsed: number;
  saved: number;
  skipped_cached: number;
  skipped_unrecognized?: number;
  failed: string[];
  engine_mode: string;
  duration_sec: number;
}

export interface TrashItem {
  id: string;
  claim_date: string;
  category: string;
  provider: string;
  invoice_id: string;
  amount_inr: number;
  source_file: string;
  pickup: string;
  drop: string;
  ride_time: string;
  deleted_at: string;
  days_remaining: number;
}
