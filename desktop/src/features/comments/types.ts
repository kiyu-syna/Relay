import type { PlatformKey } from "../../shared/types";

export type CommentMode = "auto_reply" | "auto_comment";
export type CommentTarget = "own_posts" | "keyword" | "urls";
/** What the AI writes in: the language used under the post, or always Vietnamese. */
export type CommentLanguage = "post" | "vi";
export type ComposeMode = "template" | "ai" | "ai_fallback";
export type TaskStatus = "draft" | "pending" | "sending" | "uncertain" | "done" | "failed" | "canceled";

export type CommentRule = {
  id: string;
  name: string;
  profile_id: string;
  platform: PlatformKey;
  mode: CommentMode;
  target: CommentTarget;
  keywords: string[];
  post_urls: string[];
  compose: ComposeMode;
  templates: string[];
  ai_style: string;
  /** The voices the comments take turns in; a rule saved by an older version only has ``ai_style``. */
  ai_styles?: string[];
  language?: CommentLanguage;
  /** The AI reads the comments already under the post before writing. */
  read_context?: boolean;
  ai_extra: string;
  allow_links: boolean;
  match_mode: "all" | "any" | "all_terms" | "regex";
  include: string[];
  exclude: string[];
  scope: "all" | "top_only" | "reply_only";
  require_review: boolean;
  enabled: boolean;
  daily_cap: number;
  max_per_run: number;
  interval_minutes: number;
  recent_posts: number;
  min_length: number;
  max_age_hours: number;
  max_chars: number;
  last_run_at?: string;
  next_run_at?: string;
  last_result?: string;
  last_error?: string;
  paused_reason?: string;
};

export type TargetComment = {
  id: string;
  text: string;
  author: string;
  author_id: string;
  created_at: number;
  is_reply: boolean;
  parent_id: string;
  mine?: boolean;
  replied?: boolean;
  post_url?: string;
};

export type CommentTask = {
  id: string;
  rule_id: string;
  profile_id: string;
  platform: PlatformKey;
  kind: "comment" | "reply";
  post_url: string;
  post_text: string;
  target_comment: TargetComment | null;
  content: string;
  source: string;
  ai_error: string;
  /** The AI voice it was written in, and how many comments under the post the AI read first. */
  voice?: string;
  context_count?: number;
  status: TaskStatus;
  scheduled_at: string;
  attempts: number;
  error: string;
  result: { comment_id?: string; url?: string };
  created_at: string;
  updated_at: string;
  done_at: string;
};

export type CommentAccount = {
  key: string;
  profile_id: string;
  profile_name: string;
  platform: PlatformKey;
  sent_today: number;
  sent_hour: number;
  handle: string;
  block: { kind: string; message: string; at: string; until?: string; level?: number } | null;
  /** End of a short rest after a long stretch of browser work; empty when not resting. */
  rest_until?: string;
  /** CAPTCHAs in a row; each one makes the next rest longer. */
  risk_level?: number;
};

/** A CAPTCHA waiting for a person right now: the browser window is open and Relay waits until ``until``. */
export type CaptchaAttention = {
  profile_id: string;
  profile_name: string;
  platform: PlatformKey;
  until: string;
  message: string;
};

export type CommentAlerts = {
  attention: CaptchaAttention | null;
  stopped: { key: string; profile_id: string; profile_name: string; platform: PlatformKey; kind: string; until: string; message: string }[];
};

export type CommentSettings = {
  enabled: boolean;
  quiet_start: number;
  quiet_end: number;
  account_daily_cap: number;
  account_hourly_cap: number;
  min_gap_seconds: number;
};

export type CommentsOverview = {
  rules: CommentRule[];
  tasks: CommentTask[];
  total_tasks: number;
  counts: Record<TaskStatus, number>;
  accounts: CommentAccount[];
  settings: CommentSettings;
  quiet_now: boolean;
  activity: string;
  attention?: CaptchaAttention | null;
  worker_running: boolean;
  styles: { id: string; name: string }[];
  max_length: Record<PlatformKey, number>;
};

export type PreviewItem = {
  post: { url: string; id: string; text: string; author: string };
  comment: TargetComment | null;
  content: string;
  source: string;
  ai_error: string;
  voice?: string;
  /** Comments under the post that the AI read before writing. */
  thread?: string[];
};

export type RulePreview = {
  own: { handle: string; name: string; profile_url: string };
  found: number;
  skipped: Record<string, number>;
  summary: string;
  items: PreviewItem[];
};

export type OwnPost = { url: string; id: string; text: string; author: string; created_at: number };
