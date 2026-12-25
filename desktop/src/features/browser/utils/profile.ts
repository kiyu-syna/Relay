import type { ProfileConfig, PublisherReadyCheck } from "../../../shared/types";
import type { BrowserProvider } from "../types";

type Localize = (vi: string, en: string, zh: string) => string;

export function loginStatusLabel(check: PublisherReadyCheck | undefined, l: Localize) {
  // Only two answers matter: signed in or not. When the check itself failed we do not know, so it reads "not checked".
  if (!check || check.status === "unknown" || check.status === "error")
    return l("Chưa kiểm tra", "Not checked", "未检查");
  return (
    (
      {
        checking: l("Đang kiểm tra", "Checking", "正在检查"),
        ready: l("Đã đăng nhập", "Signed in", "已登录"),
        login_required: l("Chưa đăng nhập", "Not signed in", "未登录"),
        attention: l("Chưa đăng nhập", "Not signed in", "未登录"),
        waiting_verification: l("Chờ xác minh", "Awaiting verification", "等待验证"),
      } as Record<string, string>
    )[check.status] || check.status
  );
}

export function loginStatusTone(check: PublisherReadyCheck | undefined) {
  if (check?.status === "ready") return "success" as const;
  if (check?.status === "checking") return "info" as const;
  if (["login_required", "attention", "waiting_verification"].includes(check?.status || "")) return "warning" as const;
  return "neutral" as const;
}

export function providerOf(_profile: ProfileConfig): BrowserProvider {
  return "local_chromium";
}

export function hasCompleteLocalBrowser(profile: ProfileConfig): boolean {
  return Boolean(
    String(profile.browser?.user_data_dir || "").trim() && String(profile.browser?.executable_path || "").trim(),
  );
}

export function mergeBrowserSettings(latest: ProfileConfig, draft: ProfileConfig): ProfileConfig {
  return {
    ...latest,
    browser: { ...(latest.browser || {}), ...(draft.browser || {}) },
    douyin: {
      ...(latest.douyin || {}),
      gemlogin_profile_id: draft.douyin?.gemlogin_profile_id || latest.douyin?.gemlogin_profile_id || latest.id,
    },
    tiktok: {
      ...(latest.tiktok || {}),
      gemlogin_profile_id: draft.tiktok?.gemlogin_profile_id || latest.tiktok?.gemlogin_profile_id || latest.id,
    },
    youtube: {
      ...(latest.youtube || {}),
      gemlogin_profile_id: draft.youtube?.gemlogin_profile_id || latest.youtube?.gemlogin_profile_id || latest.id,
    },
    facebook: {
      ...(latest.facebook || {}),
      gemlogin_profile_id: draft.facebook?.gemlogin_profile_id || latest.facebook?.gemlogin_profile_id || latest.id,
    },
    x: {
      ...(latest.x || {}),
      gemlogin_profile_id: draft.x?.gemlogin_profile_id || latest.x?.gemlogin_profile_id || latest.id,
    },
    instagram: {
      ...(latest.instagram || {}),
      gemlogin_profile_id: draft.instagram?.gemlogin_profile_id || latest.instagram?.gemlogin_profile_id || latest.id,
    },
    threads: {
      ...(latest.threads || {}),
      gemlogin_profile_id: draft.threads?.gemlogin_profile_id || latest.threads?.gemlogin_profile_id || latest.id,
    },
  };
}
