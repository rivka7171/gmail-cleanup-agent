export type Risk = "low" | "medium" | "high";
export type Action = "trash" | "archive" | "label";

/** Mirrors agent/criteria.py */
export interface Criteria {
  senders_include: string[];
  senders_exclude: string[];
  subject_words: string[];
  body_words: string[];
  exclude_words: string[];
  older_than_days: number | null;
  after: string | null;
  before: string | null;
  larger_mb: number | null;
  smaller_mb: number | null;
  categories: string[];
  read_state: "any" | "read" | "unread";
  attachment: "any" | "yes" | "no";
  attachment_types: string[];
  labels_include: string[];
  labels_exclude: string[];
  newsletter_only: boolean;
  location: "inbox" | "anywhere";
  action: Action;
  label_name: string;
}

export const EMPTY_CRITERIA: Criteria = {
  senders_include: [], senders_exclude: [], subject_words: [], body_words: [], exclude_words: [],
  older_than_days: null, after: null, before: null, larger_mb: null, smaller_mb: null,
  categories: [], read_state: "any", attachment: "any", attachment_types: [],
  labels_include: [], labels_exclude: [], newsletter_only: false, location: "inbox",
  action: "trash", label_name: "Cleanup",
};

export interface Email {
  id: string;
  sender: string;
  sender_name: string;
  subject: string;
  date: string;
  size_bytes: number;
  category: string | null;
  labels: string[];
  why: string[];
  risk: Risk;
  risk_reason: string;
}

export interface Group {
  sender: string;
  name: string;
  count: number;
  size_bytes: number;
  risk: Risk;
  subjects: string[];
}

export interface Evaluation {
  score: number | null;
  passed: boolean;
  reason: string;
  high_risk: number;
  medium_risk: number;
}

export interface Preview {
  query: string;
  criteria_tags: string[];
  action: Action;
  label_name: string;
  total_estimate: number;
  shown: number;
  has_more: boolean;
  emails: Email[];
  groups: Group[];
  evaluation: Evaluation;
  warnings: string[];
  strong_confirm_over: number;
  force_strong_confirm: boolean;
}

export interface UsageStep {
  step: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost_actual: number;
  cost_theoretical: number;
  latency_s: number;
}

export interface NodeInfo {
  node: string;
  label: string;
  status: "running" | "done" | "error";
  duration_s?: number;
}

export interface FinalResult {
  status: "done" | "partial" | "refused" | "cancelled" | "no_matches" | "error";
  summary: string;
  result?: {
    action: Action;
    label_name: string;
    requested: number;
    succeeded: number;
    failed_count: number;
    failed: { id: string; error: string }[];
    freed_bytes: number;
    protected_added: string[];
  };
  warnings?: string[];
  elapsed_s?: number;
  kind?: string;
}

export interface Settings {
  openrouter_api_key_set: boolean;
  langsmith_api_key_set: boolean;
  langsmith_project: string;
  langsmith_url: string | null;
  model: string;
  equivalent_model: string;
  min_age_days: number;
}

export interface ModelInfo {
  id: string;
  name: string;
  free: boolean;
  prompt_price: number;
  completion_price: number;
}

export interface McpServer {
  name: string;
  description: string;
  transport: string;
  mock: boolean;
  running: boolean;
  connected: boolean;
  has_credentials: boolean;
  email?: string | null;
  tools: { name: string; description: string }[];
  error?: string;
}
