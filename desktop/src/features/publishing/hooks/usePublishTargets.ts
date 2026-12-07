import { useMemo, useState } from "react";
import { usePolling } from "../../../shared/hooks/usePolling";
import type { PlatformKey, PublishTarget, PublisherProfile } from "../../../shared/types";

/** Which Profiles and platforms the batch goes to. Sign-in is checked after the jobs are created, not here. */
export function usePublishTargets(initial: Record<string, PlatformKey[]> = {}) {
  const profiles = usePolling<{ profiles: PublisherProfile[] }>("/api/publisher/profiles", 10_000);
  const [targets, setTargets] = useState<Record<string, PlatformKey[]>>(initial);

  const selectedTargets = useMemo<PublishTarget[]>(
    () =>
      Object.entries(targets)
        .filter(([, platforms]) => platforms.length > 0)
        .map(([profileId, platforms]) => ({ profile_id: profileId, platforms })),
    [targets],
  );
  function toggleProfile(profile: PublisherProfile) {
    if (!profile.available) return;
    setTargets((current) => {
      if (current[profile.id]) {
        const next = { ...current };
        delete next[profile.id];
        return next;
      }
      const enabled = (Object.keys(profile.platforms) as PlatformKey[]).filter(
        (platform) => profile.platforms[platform],
      );
      return { ...current, [profile.id]: enabled };
    });
  }

  function togglePlatform(profile: PublisherProfile, platform: PlatformKey) {
    if (!profile.platforms[platform] || !targets[profile.id]) return;
    setTargets((current) => {
      const selected = current[profile.id] || [];
      const nextPlatforms = selected.includes(platform)
        ? selected.filter((item) => item !== platform)
        : [...selected, platform];
      return { ...current, [profile.id]: nextPlatforms };
    });
  }

  return {
    profiles,
    targets,
    selectedTargets,
    toggleProfile,
    togglePlatform,
  };
}
