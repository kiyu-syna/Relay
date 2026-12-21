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
}: MatrixProps) {
  const { l } = useI18n();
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
          {(targets[profile.id] ?? []).includes("youtube") && (
            <small className="pc-picked-mode">
              {(youtubeTypes[profile.id] || profile.youtube_video_type || "shorts") === "regular"
                ? l("YouTube thường", "Regular YouTube", "普通 YouTube")
                : "YouTube Shorts"}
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
            query={query}
          />
        </Modal>
      )}
    </div>
  );
}
