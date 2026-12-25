// Shared contracts exchanged between the desktop UI and the local backend.
import type { BrowserFingerprintMode } from "./browser";

export type PlatformKey = "tiktok" | "youtube" | "facebook" | "x" | "instagram" | "threads";

export type ProfileSummary = {
  id: string;
  name: string;
  avatar?: string;
  enabled: boolean;
  source_count: number;
  enabled_source_count: number;
  source_platforms?: Partial<Record<"douyin" | "tiktok" | "youtube" | "facebook" | "instagram", number>>;
  check_interval_minutes: number;
  platforms: Record<PlatformKey, boolean>;
  running: boolean;
  current_video: string;
  queue_count: number;
  error_count: number;
};

export type RuntimeProfileState = {
  profile_id: string;
  status: "stopped" | "starting" | "running" | "degraded" | "stopping" | "error" | string;
  active: boolean;
  message: string;
  current_source: string;
  source_count: number;
  healthy_source_count: number;
  failing_source_count: number;
  last_successful_scan_at: string;
  source_health: Record<
    string,
    {
      source_key: string;
      platform: string;
      label: string;
      last_attempt_at: string;
      last_success_at?: string;
      attempt_count: number;
      consecutive_failures: number;
      last_error: string;
    }
  >;
  started_at: string;
  updated_at: string;
  last_error: string;
  resources?: {
    ram_mb: number;
    cpu_percent: number;
    process_count: number;
    browser_pids: number[];
    browser_provider?: "gemlogin" | "local_chromium";
    gemlogin_ids: string[];
    debug_addresses: string[];
  };
};

export type RuntimeSnapshot = {
  profiles: Record<string, RuntimeProfileState>;
  active_profile_ids: string[];
  resources?: {
    generated_at: string;
    system: {
      ram_percent?: number;
      ram_used_mb?: number;
      ram_available_mb?: number;
      cpu_percent?: number;
    };
    workload: Record<
      string,
      {
        limit: number;
        active_count: number;
        waiting_count: number;
      }
    >;
  };
};

export type TestUploadState = {
  profile_id: string;
  status: string;
  active: boolean;
  message: string;
  video_id: string;
  platforms: PlatformKey[];
  results: Partial<Record<PlatformKey, { ok: boolean; message: string }>>;
  last_error: string;
  started_at: string;
  updated_at: string;
};

export type BrowserDiagnostic = {
  event_id: string;
  occurred_at: string;
  profile_id: string;
  video_id: string;
  platform: string;
  url: string;
  error: string;
  last_response: Record<string, unknown>;
  screenshot_available: boolean;
  screenshot_error: string;
};

export type BrowserDiagnosticHistory = {
  items: BrowserDiagnostic[];
};

export type ProfileConfig = {
  id: string;
  name: string;
  avatar?: string;
  enabled: boolean;
  default_caption?: string;
  default_captions?: string[];
  /** Comment under each new post (a shop link…); TikTok is not offered. */
  first_comment?: {
    enabled?: boolean;
    texts?: string[];
    platforms?: Array<"youtube" | "facebook" | "instagram" | "x" | "threads">;
    delay_minutes?: number;
  };
  check_interval_minutes?: number;
  processing_priority?: number;
  initial_scan_mode?: "skip_existing" | "process_latest";
  save_dir?: string;
  browser?: {
    provider?: "gemlogin" | "local_chromium";
    user_data_dir?: string;
    executable_path?: string;
    profile_directory?: string;
    headless?: boolean;
    background?: boolean;
    launch_timeout_ms?: number;
    login_mode?: "native" | "playwright";
    fingerprint_mode?: BrowserFingerprintMode;
    fingerprint_runtime_id?: string;
    fingerprint_seed?: number;
    proxy?: {
      enabled?: boolean;
      server?: string;
      username?: string;
      password?: string;
      password_set?: boolean;
      bypass?: string;
    };
    [key: string]: unknown;
  };
  douyin?: {
    gemlogin_profile_id?: string;
    [key: string]: unknown;
  };
  tracking_sources?: Array<{
    platform: "douyin" | "tiktok" | "youtube" | "facebook" | "instagram";
    display_name?: string;
    profile_url?: string;
    sec_uid?: string;
    unique_id?: string;
    enabled?: boolean;
    check_interval_minutes?: number;
    /** YouTube only: track Shorts alone (default) or long videos too. */
    shorts_only?: boolean;
    [key: string]: unknown;
  }>;
  /** Default times of day (HH:MM) the Publish calendar uses for this profile. */
  publish_hours?: string[];
  /** Send downloaded videos through DynaCut (translate, dub, cover the old text) before publishing. */
  processing?: {
    enabled?: boolean;
    preset_id?: string;
    preset_name?: string;
  };
  caption_options?: {
    tiktok_use_original_desc?: boolean;
    douyin_use_original_desc?: boolean;
    ai_generate?: boolean;
    ai_generate_prompt?: string;
    auto_translate?: boolean;
    translate_prompt?: string;
  };
  tiktok?: {
    skip_checks?: boolean;
    enabled?: boolean;
    gemlogin_profile_id?: string;
    use_original_desc?: boolean;
    daily_limit?: number;
    min_interval_minutes?: number;
    [key: string]: unknown;
  };
  youtube?: {
    enabled?: boolean;
    gemlogin_profile_id?: string;
    use_original_desc?: boolean;
    video_type?: "shorts" | "regular";
    daily_limit?: number;
    min_interval_minutes?: number;
    preset?: string;
    crf?: number;
    [key: string]: unknown;
  };
  facebook?: {
    enabled?: boolean;
    gemlogin_profile_id?: string;
    use_original_desc?: boolean;
    daily_limit?: number;
    min_interval_minutes?: number;
    [key: string]: unknown;
  };
  x?: {
    enabled?: boolean;
    gemlogin_profile_id?: string;
    use_original_desc?: boolean;
    daily_limit?: number;
    min_interval_minutes?: number;
    /** Longest video the account may post, in seconds (140 for a free account, more with Premium). */
    max_video_seconds?: number;
    [key: string]: unknown;
  };
  instagram?: {
    enabled?: boolean;
    gemlogin_profile_id?: string;
    use_original_desc?: boolean;
    daily_limit?: number;
    min_interval_minutes?: number;
    [key: string]: unknown;
  };
  threads?: {
    enabled?: boolean;
    gemlogin_profile_id?: string;
    use_original_desc?: boolean;
    daily_limit?: number;
    min_interval_minutes?: number;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

export type SeenSource = {
  source_key: string;
  label: string;
  platform?: "douyin" | "tiktok";
  exists: boolean;
  seen_count: number;
  last_check?: string | null;
};

export type DiagnosticsResult = {
  api_url: string;
  ffprobe: { ok: boolean; path: string; message: string };
  profiles: Array<{
    profile_id: string;
    name: string;
    gemlogin_profile_id: string;
    browser_provider?: "gemlogin" | "local_chromium";
    browser_label?: string;
    source_count: number;
    platforms: string[];
    ok: boolean;
    message: string;
  }>;
};
