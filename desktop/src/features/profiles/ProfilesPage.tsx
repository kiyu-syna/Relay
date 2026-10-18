import { useEffect, useState } from "react";
import { useI18n } from "../../shared/i18n";
import {
  AlertTriangle,
  Check,
  CircleUserRound,
  FolderOpen,
  ListFilter,
  Plus,
  RadioTower,
  Save,
  Share2,
  Trash2,
} from "lucide-react";
import { EmptyState, Modal, PlatformMarks, SkeletonRows } from "../../shared/components/Common";
import { profilePlatforms as platforms } from "./constants";
import { ProcessingSection } from "./ProcessingSection";
import { useProfilesController } from "./hooks/useProfilesController";
import { tiktokInputValue } from "./utils";
import "./profiles.css";

type CaptionMode = "default" | "original" | "translate" | "telegram";

/** Times like "12:00, 19:30"; the list is saved when the field loses focus. */
function PublishHoursField({ hours, onChange }: { hours: string[]; onChange(hours: string[]): void }) {
  const { l } = useI18n();
  const [text, setText] = useState(hours.join(", "));
  const [synced, setSynced] = useState(hours.join(","));
  if (hours.join(",") !== synced) {
    // A different profile (or a save) changed the saved list.
    setSynced(hours.join(","));
    setText(hours.join(", "));
  }
  return (
    <label className="publish-hours-field">
      <span>
        <strong>{l("Giờ đăng mặc định", "Default publish times", "默认发布时间")}</strong>
        <small>
          {l(
            "Dùng cho trang Lịch đăng, ví dụ: 12:00, 19:30",
            "Used by the Publish calendar, e.g. 12:00, 19:30",
            "供发布日历使用，例如：12:00, 19:30",
          )}
        </small>
      </span>
      <input
        value={text}
        placeholder="17:00"
        onChange={(event) => setText(event.target.value)}
        onBlur={() => {
          const parsed = text
            .split(/[,\s;]+/)
            .map((value) => value.trim())
            .filter((value) => /^\d{1,2}:\d{2}$/.test(value));
          onChange(parsed.length ? parsed : ["17:00"]);
        }}
      />
    </label>
  );
}

function PlatformNumberSetting({
  title,
  hint,
  unit,
  value,
  min,
  max,
  onChange,
}: {
  title: string;
  hint: string;
  unit: string;
  value: number;
  min: number;
  max: number;
  onChange(value: number): void;
}) {
  return (
    <label className="platform-setting">
      <span>
        <strong>{title}</strong>
        <small>{hint}</small>
      </span>
      <span className="platform-number">
        <input
          type="number"
          min={min}
          max={max}
          value={value}
          onChange={(event) => onChange(Number(event.target.value) || 0)}
        />
        {unit && <em>{unit}</em>}
      </span>
    </label>
  );
}

export default function ProfilesPage() {
  const {
    l,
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
    bulkSources,
    setBulkSources,
    testingSource,
    sourceTestMessage,
    sourceTestError,
    sources,
    hasChanges,
    enabledPlatformCount,
    update,
    updatePlatform,
    save,
    createProfile,
    deleteProfile,
    selectProfile,
    updateSource,
    updateTikTokUsername,
    addSource,
    removeSource,
    addBulkSources,
    testSource,
  } = useProfilesController();

  const [bulkText, setBulkText] = useState("");

  const currentCaptions: string[] = profile
    ? Array.isArray(profile.default_captions)
      ? profile.default_captions
      : profile.default_caption
        ? [profile.default_caption]
        : []
    : [];

  useEffect(() => {
    if (profile) {
      const caps = Array.isArray(profile.default_captions)
        ? profile.default_captions
        : profile.default_caption
          ? [profile.default_caption]
          : [];
      setBulkText(caps.join("\n"));
    } else {
      setBulkText("");
    }
  }, [profile?.id]);

  const parseCaptionsFromText = (text: string): string[] => {
    return text
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
  };

  const handleBulkTextChange = (text: string) => {
    setBulkText(text);
    const parsed = parseCaptionsFromText(text);
    update({
      default_captions: parsed,
      default_caption: parsed[0] || "",
    });
  };

  const handleClearAllCaptions = () => {
    update({
      default_captions: [],
      default_caption: "",
    });
    setBulkText("");
  };

  const canPickFolder = typeof window !== "undefined" && Boolean(window.dyna?.selectFolder);

  async function chooseSaveFolder() {
    if (!window.dyna?.selectFolder) return;
    const selected = await window.dyna.selectFolder(profile?.save_dir || undefined);
    if (selected) update({ save_dir: selected });
  }

  if (summaries.loading && !summaries.data) return <SkeletonRows count={8} />;
  if (summaries.error && !summaries.data) return <EmptyState error message={summaries.error} />;

  const captionOptions = profile?.caption_options || {};
  const captionMode: CaptionMode = captionOptions.telegram_use_custom_caption
    ? "telegram"
    : captionOptions.auto_translate
      ? "translate"
      : captionOptions.tiktok_use_original_desc || captionOptions.douyin_use_original_desc
        ? "original"
        : "default";
  const captionModes: { id: CaptionMode; title: string; hint: string }[] = [
    {
      id: "default",
      title: l("Mô tả mặc định", "Default caption", "默认文案"),
      hint: l("Dùng danh sách mô tả đã nhập ở trên", "Use the captions listed above", "使用上方填写的文案"),
    },
    {
      id: "original",
      title: l("Mô tả gốc", "Original caption", "原始文案"),
      hint: l("Giữ nguyên mô tả của video nguồn", "Keep the source video's caption", "保留源视频的文案"),
    },
    {
      id: "translate",
      title: l("Tự dịch bằng AI", "AI translation", "AI 自动翻译"),
      hint: l(
        "Dịch mô tả gốc theo prompt của bạn",
        "Translate the original caption with your prompt",
        "按您的提示词翻译原始文案",
      ),
    },
    {
      id: "telegram",
      title: l("Nhập qua Telegram", "Send via Telegram", "通过 Telegram 输入"),
      hint: l("Bạn trả lời caption cho từng video", "You reply with a caption for each video", "为每个视频回复文案"),
    },
  ];
  function setCaptionOption(patch: Record<string, unknown>) {
    update({ caption_options: { ...(profile?.caption_options || {}), ...patch } });
  }
  function setCaptionMode(mode: CaptionMode) {
    // The four sources are mutually exclusive; keep the pin and prompt text for later.
    setCaptionOption({
      tiktok_use_original_desc: mode === "original",
      douyin_use_original_desc: mode === "original",
      auto_translate: mode === "translate",
      telegram_use_custom_caption: mode === "telegram",
    });
  }

  return (
    <div className="profiles-layout">
      <aside className="profile-picker">
        <header>
          <div>
            <h2>{l("Hồ sơ", "Profiles", "配置文件")}</h2>
            <small>{l("Quản lý nguồn và nền tảng", "Manage sources and platforms", "管理来源和平台")}</small>
          </div>
          <div className="inline-actions">
            <span className="profile-count">{summaries.data?.profiles.length || 0}</span>
            <button
              className="icon-button primary"
              onClick={() => setCreateOpen(true)}
              title={l("Tạo hồ sơ", "Create Profile", "创建配置文件")}
            >
              <Plus size={15} />
            </button>
          </div>
        </header>
        <div>
          {summaries.data?.profiles.map((item) => (
            <button
              key={item.id}
              className={`${selectedId === item.id ? "selected" : ""} ${item.enabled ? "enabled" : "disabled"}`}
              onClick={() => selectProfile(item.id)}
            >
              <b>{item.id}</b>
              <span>
                <strong>
                  {item.name}
                  <i
                    className="profile-enabled-dot"
                    title={item.enabled ? l("Đang bật", "Enabled", "已启用") : l("Đang tắt", "Disabled", "已禁用")}
                  />
                </strong>
                <small>
                  {item.source_count} {l("nguồn", "sources", "个来源")} · {item.check_interval_minutes}{" "}
                  {l("phút", "minutes", "分钟")}
                </small>
              </span>
              <PlatformMarks platforms={item.platforms} />
            </button>
          ))}
        </div>
      </aside>

      <div className="profile-editor">
        {!profile ? (
          <SkeletonRows count={7} />
        ) : (
          <>
            <div className="editor-toolbar">
              <div className="profile-editor-title">
                <span>{profile.id}</span>
                <div>
                  <h2>{profile.name}</h2>
                  <p>
                    {l("Mã hồ sơ", "Profile ID", "配置文件 ID")} {profile.id}
                  </p>
                </div>
                <label
                  className={`profile-enable-toggle ${profile.enabled ? "enabled" : "disabled"}`}
                  title={l("Bật/tắt hồ sơ này", "Turn this Profile on or off", "启用或停用此配置文件")}
                >
                  <input
                    type="checkbox"
                    checked={profile.enabled}
                    onChange={(event) => update({ enabled: event.target.checked })}
                  />
                  <i aria-hidden="true" />
                  <span>
                    {profile.enabled ? l("Đang bật", "Enabled", "已启用") : l("Đang tắt", "Disabled", "已禁用")}
                  </span>
                </label>
              </div>
              <div className="toolbar-actions">
                {message && (
                  <span className={messageError ? "save-message error" : "save-message"}>
                    {messageError ? <AlertTriangle size={14} /> : <Check size={14} />}
                    {message}
                  </span>
                )}
                {hasChanges && !message && (
                  <span className="unsaved-message">
                    {l("Có thay đổi chưa lưu", "Unsaved changes", "有未保存的更改")}
                  </span>
                )}
                <button
                  className="icon-button danger"
                  onClick={() => setDeleteOpen(true)}
                  title={l("Xóa hồ sơ", "Delete Profile", "删除配置文件")}
                >
                  <Trash2 size={16} />
                </button>
                <button className="primary-button" onClick={() => void save()} disabled={saving || !hasChanges}>
                  <Save size={16} />
                  {saving ? l("Đang lưu", "Saving", "正在保存") : l("Lưu thay đổi", "Save changes", "保存更改")}
                </button>
              </div>
            </div>

            <div className="profile-summary-strip">
              <div>
                <span>{l("Nguồn theo dõi", "Tracking sources", "跟踪来源")}</span>
                <strong>
                  {sources.filter((source) => source.enabled !== false).length}/{sources.length}
                </strong>
                <small>
                  {l(
                    `${sources.filter((source) => source.platform === "tiktok").length} TikTok · ${sources.filter((source) => source.platform === "douyin").length} Douyin`,
                    `${sources.filter((source) => source.platform === "tiktok").length} TikTok · ${sources.filter((source) => source.platform === "douyin").length} Douyin`,
                    `${sources.filter((source) => source.platform === "tiktok").length} TikTok · ${sources.filter((source) => source.platform === "douyin").length} 抖音`,
                  )}
                </small>
              </div>
              <div>
                <span>{l("Nền tảng đăng", "Publishing platforms", "发布平台")}</span>
                <strong>{enabledPlatformCount}/3</strong>
                <small>{l("đã chọn", "selected", "已选择")}</small>
              </div>
            </div>

            <section className="form-section">
              <div className="profile-section-heading">
                <span>
                  <CircleUserRound size={18} />
                </span>
                <div>
                  <h3>{l("Thông tin chung", "General information", "基本信息")}</h3>
                  <p>
                    {l(
                      "Tên, chu kỳ quét và cách xử lý mặc định của hồ sơ",
                      "Name, scan interval, and default Profile behavior",
                      "配置文件名称、扫描周期和默认行为",
                    )}
                  </p>
                </div>
              </div>
              <div className="form-grid">
                <label>
                  <span>{l("Tên hồ sơ", "Profile name", "配置文件名称")}</span>
                  <input value={profile.name} onChange={(event) => update({ name: event.target.value })} />
                </label>
                <label className="full">
                  <span>{l("Thư mục lưu video", "Video folder", "视频保存文件夹")}</span>
                  <div className="folder-field">
                    <input
                      value={profile.save_dir || ""}
                      placeholder={l(
                        "Mặc định: Videos\\Tracking Douyin\\Profile " + profile.id,
                        "Default: Videos\\Tracking Douyin\\Profile " + profile.id,
                        "默认：Videos\\Tracking Douyin\\Profile " + profile.id,
                      )}
                      onChange={(event) => update({ save_dir: event.target.value })}
                    />
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={!canPickFolder}
                      onClick={() => void chooseSaveFolder()}
                      title={
                        canPickFolder
                          ? undefined
                          : l(
                              "Chỉ dùng được trong ứng dụng Relay Desktop",
                              "Only available in Relay Desktop",
                              "仅可在 Relay Desktop 中使用",
                            )
                      }
                    >
                      <FolderOpen size={15} />
                      {l("Chọn thư mục", "Choose folder", "选择文件夹")}
                    </button>
                  </div>
                </label>
                <div className="full caption-source-options">
                  <span className="caption-source-title">
                    {l("Nguồn mô tả khi đăng", "Caption source", "发布文案来源")}
                  </span>
                  <div className="caption-mode-grid" role="radiogroup">
                    {captionModes.map((mode) => (
                      <label key={mode.id} className={`caption-mode ${captionMode === mode.id ? "selected" : ""}`}>
                        <input
                          type="radio"
                          name={`caption-mode-${profile.id}`}
                          checked={captionMode === mode.id}
                          onChange={() => setCaptionMode(mode.id)}
                        />
                        <strong>{mode.title}</strong>
                        <small>{mode.hint}</small>
                      </label>
                    ))}
                  </div>
                  {captionMode === "default" && (
                    <div className="captions-manager-section">
                      <div className="captions-manager-header">
                        <span className="captions-manager-title">
                          {l(
                            "Danh sách mô tả mặc định (xoay vòng khi đăng)",
                            "Default captions list (rotates per post)",
                            "默认文案列表（发布时轮换）",
                          )}
                        </span>
                        <div className="captions-bulk-stats">
                          <span className="captions-count-badge">
                            {currentCaptions.length} {l("mô tả", "captions", "条文案")}
                          </span>
                          {currentCaptions.length > 0 && (
                            <button
                              type="button"
                              className="small-button danger"
                              onClick={handleClearAllCaptions}
                              title={l("Xóa tất cả mô tả", "Clear all captions", "清空所有文案")}
                            >
                              <Trash2 size={13} />
                              {l("Xóa hết", "Clear all", "清空")}
                            </button>
                          )}
                        </div>
                      </div>
                      <textarea
                        className="captions-bulk-textarea"
                        rows={6}
                        value={bulkText}
                        onChange={(e) => handleBulkTextChange(e.target.value)}
                        placeholder={l(
                          "Mỗi dòng là một mô tả, dán nhiều dòng cùng lúc",
                          "One caption per line, paste many at once",
                          "每行一条文案，可一次粘贴多行",
                        )}
                      />
                    </div>
                  )}
                  {captionMode === "original" && (
                    <div className="caption-mode-detail">
                      <label className="switch-row">
                        <input
                          type="checkbox"
                          checked={profile.caption_options?.tiktok_use_original_desc === true}
                          disabled={
                            profile.caption_options?.tiktok_use_original_desc === true &&
                            profile.caption_options?.douyin_use_original_desc !== true
                          }
                          onChange={(event) => setCaptionOption({ tiktok_use_original_desc: event.target.checked })}
                        />
                        <span>{l("Video từ TikTok", "Videos from TikTok", "来自 TikTok 的视频")}</span>
                      </label>
                      <label className="switch-row">
                        <input
                          type="checkbox"
                          checked={profile.caption_options?.douyin_use_original_desc === true}
                          disabled={
                            profile.caption_options?.douyin_use_original_desc === true &&
                            profile.caption_options?.tiktok_use_original_desc !== true
                          }
                          onChange={(event) => setCaptionOption({ douyin_use_original_desc: event.target.checked })}
                        />
                        <span>
                          {l("Video từ Douyin (tiếng Trung)", "Videos from Douyin (Chinese)", "来自抖音的视频（中文）")}
                        </span>
                      </label>
                    </div>
                  )}
                  {captionMode === "translate" && (
                    <label className="translate-prompt-field">
                      <span>
                        {l(
                          "Prompt dịch (để trống để dùng prompt mặc định). API AI được cấu hình trong Cài đặt.",
                          "Translation prompt (leave empty for the default prompt). The AI API is set in Settings.",
                          "翻译提示词（留空使用默认提示词）。AI API 在“设置”中配置。",
                        )}
                      </span>
                      <textarea
                        rows={4}
                        value={profile.caption_options?.translate_prompt || ""}
                        placeholder={l(
                          "Dịch mô tả video sau sang tiếng Việt tự nhiên. Giữ nguyên hashtag, emoji và tên riêng. Chỉ trả về bản dịch.",
                          "Translate this video caption into natural Vietnamese. Keep hashtags, emoji and names. Return only the translation.",
                          "将下面的视频文案翻译成自然的越南语。保留话题标签、表情和专有名词，只返回译文。",
                        )}
                        onChange={(event) => setCaptionOption({ translate_prompt: event.target.value })}
                      />
                    </label>
                  )}
                  {captionMode === "telegram" && (
                    <div className="caption-mode-detail">
                      <label className="switch-row">
                        <input
                          type="checkbox"
                          checked={profile.caption_options?.telegram_pin_caption_message === true}
                          onChange={(event) => setCaptionOption({ telegram_pin_caption_message: event.target.checked })}
                        />
                        <span>{l("Ghim tin nhắn", "Pin the message", "置顶消息")}</span>
                      </label>
                    </div>
                  )}
                </div>
              </div>
            </section>

            <ProcessingSection profile={profile} onChange={update} />

            <section className="form-section">
              <div className="profile-section-heading">
                <span>
                  <ListFilter size={18} />
                </span>
                <div>
                  <h3>{l("Bộ lọc video", "Video filters", "视频筛选")}</h3>
                  <p>
                    {l(
                      "Chỉ tiếp nhận video đáp ứng các điều kiện bên dưới",
                      "Only accept videos matching the conditions below",
                      "仅接收符合以下条件的视频",
                    )}
                  </p>
                </div>
              </div>
              <div className="form-grid">
                <label>
                  <span>{l("Độ dài tối đa (giây)", "Maximum duration (seconds)", "最长时长（秒）")}</span>
                  <input
                    type="number"
                    min="1"
                    value={profile.filters?.max_duration_seconds || 120}
                    onChange={(event) =>
                      update({
                        filters: { ...(profile.filters || {}), max_duration_seconds: Number(event.target.value) },
                      })
                    }
                  />
                </label>
              </div>
            </section>

            <section className="form-section">
              <div className="form-section-title">
                <div className="profile-section-heading">
                  <span>
                    <RadioTower size={18} />
                  </span>
                  <div>
                    <h3>{l("Nguồn theo dõi", "Tracking sources", "跟踪来源")}</h3>
                    <p>
                      {l(
                        "Theo dõi đồng thời profile TikTok và Douyin trong cùng một hàng đợi",
                        "Monitor TikTok and Douyin Profiles in one queue",
                        "在同一队列中跟踪 TikTok 和抖音配置文件",
                      )}
                    </p>
                  </div>
                </div>
                <div className="inline-actions">
                  <button className="secondary-button" onClick={() => addSource("tiktok")}>
                    <Plus size={15} />
                    TikTok
                  </button>
                  <button className="secondary-button" onClick={() => addSource("douyin")}>
                    <Plus size={15} />
                    Douyin
                  </button>
                </div>
              </div>
              <div className="bulk-source-add">
                <textarea
                  rows={3}
                  value={bulkSources}
                  onChange={(event) => setBulkSources(event.target.value)}
                  placeholder={l(
                    "Mỗi dòng: @username (TikTok) hoặc sec_uid (Douyin).\nCó thể dùng: Tên gọi | định danh.",
                    "One per line: @username (TikTok) or sec_uid (Douyin).\nYou can use: Display name | identifier.",
                    "每行一个：@username（TikTok）或 sec_uid（抖音）。\n也可使用：显示名称 | 标识。",
                  )}
                />
                <button className="small-button" disabled={!bulkSources.trim()} onClick={addBulkSources}>
                  <Plus size={14} />
                  {l("Thêm các nguồn", "Add sources", "添加多个来源")}
                </button>
              </div>
              {sourceTestMessage && (
                <div className={`source-test-result ${sourceTestError ? "error" : "success"}`}>{sourceTestMessage}</div>
              )}
              <div className="source-list">
                {sources.map((source, index) => (
                  <div className="source-row" key={index}>
                    <b>{String(index + 1).padStart(2, "0")}</b>
                    <select
                      className={`source-platform-select ${source.platform}`}
                      value={source.platform}
                      onChange={(event) => updateSource(index, "platform", event.target.value)}
                    >
                      <option value="tiktok">TikTok</option>
                      <option value="douyin">Douyin</option>
                    </select>
                    <input
                      placeholder={l("Tên gợi nhớ", "Display name", "备注名称")}
                      value={source.display_name || ""}
                      onChange={(event) => updateSource(index, "display_name", event.target.value)}
                    />
                    {source.platform === "tiktok" ? (
                      <input
                        className="mono"
                        placeholder="@username"
                        value={tiktokInputValue(source)}
                        onChange={(event) => updateTikTokUsername(index, event.target.value)}
                      />
                    ) : (
                      <input
                        className="mono"
                        placeholder="sec_uid"
                        value={source.sec_uid || ""}
                        onChange={(event) => updateSource(index, "sec_uid", event.target.value)}
                      />
                    )}
                    <label className="compact-check">
                      <input
                        type="checkbox"
                        checked={source.enabled !== false}
                        onChange={(event) => updateSource(index, "enabled", event.target.checked)}
                      />
                      <span>{l("Bật", "On", "开启")}</span>
                    </label>
                    <button
                      className="small-button source-test-button"
                      disabled={testingSource >= 0}
                      onClick={() => void testSource(index)}
                    >
                      {testingSource === index ? l("Đang test", "Testing", "测试中") : "Test"}
                    </button>
                    <button
                      className="icon-button danger"
                      onClick={() => removeSource(index)}
                      title={l("Xóa nguồn", "Delete source", "删除来源")}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                ))}
              </div>
            </section>

            <section className="form-section">
              <div className="profile-section-heading">
                <span>
                  <Share2 size={18} />
                </span>
                <div>
                  <h3>{l("Nền tảng đăng", "Publishing platforms", "发布平台")}</h3>
                  <p>
                    {l(
                      "Chọn nơi đăng; TikTok → TikTok và Douyin → Douyin luôn tự động bị chặn",
                      "Choose destinations; TikTok → TikTok and Douyin → Douyin are always blocked automatically",
                      "选择发布位置；TikTok → TikTok 和抖音 → 抖音始终会被自动阻止",
                    )}
                  </p>
                </div>
              </div>
              <PublishHoursField
                hours={profile.publish_hours || ["17:00"]}
                onChange={(hours) => update({ publish_hours: hours })}
              />
              <div className="platform-config-grid">
                {platforms.map(([key, label]) => (
                  <div
                    className={`platform-config ${key} ${profile[key]?.enabled === true ? "enabled" : ""}`}
                    key={key}
                  >
                    <header>
                      <span>{key === "youtube" ? "▶" : key === "facebook" ? "f" : "♪"}</span>
                      <div>
                        <strong>{label}</strong>
                        <small>
                          {profile[key]?.enabled === true
                            ? l("Đang sử dụng", "Enabled", "使用中")
                            : l("Chưa bật", "Disabled", "未启用")}
                        </small>
                      </div>
                      <label className="switch-row">
                        <input
                          type="checkbox"
                          checked={profile[key]?.enabled === true}
                          onChange={(event) => updatePlatform(key, "enabled", event.target.checked)}
                        />
                        <span>{l("Bật", "On", "开启")}</span>
                      </label>
                    </header>
                    <div className="platform-settings">
                      <PlatformNumberSetting
                        title={l("Tối đa mỗi ngày", "Daily maximum", "每日上限")}
                        hint={l("0 = không giới hạn", "0 = no limit", "0 = 不限制")}
                        unit={l("video", "videos", "个视频")}
                        value={profile[key]?.daily_limit ?? 0}
                        min={0}
                        max={200}
                        onChange={(value) => updatePlatform(key, "daily_limit", Math.max(0, value))}
                      />
                      <PlatformNumberSetting
                        title={l("Cách nhau tối thiểu", "Minimum gap", "最小间隔")}
                        hint={
                          key === "tiktok"
                            ? l("giữa hai lần đăng", "between two posts", "两次发布之间")
                            : l("0 = không giãn cách", "0 = no gap", "0 = 不间隔")
                        }
                        unit={l("phút", "min", "分钟")}
                        value={profile[key]?.min_interval_minutes ?? (key === "tiktok" ? 10 : 0)}
                        min={key === "tiktok" ? 1 : 0}
                        max={1440}
                        onChange={(value) =>
                          updatePlatform(key, "min_interval_minutes", Math.max(key === "tiktok" ? 1 : 0, value))
                        }
                      />
                    </div>
                    {key === "youtube" && (
                      <details className="platform-advanced">
                        <summary>
                          {l("Chất lượng video (nâng cao)", "Video quality (advanced)", "视频质量（高级）")}
                        </summary>
                        <div className="platform-settings">
                          <label className="platform-setting">
                            <span>
                              <strong>Preset FFmpeg</strong>
                              <small>{l("chậm hơn = đẹp hơn", "slower = better", "越慢越好")}</small>
                            </span>
                            <select
                              value={profile.youtube?.preset || "slow"}
                              onChange={(event) => updatePlatform("youtube", "preset", event.target.value)}
                            >
                              {["veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"].map((preset) => (
                                <option key={preset}>{preset}</option>
                              ))}
                            </select>
                          </label>
                          <PlatformNumberSetting
                            title="CRF"
                            hint={l("thấp hơn = chất lượng cao hơn", "lower = higher quality", "越低质量越高")}
                            unit=""
                            value={profile.youtube?.crf ?? 16}
                            min={0}
                            max={51}
                            onChange={(value) => updatePlatform("youtube", "crf", value)}
                          />
                        </div>
                      </details>
                    )}
                  </div>
                ))}
              </div>
            </section>
          </>
        )}
      </div>
      {createOpen && (
        <Modal
          title={l("Tạo hồ sơ", "Create Profile", "创建配置文件")}
          onClose={() => setCreateOpen(false)}
          footer={
            <>
              <button className="secondary-button" onClick={() => setCreateOpen(false)}>
                {l("Hủy", "Cancel", "取消")}
              </button>
              <button
                className="primary-button"
                disabled={saving || !createId.trim()}
                onClick={() => void createProfile()}
              >
                <Plus size={15} />
                {l("Tạo hồ sơ", "Create Profile", "创建配置文件")}
              </button>
            </>
          }
        >
          <div className="form-grid">
            <label>
              <span>{l("Mã hồ sơ", "Profile ID", "配置文件 ID")}</span>
              <input
                autoFocus
                inputMode="numeric"
                value={createId}
                onChange={(event) => setCreateId(event.target.value.replace(/\D/g, ""))}
                placeholder={l("Ví dụ: 6", "Example: 6", "例如：6")}
              />
            </label>
            <label>
              <span>{l("Tên hồ sơ", "Profile name", "配置文件名称")}</span>
              <input
                value={createName}
                onChange={(event) => setCreateName(event.target.value)}
                placeholder={l("Tự điền nếu để trống", "Generated when left blank", "留空时自动填写")}
              />
            </label>
          </div>
        </Modal>
      )}
      {deleteOpen && profile && (
        <Modal
          title={l("Xóa hồ sơ", "Delete Profile", "删除配置文件")}
          onClose={() => setDeleteOpen(false)}
          footer={
            <>
              <button className="secondary-button" onClick={() => setDeleteOpen(false)}>
                {l("Giữ lại", "Keep", "保留")}
              </button>
              <button
                className="small-button danger destructive"
                disabled={saving}
                onClick={() => void deleteProfile()}
              >
                <Trash2 size={15} />
                {l("Xóa hồ sơ", "Delete Profile", "删除配置文件")}
              </button>
            </>
          }
        >
          <div className="confirm-copy">
            <AlertTriangle size={20} />
            <div>
              <strong>
                {l(
                  `Xóa hồ sơ ${profile.id} - ${profile.name}?`,
                  `Delete Profile ${profile.id} - ${profile.name}?`,
                  `删除配置文件 ${profile.id} - ${profile.name}？`,
                )}
              </strong>
              <p>
                {l(
                  "Cấu hình hồ sơ sẽ bị xóa. Lịch sử hàng đợi và dữ liệu đối chiếu được giữ lại để phục hồi khi cần.",
                  "The Profile configuration will be deleted. Queue history and reconciliation data are retained for recovery.",
                  "配置文件设置将被删除。队列历史和核对数据会保留，以便需要时恢复。",
                )}
              </p>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
