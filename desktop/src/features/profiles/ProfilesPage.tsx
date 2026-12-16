import { Fragment, useEffect, useRef, useState } from "react";
import { useI18n } from "../../shared/i18n";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronUp,
  CircleUserRound,
  FolderOpen,
  Globe,
  ListFilter,
  Plus,
  RadioTower,
  RefreshCw,
  Share2,
  Trash2,
} from "lucide-react";
import { EmptyState, Modal, PlatformMarks, SkeletonRows } from "../../shared/components/Common";
import { profilePlatforms as platforms } from "./constants";
import RunModeSwitch from "../browser/components/RunModeSwitch";
import ProxyDialog from "../browser/components/ProxyDialog";
import { PlatformLogo } from "../../shared/components/PlatformLogo";
import AvatarPicker from "./AvatarPicker";
import CaptionPromptTest from "./CaptionPromptTest";
import { BrowserMessage, PlatformSignInStatus, ProfileSignInActions } from "../browser/components/ProfileSignIn";
import { useBrowserAutomation } from "../browser/hooks/useBrowserAutomation";
import { useProfilesController } from "./hooks/useProfilesController";
import { tiktokInputValue } from "./utils";
import "./profiles.css";

type ProfileGroup = "douyin" | "normal";
type CaptionMode = "default" | "original" | "translate" | "generate";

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
        placeholder="17:00, 19:30"
        title={l("Có thể nhập nhiều giờ, cách nhau bằng dấu phẩy", "Several times may be entered, separated by commas", "可输入多个时间，用逗号分隔")}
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
  const browser = useBrowserAutomation();
  const [proxyOpen, setProxyOpen] = useState(false);
  // Sign-in actions and the browser-settings save share one message; show it next to whichever was used last.
  // Changing the run mode saves right away, once the new value is in state (saveDetails reads it from there).
  const runModeSavePending = useRef(false);
  const savedHeadless = browser.profiles[selectedId]?.browser?.headless;
  useEffect(() => {
    if (!runModeSavePending.current) return;
    runModeSavePending.current = false;
    void browser.saveDetails(selectedId);
  }, [savedHeadless]);

  const [sourcesCollapsed, setSourcesCollapsedState] = useState(() => {
    try {
      return localStorage.getItem("dyna-sources-collapsed") === "1";
    } catch {
      return false;
    }
  });
  function setSourcesCollapsed(collapsed: boolean) {
    setSourcesCollapsedState(collapsed);
    try {
      localStorage.setItem("dyna-sources-collapsed", collapsed ? "1" : "0");
    } catch {
      // Remembering it is a convenience only.
    }
  }
  // Only a label to tell profiles apart (no logic depends on it); kept in this browser.
  const [groups, setGroups] = useState<Record<string, ProfileGroup>>(() => {
    try {
      return JSON.parse(localStorage.getItem("dyna-profile-groups") || "{}");
    } catch {
      return {};
    }
  });
  const [dragId, setDragId] = useState<string | null>(null);
  const [dropGroup, setDropGroup] = useState<ProfileGroup | null>(null);
  function moveToGroup(id: string, group: ProfileGroup) {
    const next = { ...groups, [id]: group };
    setGroups(next);
    try {
      localStorage.setItem("dyna-profile-groups", JSON.stringify(next));
    } catch {
      // The grouping is a convenience only.
    }
  }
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

  const proxy = browser.profiles[selectedId]?.browser?.proxy;
  const captionOptions = profile?.caption_options || {};
  const captionMode: CaptionMode = captionOptions.ai_generate
    ? "generate"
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
      id: "generate",
      title: l("Tạo mô tả AI", "AI-written caption", "AI 生成文案"),
      hint: l("AI viết mô tả mới theo prompt của bạn", "AI writes a new caption from your prompt", "AI 按您的提示词撰写新文案"),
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
      ai_generate: mode === "generate",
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
          {(
            [
              ["douyin", l("Tracking Douyin", "Douyin tracking", "抖音跟踪")],
              ["normal", l("Đăng thường", "Regular posting", "普通发布")],
            ] as [ProfileGroup, string][]
          ).map(([group, title]) => {
            const members = (summaries.data?.profiles || []).filter((item) => (groups[item.id] || "normal") === group);
            return (
              <Fragment key={group}>
                <div
                  className={`profile-group-head ${dropGroup === group ? "drop" : ""}`}
                  onDragOver={(event) => {
                    event.preventDefault();
                    setDropGroup(group);
                  }}
                  onDrop={(event) => {
                    event.preventDefault();
                    const id = event.dataTransfer.getData("text/plain") || dragId;
                    if (id) moveToGroup(id, group);
                    setDragId(null);
                    setDropGroup(null);
                  }}
                >
                  <span>{title}</span>
                  <small className="mono">{members.length}</small>
                </div>
                {members.map((item) => (
                  <Fragment key={item.id}>
                <button
                  key={item.id}
                  draggable
                  onDragStart={(event) => {
                    setDragId(item.id);
                    event.dataTransfer.effectAllowed = "move";
                    event.dataTransfer.setData("text/plain", item.id);
                  }}
                  onDragEnd={() => {
                    setDragId(null);
                    setDropGroup(null);
                  }}
                  onDragOver={(event) => {
                    event.preventDefault();
                    setDropGroup(group);
                  }}
                  onDrop={(event) => {
                    event.preventDefault();
                    const id = event.dataTransfer.getData("text/plain") || dragId;
                    if (id) moveToGroup(id, group);
                    setDragId(null);
                    setDropGroup(null);
                  }}
                  className={`${selectedId === item.id ? "selected" : ""} ${item.enabled ? "enabled" : "disabled"} ${dragId === item.id ? "dragging" : ""}`}
                  onClick={() => selectProfile(item.id)}
                >
                  <b className={item.avatar ? "has-avatar" : ""}>{item.avatar ? <img src={item.avatar} alt="" /> : item.id}</b>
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
                  <PlatformMarks platforms={item.platforms} onlyEnabled />
                </button>
                  </Fragment>
                ))}
              </Fragment>
            );
          })}
        </div>
      </aside>

      <div className="profile-editor">
        {!profile ? (
          <SkeletonRows count={7} />
        ) : (
          <>
            <div className="editor-toolbar">
              <div className="profile-editor-title">
                <AvatarPicker id={profile.id} avatar={profile.avatar} onChange={(avatar) => update({ avatar })} />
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
                <div>
                  <ProfileSignInActions browser={browser} editorProfile={profile} />
                </div>
                {browser.profiles[profile.id] && (
                  <RunModeSwitch
                    profileId={profile.id}
                    headless={browser.profiles[profile.id].browser?.headless === true}
                    disabled={browser.busyIds.includes(profile.id)}
                    onChange={(mode) => {
                      runModeSavePending.current = true;
                      browser.setBrowserRunMode(profile.id, mode);
                    }}
                  />
                )}
                {browser.profiles[profile.id] && (
                  <button
                    type="button"
                    className={`secondary-button proxy-button ${proxy?.enabled ? "on" : ""}`}
                    onClick={() => setProxyOpen(true)}
                    title={proxy?.enabled ? proxy.server : l("Chưa dùng proxy", "No proxy", "未使用代理")}
                  >
                    <Globe size={14} />
                    Proxy
                    {proxy?.enabled && <i aria-hidden="true" />}
                  </button>
                )}
                <span
                  className={`autosave-state ${saving ? "saving" : messageError ? "error" : hasChanges ? "pending" : "saved"}`}
                  role="status"
                  title={message || undefined}
                >
                  {saving ? (
                    <>
                      <RefreshCw size={13} className="spin" />
                      {l("Đang lưu...", "Saving...", "正在保存...")}
                    </>
                  ) : messageError ? (
                    <>
                      <AlertTriangle size={13} />
                      <span className="autosave-error">{message}</span>
                      <button className="small-button" onClick={() => void save()}>
                        {l("Thử lại", "Retry", "重试")}
                      </button>
                    </>
                  ) : hasChanges ? (
                    <>
                      <i aria-hidden="true" />
                      {l("Chưa lưu · tự lưu...", "Unsaved · autosaving...", "未保存 · 自动保存中...")}
                    </>
                  ) : (
                    <>
                      <Check size={13} />
                      {l("Đã lưu tự động", "Saved automatically", "已自动保存")}
                    </>
                  )}
                </span>
                <button
                  className="icon-button danger"
                  onClick={() => setDeleteOpen(true)}
                  title={l("Xóa hồ sơ", "Delete Profile", "删除配置文件")}
                >
                  <Trash2 size={16} />
                </button>
              </div>
            </div>

            {browser.message && (
              <div className="profile-browser-message">
                <BrowserMessage browser={browser} />
              </div>
            )}

            <div className="editor-columns">
              <div className="editor-col">
            <section className="form-section" data-section="general">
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
                  {captionMode === "translate" && (
                    <label className="translate-prompt-field">
                      <span>
                        {l(
                          "Prompt dịch",
                          "Translation prompt",
                          "翻译提示词",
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
                  {captionMode === "generate" && (
                    <label className="translate-prompt-field">
                      <span>{l("Prompt tạo mô tả", "Caption prompt", "文案提示词")}</span>
                      <textarea
                        rows={4}
                        value={profile.caption_options?.ai_generate_prompt || ""}
                        placeholder={l(
                          "Viết một mô tả ngắn, vui, kèm 3 hashtag về chủ đề giải trí.",
                          "Write a short, fun caption with 3 hashtags about entertainment.",
                          "写一条简短有趣的文案，带 3 个娱乐话题标签。",
                        )}
                        onChange={(event) => setCaptionOption({ ai_generate_prompt: event.target.value })}
                      />
                    </label>
                  )}
                  {captionMode === "generate" && (
                    <CaptionPromptTest prompt={profile.caption_options?.ai_generate_prompt || ""} />
                  )}
                </div>
              </div>
            </section>

              </div>
              <div className="editor-col">
            {(groups[profile.id] || "normal") === "douyin" && (
              <section className="form-section" data-section="sources">
                <div className="form-section-title">
                  <div className="profile-section-heading">
                    <span>
                      <RadioTower size={18} />
                    </span>
                    <div>
                      <h3>
                        {l("Nguồn theo dõi", "Tracking sources", "跟踪来源")}
                        <small className="source-count mono">
                          {sources.filter((source) => source.enabled !== false).length}/{sources.length}
                        </small>
                      </h3>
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
                    <button
                      className="small-button"
                      onClick={() => setSourcesCollapsed(!sourcesCollapsed)}
                      aria-expanded={!sourcesCollapsed}
                      title={sourcesCollapsed ? l("Mở rộng danh sách nguồn", "Expand the source list", "展开来源列表") : l("Thu gọn danh sách nguồn", "Collapse the source list", "收起来源列表")}
                    >
                      {sourcesCollapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
                      {sourcesCollapsed ? l("Mở rộng", "Expand", "展开") : l("Thu gọn", "Collapse", "收起")}
                    </button>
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
                {!sourcesCollapsed && (
                  <>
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
                  </>
                )}
              </section>
            )}

            <section className="form-section" data-section="platforms">
              <div className="form-section-title">
                <div className="profile-section-heading">
                  <span>
                    <Share2 size={18} />
                  </span>
                  <div>
                    <h3>{l("Nền tảng đăng", "Publishing platforms", "发布平台")}</h3>
                  </div>
                </div>
                <PublishHoursField
                  hours={profile.publish_hours || ["17:00"]}
                  onChange={(hours) => update({ publish_hours: hours })}
                />
              </div>
              <table className="plat-table">
                <thead>
                  <tr>
                    <th>{l("Nền tảng", "Platform", "平台")}</th>
                    <th className="plat-c-on">{l("Bật", "On", "启用")}</th>
                    <th title={l("0 = không giới hạn", "0 = no limit", "0 = 不限制")}>
                      {l("Tối đa/ngày", "Max/day", "每日上限")}
                    </th>
                    <th title={l("Khoảng cách tối thiểu giữa hai lần đăng", "Minimum gap between two posts", "两次发布的最小间隔")}>{l("Cách nhau", "Gap", "间隔")}</th>
                    <th>{l("Đăng nhập", "Sign-in", "登录")}</th>
                  </tr>
                </thead>
                <tbody>
                  {platforms.map(([key, label]) => {
                    const enabled = profile[key]?.enabled === true;
                    const minGap = key === "tiktok" ? 1 : 0;
                    return (
                      <Fragment key={key}>
                        <tr className={enabled ? "on" : "off"}>
                          <td className="plat-name">
                            <PlatformLogo platform={key} size={15} />
                            {label}
                          </td>
                          <td className="plat-c-on">
                            <label className="plat-switch" title={enabled ? l("Đang bật", "On", "已启用") : l("Đang tắt", "Off", "已关闭")}>
                              <input
                                type="checkbox"
                                checked={enabled}
                                onChange={(event) => updatePlatform(key, "enabled", event.target.checked)}
                                aria-label={`${label}: ${l("Bật", "On", "启用")}`}
                              />
                              <i aria-hidden="true" />
                            </label>
                          </td>
                          <td>
                            <span className="plat-num">
                              <input
                                type="number"
                                min={0}
                                max={200}
                                value={profile[key]?.daily_limit ?? 0}
                                onChange={(event) => updatePlatform(key, "daily_limit", Math.max(0, Number(event.target.value) || 0))}
                              />
                              <em>{l("video", "videos", "个")}</em>
                            </span>
                          </td>
                          <td>
                            <span className="plat-num">
                              <input
                                type="number"
                                min={minGap}
                                max={1440}
                                value={profile[key]?.min_interval_minutes ?? (key === "tiktok" ? 10 : 0)}
                                onChange={(event) =>
                                  updatePlatform(key, "min_interval_minutes", Math.max(minGap, Number(event.target.value) || 0))
                                }
                              />
                              <em>{l("phút", "min", "分钟")}</em>
                            </span>
                          </td>
                          <td className="plat-status">
                            {enabled ? <PlatformSignInStatus browser={browser} profileId={profile.id} platform={key} /> : <span className="plat-dash">-</span>}
                          </td>
                        </tr>
                        {key === "tiktok" && enabled && (
                          <tr className="plat-sub">
                            <td colSpan={5}>
                              <label
                                title={l(
                                  "Bấm đăng ngay khi tệp đã tải lên, không đợi nền tảng kiểm tra bản quyền và nội dung.",
                                  "Publish as soon as the file is uploaded, without waiting for the copyright and content checks.",
                                  "文件上传完成后立即发布，不等待版权和内容检查。",
                                )}
                              >
                                <input
                                  type="checkbox"
                                  checked={Boolean(profile[key]?.skip_checks)}
                                  onChange={(event) => updatePlatform(key, "skip_checks", event.target.checked)}
                                />
                                {l("Đăng luôn, không đợi kiểm tra", "Publish without waiting for checks", "不等检查直接发布")}
                              </label>
                            </td>
                          </tr>
                        )}
                        {key === "youtube" && enabled && (
                          <tr className="plat-sub">
                            <td colSpan={5}>
                              <span className="plat-sub-label">{l("Chất lượng video", "Video quality", "视频质量")}</span>
                              <label>
                                Preset
                                <select
                                  value={profile.youtube?.preset || "slow"}
                                  onChange={(event) => updatePlatform("youtube", "preset", event.target.value)}
                                >
                                  {["veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"].map((preset) => (
                                    <option key={preset}>{preset}</option>
                                  ))}
                                </select>
                              </label>
                              <label>
                                CRF
                                <input
                                  type="number"
                                  min={0}
                                  max={51}
                                  value={profile.youtube?.crf ?? 16}
                                  onChange={(event) => updatePlatform("youtube", "crf", Number(event.target.value) || 0)}
                                />
                              </label>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </section>

              </div>
            </div>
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
                disabled={saving}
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
              <span>{l("Tên hồ sơ", "Profile name", "配置文件名称")}</span>
              <input
                autoFocus
                value={createName}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !saving) void createProfile();
                }}
                onChange={(event) => setCreateName(event.target.value)}
                placeholder={l("Tự điền nếu để trống", "Generated when left blank", "留空时自动填写")}
              />
            </label>
          </div>
        </Modal>
      )}
      {proxyOpen && profile && (
        <ProxyDialog
          profileName={profile.name}
          proxy={proxy}
          onSave={(next) => browser.saveProxy(profile.id, next)}
          onClose={() => setProxyOpen(false)}
        />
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
