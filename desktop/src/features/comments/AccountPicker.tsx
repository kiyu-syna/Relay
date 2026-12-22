import { Search, Users } from "lucide-react";
import { useState } from "react";
import { Modal } from "../../shared/components/Common";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { ProfileAvatar } from "../../shared/components/ProfileAvatar";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey, PublisherProfile } from "../../shared/types";

const PLATFORMS: PlatformKey[] = ["tiktok", "youtube", "facebook", "instagram", "x", "threads"];

type Props = {
  profiles: PublisherProfile[];
  profileId: string;
  platform: PlatformKey | "";
  onChange(profileId: string, platform: PlatformKey): void;
};

/** One account (a profile on one platform), picked the way the Đăng bài tab picks profiles: a chip and a dialog. */
export function AccountPicker({ profiles, profileId, platform, onChange }: Props) {
  const { l } = useI18n();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const chosen = profiles.find((profile) => profile.id === profileId);
  const needle = query.trim().toLocaleLowerCase();
  const shown = profiles.filter((profile) => !needle || `${profile.name} ${profile.id}`.toLocaleLowerCase().includes(needle));

  return (
    <div className="pc-picked">
      {chosen && platform && (
        <span className="pc-picked-item">
          <ProfileAvatar id={chosen.id} name={chosen.name} avatar={chosen.avatar} size={24} />
          <strong>{chosen.name || `#${chosen.id}`}</strong>
          <PlatformLogo platform={platform} size={14} />
          <small className="pc-picked-mode">{PLATFORM_NAME[platform]}</small>
        </span>
      )}
      <button type="button" className="pc-pick-btn" onClick={() => setOpen(true)}>
        <Users size={14} />
        {chosen && platform ? l("Đổi tài khoản", "Change account", "更换账号") : l("Chọn tài khoản", "Choose an account", "选择账号")}
      </button>
      {open && (
        <Modal
          title={l("Chọn tài khoản", "Choose an account", "选择账号")}
          onClose={() => setOpen(false)}
          className="pc-pick-modal"
          footer={
            <button className="primary-button" onClick={() => setOpen(false)}>
              {l("Xong", "Done", "完成")}
            </button>
          }
        >
          <div className="pc-pick-tools">
            <span>{l("Bấm vào nền tảng của hồ sơ để chọn.", "Click a profile's platform to pick it.", "点击配置的平台以选择。")}</span>
            <label className="pc-pick-search">
              <Search size={15} aria-hidden="true" />
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={l("Tìm hồ sơ", "Search profiles", "搜索配置文件")}
                aria-label={l("Tìm hồ sơ", "Search profiles", "搜索配置文件")}
              />
            </label>
          </div>
          <div className="pc-targets-list cm-accounts" role="radiogroup" aria-label={l("Tài khoản", "Account", "账号")}>
            {shown.map((profile) => {
              const enabled = PLATFORMS.filter((item) => profile.platforms?.[item]);
              return (
                <div key={profile.id} className={`pc-target ${profile.id === profileId ? "selected" : ""}`}>
                  <div className="pc-target-head">
                    <ProfileAvatar id={profile.id} name={profile.name} avatar={profile.avatar} size={26} />
                    <span className="pc-target-name">
                      <strong>{profile.name || `#${profile.id}`}</strong>
                      <small>#{profile.id}</small>
                    </span>
                  </div>
                  <div className="pc-chips">
                    {enabled.length === 0 && <span className="pc-na">{l("Chưa bật nền tảng nào", "No platform enabled", "未启用平台")}</span>}
                    {enabled.map((item) => {
                      const on = profile.id === profileId && platform === item;
                      return (
                        <label key={item} className={`pc-chip ${on ? "on" : ""}`}>
                          <input
                            type="radio"
                            name="cm-account"
                            checked={on}
                            onChange={() => {
                              onChange(profile.id, item);
                              setOpen(false);
                            }}
                          />
                          <PlatformLogo platform={item} size={12} />
                          {PLATFORM_NAME[item]}
                        </label>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </Modal>
      )}
    </div>
  );
}
