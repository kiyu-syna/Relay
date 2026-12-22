import type { Dispatch, SetStateAction } from "react";
import type { PlatformKey, ProfileConfig } from "../../../shared/types";
import type { BrowserRunMode as BrowserRunModeValue } from "../types";

type BrowserProfileSettingsOptions = {
  profiles: Record<string, ProfileConfig>;
  setProfiles: Dispatch<SetStateAction<Record<string, ProfileConfig>>>;
};

export function useBrowserProfileSettings({
  profiles,
  setProfiles,
}: BrowserProfileSettingsOptions) {
  function updateProfile(profileId: string, transform: (profile: ProfileConfig) => ProfileConfig) {
    setProfiles((current) => {
      const profile = current[profileId];
      return profile ? { ...current, [profileId]: transform(profile) } : current;
    });
  }

  function updateBrowser(profileId: string, field: string, value: unknown) {
    updateProfile(profileId, (profile) => ({
      ...profile,
      browser: { ...(profile.browser || {}), [field]: value },
    }));
  }

  function setBrowserRunMode(profileId: string, mode: BrowserRunModeValue) {
    updateProfile(profileId, (profile) => ({
      ...profile,
      browser: {
        ...(profile.browser || {}),
        headless: mode === "headless",
        background: false,
      },
    }));
  }

  function updateGemLoginId(profileId: string, platform: PlatformKey | "douyin", value: string) {
    updateProfile(profileId, (profile) => ({
      ...profile,
      [platform]: { ...(profile[platform] || {}), gemlogin_profile_id: value },
    }));
  }

  function applyOneGemLoginId(profileId: string) {
    const profile = profiles[profileId];
    if (!profile) return;
    const value = String(profile.douyin?.gemlogin_profile_id || profile.id);
    updateProfile(profileId, (current) => ({
      ...current,
      douyin: { ...(current.douyin || {}), gemlogin_profile_id: value },
      tiktok: { ...(current.tiktok || {}), gemlogin_profile_id: value },
      youtube: { ...(current.youtube || {}), gemlogin_profile_id: value },
      facebook: { ...(current.facebook || {}), gemlogin_profile_id: value },
      x: { ...(current.x || {}), gemlogin_profile_id: value },
      instagram: { ...(current.instagram || {}), gemlogin_profile_id: value },
      threads: { ...(current.threads || {}), gemlogin_profile_id: value },
    }));
  }

  return {
    updateProfile,
    updateBrowser,
    setBrowserRunMode,
    updateGemLoginId,
    applyOneGemLoginId,
  };
}
