import { useEffect, useRef, useState } from "react";
import { request } from "../../../shared/api/client";
import { usePolling } from "../../../shared/hooks/usePolling";
import type { PlatformKey, ProfileConfig, ProfileSummary } from "../../../shared/types";
import { profilePlatforms } from "../constants";

type Localize = (vi: string, en: string, zh: string) => string;

/** Edits are saved by themselves once the person has stopped typing for this long. */
const AUTOSAVE_DELAY_MS = 900;

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function useProfileEditor(l: Localize) {
  const summaries = usePolling<{ profiles: ProfileSummary[] }>("/api/profiles", 10_000);
  const [selectedId, setSelectedId] = useState("");
  const [profile, setProfile] = useState<ProfileConfig | null>(null);
  const [savedProfile, setSavedProfile] = useState<ProfileConfig | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [messageError, setMessageError] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [createId, setCreateId] = useState("");
  const [createName, setCreateName] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  // The edit that last failed to save: autosave waits for a further edit instead of retrying it forever.
  const failedProfile = useRef<ProfileConfig | null>(null);

  useEffect(() => {
    if (!selectedId && summaries.data?.profiles.length) {
      setSelectedId(summaries.data.profiles[0].id);
    }
  }, [selectedId, summaries.data]);

  useEffect(() => {
    if (!selectedId) return;
    let cancelled = false;
    setProfile(null);
    setMessage("");
    void request<{ profile: ProfileConfig }>(`/api/profiles/${selectedId}`)
      .then((result) => {
        if (cancelled) return;
        setProfile(result.profile);
        setSavedProfile(result.profile);
        setMessageError(false);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setMessage(errorText(error));
        setMessageError(true);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  function update(next: Partial<ProfileConfig>) {
    setMessage("");
    setProfile((current) => (current ? { ...current, ...next } : current));
  }

  function updatePlatform(key: PlatformKey, field: string, value: unknown) {
    setMessage("");
    setProfile((current) =>
      current
        ? {
            ...current,
            [key]: { ...(current[key] || {}), [field]: value },
          }
        : current,
    );
  }

  async function save(): Promise<boolean> {
    if (!profile) return true;
    const attempted = profile;
    setSaving(true);
    setMessage("");
    try {
      const latest = await request<{ profile: ProfileConfig }>(`/api/profiles/${profile.id}`);
      const merged: ProfileConfig = {
        ...profile,
        browser: latest.profile.browser,
        douyin: {
          ...(profile.douyin || {}),
          gemlogin_profile_id: latest.profile.douyin?.gemlogin_profile_id || profile.id,
        },
        tiktok: {
          ...(profile.tiktok || {}),
          gemlogin_profile_id: latest.profile.tiktok?.gemlogin_profile_id || profile.id,
        },
        youtube: {
          ...(profile.youtube || {}),
          gemlogin_profile_id: latest.profile.youtube?.gemlogin_profile_id || profile.id,
        },
        facebook: {
          ...(profile.facebook || {}),
          gemlogin_profile_id: latest.profile.facebook?.gemlogin_profile_id || profile.id,
        },
        x: {
          ...(profile.x || {}),
          gemlogin_profile_id: latest.profile.x?.gemlogin_profile_id || profile.id,
        },
        instagram: {
          ...(profile.instagram || {}),
          gemlogin_profile_id: latest.profile.instagram?.gemlogin_profile_id || profile.id,
        },
        threads: {
          ...(profile.threads || {}),
          gemlogin_profile_id: latest.profile.threads?.gemlogin_profile_id || profile.id,
        },
      };
      const result = await request<{ profile: ProfileConfig }>(`/api/profiles/${profile.id}`, {
        method: "PUT",
        body: { profile: merged },
      });
      setProfile(result.profile);
      setSavedProfile(result.profile);
      setMessage(l("Đã lưu cấu hình hồ sơ", "Profile settings saved", "配置文件设置已保存"));
      setMessageError(false);
      failedProfile.current = null;
      await summaries.refresh();
      return true;
    } catch (error) {
      failedProfile.current = attempted;
      setMessage(errorText(error));
      setMessageError(true);
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function createProfile() {
    setSaving(true);
    setMessage("");
    try {
      // The code is not asked for: the next free number after the existing ones.
      const used = (summaries.data?.profiles || []).map((item) => Number.parseInt(item.id, 10)).filter(Number.isFinite);
      const nextId = String((used.length ? Math.max(...used) : 0) + 1);
      const result = await request<{ profile: ProfileConfig }>("/api/profiles", {
        method: "POST",
        body: { id: nextId, name: createName },
      });
      await summaries.refresh();
      setSelectedId(result.profile.id);
      setCreateOpen(false);
      setCreateId("");
      setCreateName("");
      setMessageError(false);
    } catch (error) {
      setMessage(errorText(error));
      setMessageError(true);
    } finally {
      setSaving(false);
    }
  }

  async function deleteProfile() {
    if (!profile) return;
    setSaving(true);
    setMessage("");
    try {
      await request(`/api/profiles/${encodeURIComponent(profile.id)}`, { method: "DELETE" });
      const nextId = summaries.data?.profiles.find((item) => item.id !== profile.id)?.id || "";
      setDeleteOpen(false);
      setProfile(null);
      setSavedProfile(null);
      setSelectedId(nextId);
      setMessageError(false);
      await summaries.refresh();
    } catch (error) {
      setMessage(errorText(error));
      setMessageError(true);
      setDeleteOpen(false);
    } finally {
      setSaving(false);
    }
  }

  const hasChanges = Boolean(profile && savedProfile && JSON.stringify(profile) !== JSON.stringify(savedProfile));
  useEffect(() => {
    if (!hasChanges || saving || !profile || failedProfile.current === profile) return;
    const timer = window.setTimeout(() => void save(), AUTOSAVE_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [profile, hasChanges, saving]);

  const enabledPlatformCount = profile ? profilePlatforms.filter(([key]) => profile[key]?.enabled === true).length : 0;

  async function selectProfile(profileId: string) {
    if (profileId === selectedId) return;
    if (hasChanges) {
      // Save what was just typed before leaving; only a failed save asks whether to discard it.
      const saved = await save();
      if (
        !saved &&
        !window.confirm(
          l(
            "Không lưu được thay đổi. Chuyển hồ sơ và bỏ các thay đổi này?",
            "The changes could not be saved. Switch Profiles and discard them?",
            "无法保存更改。切换配置文件并放弃更改吗？",
          ),
        )
      )
        return;
    }
    setSelectedId(profileId);
  }

  return {
    summaries,
    selectedId,
    profile,
    saving,
    message,
    messageError,
    createOpen,
    setCreateOpen,
    createId,
    setCreateId,
    createName,
    setCreateName,
    deleteOpen,
    setDeleteOpen,
    hasChanges,
    enabledPlatformCount,
    update,
    updatePlatform,
    save,
    createProfile,
    deleteProfile,
    selectProfile,
  };
}
