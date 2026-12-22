import { EmptyState, SkeletonRows } from "../../shared/components/Common";
import { PLATFORM_NAME, PlatformLogo } from "../../shared/components/PlatformLogo";
import { ProfileAvatar } from "../../shared/components/ProfileAvatar";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey } from "../../shared/types";
import type { usePublishTargets } from "./hooks/usePublishTargets";
import { PLATFORM_LABELS } from "./utils";
import type { YoutubeFit } from "./youtubeFit";

/** The Profiles by platforms table: where a video is published to. */
export function TargetMatrix({
  profiles,
  targets,
  toggleProfile,
  togglePlatform,
  youtubeTypes,
  setYoutubeType,
  youtubeFits,
  query = "",
}: Omit<ReturnType<typeof usePublishTargets>, "selectedTargets"> & {
  query?: string;
  /** What YouTube makes of the videos being posted; null while looking, left out when unknown. */
  youtubeFits?: YoutubeFit[] | null;
}) {
  const { l } = useI18n();
  const visibleProfiles = (profiles.data?.profiles ?? [])
    .filter((profile) => `${profile.id} ${profile.name}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
    .sort((left, right) => Number(right.available) - Number(left.available));
  return profiles.loading && !profiles.data ? (
    <SkeletonRows count={3} />
  ) : profiles.error && !profiles.data ? (
    <EmptyState error message={profiles.error} />
  ) : !profiles.data?.profiles.length ? (
    <EmptyState message={l("Chưa có hồ sơ nào được cấu hình", "No Profiles are configured", "尚未配置任何配置文件")} />
  ) : !visibleProfiles.length ? (
    <EmptyState message={l("Không tìm thấy hồ sơ", "No matching profiles", "未找到配置文件")} />
  ) : (
    <div className="pc-targets-list">
      {visibleProfiles.map((profile) => {
        const selected = Boolean(targets[profile.id]);
        return (
          <div
            key={profile.id}
            className={`pc-target ${selected ? "selected" : ""} ${!profile.available ? "disabled" : ""}`}
            onClick={(event) => {
              if (!profile.available) return;
              const target = event.target as HTMLElement;
              if (target.closest(".pc-target-head, .pc-youtube-choice") || (selected && target.closest(".pc-chip"))) return;
              toggleProfile(profile);
            }}
          >
            <label className="pc-target-head" title={profile.available ? undefined : profile.reason}>
              <input
                type="checkbox"
                checked={selected}
                disabled={!profile.available}
                onChange={() => toggleProfile(profile)}
                aria-label={`P${profile.id} ${profile.name}`}
              />
              <ProfileAvatar id={profile.id} name={profile.name} avatar={profile.avatar} size={30} />
              <span className="pc-target-name">
                <strong>{profile.name}</strong>
                <small className="mono">P{profile.id}</small>
              </span>
            </label>
            <div className="pc-chips">
              {!profile.available && <small className="pc-reason">{profile.reason}</small>}
              {(Object.keys(PLATFORM_LABELS) as PlatformKey[]).map((platform) =>
                profile.available && profile.platforms[platform] ? (
                  <label
                    key={platform}
                    className={`pc-chip ${targets[profile.id]?.includes(platform) ? "on" : ""} ${selected ? "" : "off"}`}
                    title={PLATFORM_LABELS[platform]}
                  >
                    <input
                      type="checkbox"
                      checked={targets[profile.id]?.includes(platform) || false}
                      disabled={!selected}
                      onChange={() => togglePlatform(profile, platform)}
                      aria-label={`${profile.name} ${PLATFORM_LABELS[platform]}`}
                    />
                    <PlatformLogo platform={platform} size={13} />
                    {PLATFORM_NAME[platform]}
                  </label>
                ) : null,
              )}
              {profile.available && !Object.values(profile.platforms).some(Boolean) && (
                <small className="pc-na">
                  {l(
                    "Chưa bật nền tảng nào (bật trong tab Hồ sơ)",
                    "No platform enabled (enable one in the Profiles tab)",
                    "尚未启用平台（请在“配置文件”中启用）",
                  )}
                </small>
              )}
            </div>
            {selected && targets[profile.id]?.includes("youtube") && (youtubeFits === undefined || youtubeFits?.includes("ask")) && (
              <div
                className="pc-youtube-choice"
                role="group"
                aria-label={l(
                  `Video ngang trên YouTube của ${profile.name}`,
                  `Landscape videos on YouTube for ${profile.name}`,
                  `${profile.name} 的 YouTube 横屏视频`,
                )}
              >
                <span>{l("Video ngang trên YouTube", "Landscape videos on YouTube", "YouTube 横屏视频")}</span>
                {(["shorts", "regular"] as const).map((videoType) => (
                  <button
                    key={videoType}
                    type="button"
                    aria-pressed={(youtubeTypes[profile.id] || profile.youtube_video_type || "shorts") === videoType}
                    onClick={() => setYoutubeType(profile.id, videoType)}
                  >
                    {videoType === "shorts"
                      ? l("Chuyển thành Shorts", "Turn into Shorts", "转为 Shorts")
                      : l("Giữ video ngang", "Keep landscape", "保持横屏")}
                  </button>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
