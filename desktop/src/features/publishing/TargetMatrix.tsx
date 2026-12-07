import { EmptyState, SkeletonRows } from "../../shared/components/Common";
import { PLATFORM_NAME, PlatformLogo } from "../../shared/components/PlatformLogo";
import { ProfileAvatar } from "../../shared/components/ProfileAvatar";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey } from "../../shared/types";
import type { usePublishTargets } from "./hooks/usePublishTargets";
import { PLATFORM_LABELS } from "./utils";

/** The Profiles by platforms table: where a video is published to. */
export function TargetMatrix({ profiles, targets, toggleProfile, togglePlatform }: Omit<ReturnType<typeof usePublishTargets>, "selectedTargets">) {
  const { l } = useI18n();
  return (
    profiles.loading && !profiles.data ? (
      <SkeletonRows count={3} />
    ) : profiles.error && !profiles.data ? (
      <EmptyState error message={profiles.error} />
    ) : !profiles.data?.profiles.length ? (
      <EmptyState message={l("Chưa có hồ sơ nào được cấu hình", "No Profiles are configured", "尚未配置任何配置文件")} />
    ) : (
      <table className="pc-matrix">
        <thead>
          <tr>
            <th />
            <th>{l("Hồ sơ", "Profile", "配置文件")}</th>
            {(Object.keys(PLATFORM_LABELS) as PlatformKey[]).map((platform) => (
              <th key={platform} className="pc-matrix-platform" title={PLATFORM_LABELS[platform]}>
                <PlatformLogo platform={platform} size={14} />
                <span>{PLATFORM_NAME[platform]}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {profiles.data.profiles.map((profile) => {
            const selected = Boolean(targets[profile.id]);
            return (
              <tr key={profile.id} className={`${selected ? "selected" : ""} ${!profile.available ? "disabled" : ""}`}>
                <td>
                  <input
                    type="checkbox"
                    checked={selected}
                    disabled={!profile.available}
                    onChange={() => toggleProfile(profile)}
                    aria-label={`P${profile.id} ${profile.name}`}
                  />
                </td>
                <td title={profile.available ? undefined : profile.reason}>
                  <span className="pc-profile">
                    <ProfileAvatar id={profile.id} name={profile.name} avatar={profile.avatar} size={20} />
                    <b className="mono">P{profile.id}</b> {profile.name}
                  </span>
                  {!profile.available && <small className="pc-reason">{profile.reason}</small>}
                </td>
                {(Object.keys(PLATFORM_LABELS) as PlatformKey[]).map((platform) => (
                  <td key={platform} className="pc-matrix-platform">
                    {profile.platforms[platform] ? (
                      <input
                        type="checkbox"
                        checked={targets[profile.id]?.includes(platform) || false}
                        disabled={!selected}
                        onChange={() => togglePlatform(profile, platform)}
                        aria-label={`${profile.name} ${PLATFORM_LABELS[platform]}`}
                        title={PLATFORM_LABELS[platform]}
                      />
                    ) : (
                      <span
                        className="pc-na"
                        title={l(
                          "Hồ sơ này chưa bật nền tảng này (bật trong tab Hồ sơ)",
                          "This Profile has not enabled this platform (enable it in the Profiles tab)",
                          "此配置文件未启用该平台（请在“配置文件”中启用）",
                        )}
                      >
                        {l("Tắt", "Off", "关")}
                      </span>
                    )}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    )
  );
}
