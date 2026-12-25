import { useEffect, useRef, type Dispatch, type SetStateAction } from "react";
import { request } from "../../../shared/api/client";
import type { Language } from "../../../shared/i18n";
import type { BrowserProfileSetupState, ProfileConfig } from "../../../shared/types";

type Localize = (vi: string, en: string, zh: string) => string;

type BrowserSessionsOptions = {
  language: Language;
  sessions: Record<string, BrowserProfileSetupState>;
  refreshSessions(): Promise<void>;
  reloadProfile(profileId: string): Promise<void>;
  updateProfile(profileId: string, transform: (profile: ProfileConfig) => ProfileConfig): void;
  setBusy(profileId: string, busy: boolean): void;
  setExpandedIds: Dispatch<SetStateAction<string[]>>;
  setMessage: Dispatch<SetStateAction<string>>;
  setMessageError: Dispatch<SetStateAction<boolean>>;
  l: Localize;
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function useBrowserSessions({
  language,
  sessions,
  refreshSessions,
  reloadProfile,
  updateProfile,
  setBusy,
  setExpandedIds,
  setMessage,
  setMessageError,
  l,
}: BrowserSessionsOptions) {
  const observedSetups = useRef<Record<string, string>>({});
  const browserScanLanguage = language === "zh-TW" ? "zh" : language;

  useEffect(() => {
    for (const [profileId, setup] of Object.entries(sessions)) {
      const eventKey = `${setup.status}:${setup.completed_at || setup.updated_at}`;
      if (observedSetups.current[profileId] === eventKey) continue;
      observedSetups.current[profileId] = eventKey;
      if (setup.status === "completed") void reloadProfile(profileId);
      if (setup.status === "error") {
        setExpandedIds((current) => (current.includes(profileId) ? current : [...current, profileId]));
        setMessage(
          setup.last_error ||
            setup.message ||
            l(
              `Trình duyệt của hồ sơ ${profileId} đã đóng bất ngờ.`,
              `The browser for Profile ${profileId} closed unexpectedly.`,
              `配置文件 ${profileId} 的浏览器意外关闭。`,
            ),
        );
        setMessageError(true);
      }
    }
  }, [l, reloadProfile, sessions, setExpandedIds, setMessage, setMessageError]);

  async function runSessionAction(profileId: string, action: () => Promise<void>) {
    setBusy(profileId, true);
    setMessage("");
    try {
      await action();
      setMessageError(false);
      await refreshSessions();
    } catch (error) {
      setExpandedIds((current) => (current.includes(profileId) ? current : [...current, profileId]));
      setMessage(errorText(error));
      setMessageError(true);
    } finally {
      setBusy(profileId, false);
    }
  }

  async function startLocalProfile(profile: ProfileConfig, executable?: string, fingerprint = true, runtimeId?: string) {
    await runSessionAction(profile.id, async () => {
      const result = await request<{ state: BrowserProfileSetupState }>(
        `/api/browser-profiles/${profile.id}/initialize`,
        {
          method: "POST",
          body: {
            executable_path: executable || "",
            language: browserScanLanguage,
            ...(executable && fingerprint ? { fingerprint_mode: "fingerprint_chromium" } : {}),
            ...(runtimeId ? { fingerprint_runtime_id: runtimeId } : {}),
          },
          timeoutMs: 1_200_000, // The first profile downloads the browser.
        },
      );
      if (fingerprint) return; // Completion reloads the saved profile.
      updateProfile(profile.id, (current) => ({
        ...current,
        browser: {
          ...(current.browser || {}),
          provider: "local_chromium",
          user_data_dir: result.state.user_data_dir,
          executable_path: result.state.executable_path,
        },
      }));
    });
  }

  async function openLocalProfile(profile: ProfileConfig) {
    await runSessionAction(profile.id, async () => {
      await request(`/api/browser-profiles/${profile.id}/open`, {
        method: "POST",
        body: { language: browserScanLanguage },
        timeoutMs: 120_000,
      });
    });
  }

  return { startLocalProfile, openLocalProfile };
}
