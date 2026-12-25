import { useEffect, useRef, useState } from "react";
import { ExternalLink, EyeOff, KeyRound, LogIn, QrCode, RefreshCw, ShieldAlert, X } from "lucide-react";
import { request } from "../shared/api/client";
import { usePolling } from "../shared/hooks/usePolling";
import { useI18n } from "../shared/i18n";
import { PlatformLogo, SourceLogo } from "../shared/components/PlatformLogo";
import type { PlatformKey } from "../shared/types";

export type AccountAlertKind = "qr" | "captcha" | "verification" | "login" | "restricted" | "limit";

export interface AccountAlert {
  id: string;
  profile_id: string;
  profile_name: string;
  platform: string;
  area: string;
  area_name: string;
  kind: AccountAlertKind;
  title: string;
  message: string;
  first_at: number;
  last_at: number;
  count: number;
  muted: boolean;
}

const LOGO_PLATFORMS = ["tiktok", "youtube", "facebook", "x", "instagram", "threads"];
const PLATFORM_TITLE: Record<string, string> = {
  tiktok: "TikTok",
  douyin: "Douyin",
  youtube: "YouTube",
  facebook: "Facebook",
  instagram: "Instagram",
  x: "X",
  threads: "Threads",
};
/** What fixing it takes, said as the action the person has to do. */
const KIND_STEP: Record<AccountAlertKind, string> = {
  qr: "Mở trình duyệt, quét mã QR bằng điện thoại",
  captcha: "Mở trình duyệt và tự giải CAPTCHA",
  verification: "Mở trình duyệt và làm bước xác minh",
  login: "Mở trình duyệt và đăng nhập lại",
  restricted: "Mở khoá tài khoản trên ứng dụng của nền tảng",
  limit: "Chờ nền tảng gỡ giới hạn, Relay tự thử lại",
};
const SEEN_KEY = "relay.accountAlerts.seen";

function Logo({ platform }: { platform: string }) {
  if (platform === "douyin") return <SourceLogo platform="douyin" size={15} />;
  if (LOGO_PLATFORMS.includes(platform)) return <PlatformLogo platform={platform as PlatformKey} size={15} />;
  return <ShieldAlert size={15} />;
}

function KindIcon({ kind }: { kind: AccountAlertKind }) {
  if (kind === "qr") return <QrCode size={13} />;
  if (kind === "login") return <KeyRound size={13} />;
  return <ShieldAlert size={13} />;
}

function ago(seconds: number, l: (vi: string, en: string, zh: string) => string): string {
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - seconds) / 60));
  if (minutes < 1) return l("vừa xong", "just now", "刚刚");
  if (minutes < 60) return l(`${minutes} phút trước`, `${minutes} min ago`, `${minutes} 分钟前`);
  const hours = Math.round(minutes / 60);
  if (hours < 48) return l(`${hours} giờ trước`, `${hours} h ago`, `${hours} 小时前`);
  return l(`${Math.round(hours / 24)} ngày trước`, `${Math.round(hours / 24)} days ago`, `${Math.round(hours / 24)} 天前`);
}

function readSeen(): string[] {
  try {
    return JSON.parse(sessionStorage.getItem(SEEN_KEY) || "[]");
  } catch {
    return [];
  }
}

/**
 * Top bar alarm for accounts a person has to fix: signed out, a QR or other check, a CAPTCHA, a lock, a limit.
 * It gathers channel tracking, publishing, comments and the sign-in check; a new problem opens the list by itself.
 */
export default function AccountAlerts({ onOpenProfile }: { onOpenProfile(profileId: string): void }) {
  const { l, language } = useI18n();
  const polled = usePolling<{ alerts: AccountAlert[]; holds?: AccountAlert[] }>("/api/account-alerts", 8_000);
  const alerts = (polled.data?.alerts ?? []).filter((alert) => !alert.muted);
  const holds = polled.data?.holds ?? [];
  const awaiting = (alert: AccountAlert) => holds.some((hold) => hold.profile_id === alert.profile_id && hold.platform === alert.platform);
  for (const hold of holds) {
    if (!alerts.some((alert) => alert.profile_id === hold.profile_id && alert.platform === hold.platform && alert.kind === hold.kind)) {
      alerts.push(hold);
    }
  }
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const root = useRef<HTMLDivElement>(null);

  // A problem not seen before in this run of the app opens the list, so it cannot go unnoticed.
  const ids = alerts.map((alert) => alert.id).join(",");
  useEffect(() => {
    if (!ids) return;
    const seen = readSeen();
    const fresh = ids.split(",").filter((id) => !seen.includes(id));
    if (!fresh.length) return;
    sessionStorage.setItem(SEEN_KEY, JSON.stringify([...seen, ...fresh].slice(-200)));
    setOpen(true);
  }, [ids]);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  if (!alerts.length) return null;

  async function openBrowser(alert: AccountAlert) {
    setBusy(alert.id);
    setErrors((current) => ({ ...current, [alert.id]: "" }));
    try {
      await request(`/api/browser-profiles/${alert.profile_id}/open`, {
        method: "POST",
        body: { language: language === "zh-TW" ? "zh" : language },
        timeoutMs: 120_000,
      });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason);
      setErrors((current) => ({ ...current, [alert.id]: message }));
    } finally {
      setBusy("");
    }
  }

  async function dismiss(alert: AccountAlert) {
    polled.setData({ ...polled.data, alerts: (polled.data?.alerts ?? []).filter((item) => item.id !== alert.id) });
    try {
      await request(`/api/account-alerts/${alert.id}/dismiss`, { method: "POST" });
    } finally {
      void polled.refresh();
    }
  }

  async function recheck(alert: AccountAlert) {
    setBusy(alert.id);
    setErrors((current) => ({ ...current, [alert.id]: "" }));
    try {
      const result = await request<{ ready: boolean; hold?: AccountAlert; message: string }>(
        `/api/account-alerts/recheck/${encodeURIComponent(alert.profile_id)}/${encodeURIComponent(alert.platform)}`,
        { method: "POST", timeoutMs: 120_000 },
      );
      if (!result.ready || result.hold) setErrors((current) => ({ ...current, [alert.id]: result.message }));
    } catch (reason) {
      setErrors((current) => ({ ...current, [alert.id]: reason instanceof Error ? reason.message : String(reason) }));
    } finally {
      setBusy("");
      void polled.refresh();
    }
  }

  const urgent = alerts.some((alert) => alert.kind !== "limit");
  return (
    <div className="account-alerts" ref={root}>
      <button
        className={`account-alerts-button ${urgent ? "urgent" : "warn"}`}
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        title={alerts.map((alert) => `${alert.profile_name} · ${PLATFORM_TITLE[alert.platform] ?? alert.platform}: ${alert.title}`).join("\n")}
      >
        <ShieldAlert size={12} />
        {l("Tài khoản cần xử lý", "Accounts need you", "账号需要处理")} <b>{alerts.length}</b>
      </button>
      {open && (
        <div className="account-alerts-panel" role="dialog" aria-label={l("Tài khoản cần xử lý", "Accounts need you", "账号需要处理")}>
          <header>
            <strong>{l("Tài khoản cần bạn xử lý", "Accounts that need you", "需要你处理的账号")}</strong>
            <span>{l("Relay không tự vượt các bước này.", "Relay does not get past these by itself.", "Relay 不会自行绕过这些步骤。")}</span>
            <button className="icon-button" onClick={() => setOpen(false)} aria-label={l("Đóng", "Close", "关闭")}>
              <X size={14} />
            </button>
          </header>
          <ul>
            {alerts.map((alert) => (
              <li key={alert.id} className={`account-alert kind-${alert.kind}`}>
                <div className="account-alert-head">
                  <Logo platform={alert.platform} />
                  <span className="account-alert-who">
                    {alert.profile_name} · {PLATFORM_TITLE[alert.platform] ?? alert.platform}
                  </span>
                  <span className="account-alert-area">{alert.area_name}</span>
                  <span className="account-alert-time" title={new Date(alert.last_at * 1000).toLocaleString()}>
                    {ago(alert.last_at, l)}
                    {alert.count > 1 ? ` · ${alert.count}×` : ""}
                  </span>
                </div>
                <div className="account-alert-title">
                  <KindIcon kind={alert.kind} />
                  {alert.title}
                </div>
                <p>{alert.message}</p>
                <div className="account-alert-step">{KIND_STEP[alert.kind]}</div>
                {errors[alert.id] && <div className="account-alert-error">{errors[alert.id]}</div>}
                <div className="account-alert-actions">
                  {alert.kind !== "limit" && (
                    <button className="primary-button" disabled={busy === alert.id} onClick={() => void openBrowser(alert)}>
                      <LogIn size={13} />
                      {busy === alert.id ? l("Đang mở…", "Opening…", "正在打开…") : l("Mở trình duyệt", "Open browser", "打开浏览器")}
                    </button>
                  )}
                  <button
                    className="secondary-button"
                    onClick={() => {
                      setOpen(false);
                      onOpenProfile(alert.profile_id);
                    }}
                  >
                    <ExternalLink size={13} />
                    {l("Xem hồ sơ", "Open profile", "查看配置")}
                  </button>
                  {awaiting(alert) ? (
                    <button className="secondary-button" disabled={busy === alert.id} onClick={() => void recheck(alert)}>
                      <RefreshCw size={13} /> {l("Kiểm tra lại đăng nhập", "Recheck sign-in", "重新检查登录")}
                    </button>
                  ) : (
                    <button className="ghost-button" onClick={() => void dismiss(alert)} title={l("Ẩn đến khi lỗi này được sửa", "Hide until fixed", "隐藏直到修复")}>
                      <EyeOff size={13} /> {l("Ẩn", "Hide", "隐藏")}
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
          <footer>
            {l(
              "Tác vụ chờ xác minh sẽ chạy tiếp sau khi kiểm tra đăng nhập thành công.",
              "Tasks awaiting verification resume after a successful sign-in check.",
              "登录检查成功后，等待验证的任务将继续。",
            )}
          </footer>
        </div>
      )}
    </div>
  );
}
