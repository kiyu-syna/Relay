import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, FolderOpen, LogIn, Plus, RefreshCw } from "lucide-react";
import { PlatformLogo } from "../../../shared/components/PlatformLogo";
import type { PlatformKey, ProfileConfig } from "../../../shared/types";
import { PUBLISH_PLATFORMS } from "../constants";
import type { useBrowserAutomation } from "../hooks/useBrowserAutomation";
import { hasCompleteLocalBrowser, loginStatusLabel, loginStatusTone, providerOf } from "../utils/profile";
import { ProfileRuntimePanel } from "./ProfileRuntimePanel";

export type BrowserAutomation = ReturnType<typeof useBrowserAutomation>;

interface SignInProps {
  browser: BrowserAutomation;
  /** The Profile being edited; its platform toggles decide which sign-ins are checked. */
  editorProfile: ProfileConfig;
}

/** "Open to sign in" for one Profile. */
export function ProfileSignInActions({ browser, editorProfile }: SignInProps) {
  const { l, profiles, setups, busyIds } = browser;
  const profileId = editorProfile.id;
  const profile = profiles[profileId];
  if (!profile || providerOf(profile) !== "local_chromium") return null;

  const setup = setups.data?.sessions[profileId];
  const busy = busyIds.includes(profileId);
  const ready = hasCompleteLocalBrowser(profile);
  const failedSystemSetup = setup?.status === "error" && setup.mode === "create"
    && setup.fingerprint_mode !== "fingerprint_chromium";
  const checking = browser.checkingLoginIds.includes(profileId) || browser.allLoginCheckInProgress;
  return (
    <div className="inline-actions profile-sign-in-actions">
      <button
        className="secondary-button"
        disabled={checking || setup?.active}
        title={l(
          "Mở trang đăng của từng nền tảng đang bật để xem còn đăng nhập không",
          "Open each enabled platform's upload page to see whether you are still signed in",
          "打开已启用平台的发布页，检查是否仍处于登录状态",
        )}
        onClick={() => void browser.refreshLoginStatus(editorProfile)}
      >
        <RefreshCw size={14} className={checking ? "spin" : ""} />
        {checking ? l("Đang kiểm tra", "Checking", "正在检查") : l("Kiểm tra đăng nhập", "Check sign-in", "检查登录")}
      </button>
      {setup?.active ? (
        <span role="status">
          {setup.status === "starting"
            ? l("Đang mở trình duyệt…", "Opening browser…", "正在打开浏览器…")
            : setup.status === "closing"
              ? l("Đang đóng trình duyệt…", "Closing browser…", "正在关闭浏览器…")
              : l("Đóng cửa sổ sau khi đăng nhập", "Close the window after signing in", "登录后请关闭浏览器窗口")}
        </span>
      ) : ready && !failedSystemSetup ? (
        <button
          className="primary-button"
          title={l("Mở trình duyệt để đăng nhập", "Open the browser to sign in", "打开浏览器登录")}
          disabled={busy}
          onClick={() => void browser.openLocalProfile(profile)}
        >
          <LogIn size={14} />
          {l("Đăng nhập", "Sign in", "登录")}
        </button>
      ) : (
        <button
          className="primary-button"
          title={l(
            "Tạo trình duyệt cho hồ sơ và đăng nhập",
            "Create the Profile's browser and sign in",
            "创建配置文件浏览器并登录",
          )}
          disabled={busy}
          onClick={() => void browser.startLocalProfile(profile)}
        >
          <Plus size={14} />
          {l("Tạo & đăng nhập", "Create & sign in", "创建并登录")}
        </button>
      )}
    </div>
  );
}

/** The data folder belonging to this Profile's browser, with actions to open it or change the executable. */
export function ProfileBrowserPath({ browser, editorProfile }: SignInProps) {
  const { l, busyIds, setups } = browser;
  const profile = browser.profiles[editorProfile.id] || editorProfile;
  const busy = busyIds.includes(profile.id) || Boolean(setups.data?.sessions[profile.id]?.active);
  const folder = String(profile.browser?.user_data_dir || "");
  const executable = String(profile.browser?.executable_path || "");
  const pick = window.dyna?.selectBrowser;
  const reveal = window.dyna?.revealFile;

  async function openFolder() {
    try {
      await reveal?.(folder);
    } catch (error) {
      window.alert(error instanceof Error ? error.message : String(error));
    }
  }

  async function choose() {
    const path = await pick?.();
    if (!path || path === executable) return;
    const ok = window.confirm(
      l(
        "Đổi trình duyệt thì phải đăng nhập lại các nền tảng trong trình duyệt mới. Tiếp tục?",
        "Switching browsers means signing in again to every platform. Continue?",
        "更换浏览器后需要重新登录各平台。继续？",
      ),
    );
    if (ok) void browser.startLocalProfile(profile, path, false);
  }

  return (
    <div className="rp-browser-path">
      <span>{l("Thư mục trình duyệt của hồ sơ", "Profile browser folder", "配置文件浏览器文件夹")}</span>
      <div>
        <input type="text" readOnly value={folder} placeholder={l("Chưa có thư mục trình duyệt", "No browser folder yet", "尚无浏览器文件夹")} title={folder} />
        <button className="rp-button" type="button" disabled={!folder || !reveal} onClick={() => void openFolder()}>
          <FolderOpen size={14} /> {l("Mở thư mục", "Open folder", "打开文件夹")}
        </button>
        <button className="rp-button" type="button" disabled={busy || !pick} onClick={() => void choose()}>
          {l("Đổi trình duyệt…", "Change browser…", "更换浏览器…")}
        </button>
      </div>
      <ProfileRuntimePanel browser={browser} profile={profile} disabled={busy} />
    </div>
  );
}

/** Sign-in state of one platform, shown in that platform's card header. */
export function PlatformSignInStatus({
  browser,
  profileId,
  platform,
}: {
  browser: BrowserAutomation;
  profileId: string;
  platform: PlatformKey;
}) {
  const check = browser.readinessByKey.get(`${profileId}:${platform}`);
  const { l } = browser;
  return (
    <small
      className={`platform-sign-in ${loginStatusTone(check)}`}
      title={
        check?.message ||
        l("Chưa có lần kiểm tra đăng nhập nào.", "No sign-in check has run yet.", "尚未执行登录检查。")
      }
    >
      <i />
      {loginStatusLabel(check, l)}
    </small>
  );
}

/** "5 phút trước" / "3 giờ trước" / "2 ngày trước" for the newest finished sign-in check of a Profile, or "" if never. */
export function lastLoginCheckAgo(browser: BrowserAutomation, profile: ProfileConfig, now = Date.now()): string {
  const { l } = browser;
  let newest = 0;
  for (const platform of PUBLISH_PLATFORMS) {
    if (profile[platform]?.enabled !== true) continue;
    const time = Date.parse(browser.readinessByKey.get(`${profile.id}:${platform}`)?.checked_at || "");
    if (Number.isFinite(time) && time > newest) newest = time;
  }
  if (!newest) return "";
  const minutes = Math.max(0, Math.floor((now - newest) / 60_000));
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);
  if (days >= 1) return l(`${days} ngày trước`, `${days} d ago`, `${days} 天前`);
  if (hours >= 1) return l(`${hours} giờ trước`, `${hours} h ago`, `${hours} 小时前`);
  if (minutes >= 1) return l(`${minutes} phút trước`, `${minutes} min ago`, `${minutes} 分钟前`);
  return l("vừa xong", "just now", "刚刚");
}

/** Where the sign-in check of one Profile stands, right under its header: one chip per enabled platform. */
export function LoginCheckStatus({ browser, profile }: { browser: BrowserAutomation; profile: ProfileConfig }) {
  const { l } = browser;
  const platforms = PUBLISH_PLATFORMS.filter((platform) => profile[platform]?.enabled === true);
  const checks = platforms.map((platform) => ({
    platform,
    check: browser.readinessByKey.get(`${profile.id}:${platform}`),
  }));
  const running = checks.some(({ check }) => check?.status === "checking");
  // Shown only while a check runs and for a few seconds after, so the result can be read; the rows below keep it.
  const [visible, setVisible] = useState(false);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (running) {
      wasRunning.current = true;
      setVisible(true);
      return;
    }
    if (!wasRunning.current) return;
    wasRunning.current = false;
    const timer = window.setTimeout(() => setVisible(false), 8000);
    return () => window.clearTimeout(timer);
  }, [running]);
  if (!platforms.length || !visible) return null;
  const neverChecked = checks.every(({ check }) => !check || check.status === "unknown");
  const problems = checks.filter(
    ({ check }) => check && !check.ready && !["unknown", "checking"].includes(check.status),
  );
  return (
    <div className="rp-check" role="status" aria-live="polite">
      <div className="rp-check-chips">
        {running && (
          <span className="rp-check-note">
            {l(
              "Đang kiểm tra đăng nhập ngầm, không mở cửa sổ…",
              "Checking sign-in in the background, no window opens…",
              "正在后台检查登录，不会弹出窗口…",
            )}
          </span>
        )}
        {!running && neverChecked && (
          <span className="rp-check-note">
            {l(
              "Chưa kiểm tra đăng nhập. Bấm “Kiểm tra đăng nhập” để xem từng nền tảng.",
              "Sign-in not checked yet. Press “Check sign-in” to see each platform.",
              "尚未检查登录。点击“检查登录”查看各平台状态。",
            )}
          </span>
        )}
        {(running || !neverChecked) &&
          checks.map(({ platform, check }) => (
            <span key={platform} className={`rp-check-chip ${loginStatusTone(check)}`} title={check?.message || ""}>
              <PlatformLogo platform={platform} size={13} />
              {check?.status === "checking" ? <RefreshCw size={11} className="spin" /> : loginStatusLabel(check, l)}
            </span>
          ))}
      </div>
      {!running &&
        problems.map(({ platform, check }) => (
          <p key={platform} className="rp-check-problem">
            <b>{platform}</b>: {check?.message}
          </p>
        ))}
    </div>
  );
}

/** The last browser action's result (sign-in check, opening, saving). */
export function BrowserMessage({ browser }: { browser: BrowserAutomation }) {
  if (!browser.message) return null;
  return (
    <div className={browser.messageError ? "browser-page-message error" : "browser-page-message"}>
      {browser.messageError ? <AlertTriangle size={15} /> : <Check size={15} />}
      {browser.message}
    </div>
  );
}
