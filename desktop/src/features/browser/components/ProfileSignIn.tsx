import { AlertTriangle, Check, LogIn, Plus } from "lucide-react";
import type { PlatformKey, ProfileConfig } from "../../../shared/types";
import type { useBrowserAutomation } from "../hooks/useBrowserAutomation";
import { hasCompleteLocalBrowser, loginStatusLabel, loginStatusTone, providerOf } from "../utils/profile";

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
  return (
    <div className="inline-actions profile-sign-in-actions">
      {setup?.active ? (
        <button
          className="primary-button"
          title={l("Đã đăng nhập xong", "I've finished signing in", "我已完成登录")}
          disabled={busy}
          onClick={() => void browser.finishLocalProfile(profileId)}
        >
          <Check size={14} />
          {l("Xong đăng nhập", "Done signing in", "登录完成")}
        </button>
      ) : ready && !(setup?.status === "error" && setup.mode === "create") ? (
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
          title={l("Tạo trình duyệt cho hồ sơ và đăng nhập", "Create the Profile's browser and sign in", "创建配置文件浏览器并登录")}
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
      title={check?.message || l("Chưa có lần kiểm tra đăng nhập nào.", "No sign-in check has run yet.", "尚未执行登录检查。")}
    >
      <i />
      {loginStatusLabel(check, l)}
    </small>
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
