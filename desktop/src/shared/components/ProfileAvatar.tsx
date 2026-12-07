import { useMemo } from "react";
import { usePolling } from "../hooks/usePolling";
import type { ProfileSummary } from "../types";

/** A Profile's picture, or its first letter on a coloured tile when it has none. */
export function ProfileAvatar({
  id,
  name,
  avatar,
  size = 22,
}: {
  id: string;
  name?: string;
  avatar?: string;
  size?: number;
}) {
  const style = { width: size, height: size, fontSize: Math.max(9, Math.round(size * 0.46)) };
  if (avatar) return <img className="profile-avatar" src={avatar} alt="" style={style} />;
  const letter = (name || id || "?").trim().charAt(0).toUpperCase();
  return (
    <span className="profile-avatar placeholder" style={style} aria-hidden="true">
      {letter}
    </span>
  );
}

/** Profile id -> name and picture, from the same list the Monitor tab polls (one shared request). */
export function useProfileDirectory(): Record<string, { name: string; avatar: string }> {
  const profiles = usePolling<{ profiles: ProfileSummary[] }>("/api/profiles", 10_000);
  return useMemo(() => {
    const rows = profiles.data?.profiles;
    return Object.fromEntries(
      (Array.isArray(rows) ? rows : []).map((profile) => [profile.id, { name: profile.name, avatar: profile.avatar || "" }]),
    );
  }, [profiles.data?.profiles]);
}
