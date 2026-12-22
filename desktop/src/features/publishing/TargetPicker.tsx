import { Search, Users, X } from "lucide-react";
import { useState } from "react";
import { Modal } from "../../shared/components/Common";
import { PlatformLogo } from "../../shared/components/PlatformLogo";
import { ProfileAvatar } from "../../shared/components/ProfileAvatar";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey } from "../../shared/types";
import { TargetMatrix } from "./TargetMatrix";

type MatrixProps = Parameters<typeof TargetMatrix>[0];

/** The chosen profiles as chips, with a button that opens the full list in a dialog. */
export function TargetPicker({
  profiles,
  targets,
  toggleProfile,
  togglePlatform,
  youtubeTypes,
  setYoutubeType,
  youtubeFits,
}: MatrixProps) {
  const { l } = useI18n();
  const regular = l("YouTube thường", "Regular YouTube", "普通 YouTube");
  /** How this profile's YouTube posts will show up; "" while the videos are still being looked at. */
  const youtubeMode = (chosen: string) => {
    if (youtubeFits === null) return "";
    if (youtubeFits && !youtubeFits.includes("ask")) {
      if (youtubeFits.length > 1) return `Shorts + ${regular}`;
      return youtubeFits[0] === "regular" ? regular : youtubeFits.length ? "YouTube Shorts" : "";
    }
    return `${l("Video ngang", "Landscape", "横屏")}: ${chosen === "regular" ? regular : "YouTube Shorts"}`;
  };
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const chosen = (profiles.data?.profiles ?? []).filter((profile) => (targets[profile.id] ?? []).length > 0);
  const availableCount = (profiles.data?.profiles ?? []).filter((profile) => profile.available).length;
  return (
    <div className="pc-picked">
      {chosen.map((profile) => (
        <span className="pc-picked-item" key={profile.id}>
          <ProfileAvatar id={profile.id} name={profile.name} avatar={profile.avatar} size={24} />
          <strong>{profile.name}</strong>
          {(targets[profile.id] ?? []).map((platform) => (
            <PlatformLogo key={platform} platform={platform as PlatformKey} size={14} />
          ))}
          {(targets[profile.id] ?? []).includes("youtube") &&
            youtubeMode(youtubeTypes[profile.id] || profile.youtube_video_type || "shorts") && (
              <small className="pc-picked-mode">
                {youtubeMode(youtubeTypes[profile.id] || profile.youtube_video_type || "shorts")}
              </small>
            )}
          <button
            type="button"
            className="pc-picked-x"
            title={l("Bỏ hồ sơ này", "Remove this profile", "移除此配置文件")}
            aria-label={`${l("Bỏ hồ sơ", "Remove profile", "移除配置文件")} ${profile.name}`}
            onClick={() => toggleProfile(profile)}
          >
            <X size={12} />
          </button>
        </span>
      ))}
      <button type="button" className="pc-pick-btn" onClick={() => setOpen(true)}>
        <Users size={14} />
        {chosen.length
          ? l("Đổi hồ sơ", "Change profiles", "更改配置文件")
          : l("Chọn hồ sơ", "Choose profiles", "选择配置文件")}
      </button>
      {open && (
        <Modal
          title={l("Chọn hồ sơ đăng", "Choose profiles", "选择配置文件")}
          onClose={() => setOpen(false)}
          className="pc-pick-modal"
          footer={
            <button className="primary-button" onClick={() => setOpen(false)}>
              {l("Xong", "Done", "完成")}
              {chosen.length ? ` (${chosen.length})` : ""}
            </button>
          }
        >
          <div className="pc-pick-tools">
            <span>
              {l(
                `${chosen.length} đã chọn · ${availableCount} khả dụng`,
                `${chosen.length} selected · ${availableCount} available`,
                `已选 ${chosen.length} · 可用 ${availableCount}`,
              )}
            </span>
            <label className="pc-pick-search">
              <Search size={15} aria-hidden="true" />
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={l("Tìm hồ sơ", "Search profiles", "搜索配置文件")}
                aria-label={l("Tìm hồ sơ đăng", "Search publishing profiles", "搜索发布配置文件")}
              />
            </label>
          </div>
          <TargetMatrix
            profiles={profiles}
            targets={targets}
            toggleProfile={toggleProfile}
            togglePlatform={togglePlatform}
            youtubeTypes={youtubeTypes}
            setYoutubeType={setYoutubeType}
            youtubeFits={youtubeFits}
            query={query}
          />
        </Modal>
      )}
    </div>
  );
}
