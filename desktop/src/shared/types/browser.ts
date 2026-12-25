export type BrowserRuntimeInfo = {
  runtime_id: string;
  root_dir: string;
  executable_path: string;
  source_executable: string;
  installed_at: string;
  file_count: number;
  size_bytes: number;
  executable_sha256: string;
  reused: boolean;
  valid: boolean;
  error?: string;
};

export type BrowserRuntimeChoice = Pick<BrowserRuntimeInfo, "runtime_id" | "executable_path" | "valid" | "error"> & {
  kind: "chromium" | "fingerprint_chromium";
  version: string;
  installed: boolean;
  builtin?: boolean;
  probe?: BrowserRuntimeProbe | null;
};

export type BrowserRuntimeProbe = {
  ok: boolean;
  checks: { launch: boolean; render: boolean; close: boolean };
  version: string;
  duration_ms: number;
  error: string;
};

export type BrowserFingerprintMode = "system" | "fingerprint_chromium";

export type BrowserProfileSetupState = {
  profile_id: string;
  status: "starting" | "running" | "closing" | "completed" | "error" | string;
  active: boolean;
  message: string;
  user_data_dir: string;
  executable_path: string;
  profile_directory: string;
  mode?: "create" | "existing";
  login_mode?: "native" | "playwright";
  fingerprint_mode?: BrowserFingerprintMode;
  fingerprint_runtime_id?: string;
  browser_name?: string;
  sessions: Partial<Record<"facebook" | "tiktok" | "youtube" | "x" | "instagram" | "threads" | "douyin", boolean>>;
  last_error: string;
  started_at: string;
  updated_at: string;
  completed_at?: string;
  error_code?: string;
  suggested_action?: string;
  recovery_mode?: "safe_mode" | string;
};

export type BrowserProfileCheckState = {
  profile_id: string;
  status: "ready" | "recovered" | "in_use" | "blocked" | "invalid" | string;
  code: string;
  ready: boolean;
  message: string;
  suggested_action: string;
  locks: string[];
  pids: number[];
  repaired: boolean;
  recovery_path: string;
  checked_at: string;
};
