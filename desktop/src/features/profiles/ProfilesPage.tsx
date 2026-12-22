import { useEffect, useRef, useState, type CSSProperties } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  FolderOpen,
  Globe,
  MoreHorizontal,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { EmptyState, Modal, PlatformMarks, SkeletonRows } from "../../shared/components/Common";
import { profilePlatforms as platforms } from "./constants";
import ProxyDialog from "../browser/components/ProxyDialog";
import { PlatformLogo } from "../../shared/components/PlatformLogo";
import { ProfileAvatar } from "../../shared/components/ProfileAvatar";
import AvatarPicker from "./AvatarPicker";
import CaptionPromptTest from "./CaptionPromptTest";
import FirstCommentCard from "./FirstCommentCard";
import {
  BrowserMessage,
  LoginCheckStatus,
  lastLoginCheckAgo,
  PlatformSignInStatus,
  ProfileBrowserPath,
  ProfileSignInActions,
} from "../browser/components/ProfileSignIn";
import { useBrowserAutomation } from "../browser/hooks/useBrowserAutomation";
import { useProfilesController } from "./hooks/useProfilesController";
import { SourceLogo } from "../../shared/components/PlatformLogo";
import {
  SOURCE_PLATFORM_NAME,
  SOURCE_PLATFORMS,
  sourceAccount,
  sourceInputValue,
  type SourcePlatform,
  type TrackingSource,
} from "./utils";
import "./profiles.css";
import "./profile-page.css";

type CaptionMode = "default" | "original" | "translate" | "generate";

function accountPlaceholder(platform: SourcePlatform) {
  switch (platform) {
    case "douyin":
      return "sec_uid / douyin.com/user/...";
    case "youtube":
      return "@kenh / youtube.com/@...";
    case "facebook":
      return "facebook.com/...";
    default:
      return "@username";
  }
}

/** How a detected channel is named in the preview: @name, or the end of a long Douyin id. */
function sourceChipLabel(source: TrackingSource) {
  const account = sourceAccount(source);
  if (source.platform === "douyin") return account.length > 14 ? `…${account.slice(-10)}` : account;
  if (source.platform === "tiktok" || source.platform === "instagram") return `@${account}`;
  return account;
}

export default function ProfilesPage({
  signInRequest = 0,
  focusRequest,
}: {
  signInRequest?: number;
  /** A profile another part of the app asked to show (the account alerts); ``seq`` repeats the same one. */
  focusRequest?: { id: string; seq: number };
}) {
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
    createName,
    setCreateName,
    deleteOpen,
    setDeleteOpen,
    bulkSources,
    setBulkSources,
    bulkPlatform,
    setBulkPlatform,
    bulkPreview,
    testingSource,
    sourceTestMessage,
    sourceTestError,
    sources,
    update,
    updatePlatform,
    save,
    createProfile,
    deleteProfile,
    selectProfile,
    updateSource,
    updateSourceAccount,
    removeSource,
    addBulkSources,
    testSource,
  } = useProfilesController();
  const addableCount = bulkPreview.filter((item) => item.source && !item.duplicate).length;
  const browser = useBrowserAutomation();
  const [proxyOpen, setProxyOpen] = useState(false);
  const [openRows, setOpenRows] = useState<string[]>([]);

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
  const [bulkText, setBulkText] = useState("");
  // Profiles have no on/off switch any more: every profile is on.
  useEffect(() => {
    if (profile && profile.enabled === false) update({ enabled: true });
  }, [profile?.id, profile?.enabled]);
  const [query, setQuery] = useState("");
  const [onlySignInNeeded, setOnlySignInNeeded] = useState(false);
  const signInChecks = Array.from(browser.readinessByKey?.values() ?? []).filter((check) => check.status === "login_required");
  const signInProfileIds = [...new Set(signInChecks.map((check) => check.profile_id))];
  const signInProfileKey = signInProfileIds.join(",");
  useEffect(() => {
    if (!focusRequest?.id) return;
    setQuery("");
    setOnlySignInNeeded(false);
    if (focusRequest.id !== selectedId) void selectProfile(focusRequest.id);
  }, [focusRequest?.seq]);
  useEffect(() => {
    if (!signInRequest) return;
    setQuery("");
    setOnlySignInNeeded(true);
  }, [signInRequest]);
  useEffect(() => {
    if (onlySignInNeeded && signInProfileIds.length && !signInProfileIds.includes(selectedId)) {
      void selectProfile(signInProfileIds[0]);
    }
  }, [onlySignInNeeded, signInProfileKey, selectedId]);
  const loginNotice = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (onlySignInNeeded) loginNotice.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, [onlySignInNeeded, profile?.id, signInRequest]);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!menuOpen) return;
    const close = (event: MouseEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [menuOpen]);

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
    { id: "default", title: l("Danh sách", "Default caption", "默认文案"), hint: "" },
    {
      id: "original",
      title: l("Giữ gốc", "Original caption", "原始文案"),
      hint: l("Dùng nguyên mô tả của video nguồn.", "Keep the source video's own caption.", "沿用源视频的文案。"),
    },
    {
      id: "translate",
      title: l("Dịch bằng AI", "AI translation", "AI 翻译"),
      hint: l(
        "AI dịch mô tả gốc theo prompt bên dưới.",
        "AI translates the original caption with the prompt below.",
        "AI 按下方提示词翻译原始文案。",
      ),
    },
    {
      id: "generate",
      title: l("Viết bằng AI", "AI-written caption", "AI 生成"),
      hint: l(
        "AI viết mô tả mới theo prompt bên dưới.",
        "AI writes a new caption from the prompt below.",
        "AI 按下方提示词撰写新文案。",
      ),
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

  const allProfiles = summaries.data?.profiles || [];
  const needle = query.trim().toLowerCase();
  const visibleProfiles = allProfiles.filter(
    (item) => (!onlySignInNeeded || signInProfileIds.includes(item.id))
      && (!needle || item.name.toLowerCase().includes(needle) || item.id.toLowerCase().includes(needle)),
  );
  const profileSignInChecks = signInChecks.filter((check) => check.profile_id === profile?.id);
  const platformLabel = (key: string) => platforms.find(([platform]) => platform === key)?.[1] || key;
  const signedInProfile = profile ? browser.profiles[profile.id] : undefined;

  return (
    <div className="rp">
      <aside className="rp-nav">
        <div className="rp-nav-top">
          <h2>{l("Hồ sơ", "Profiles", "配置文件")}</h2>
          <button
            className="rp-icon"
            onClick={() => setCreateOpen(true)}
            title={l("Hồ sơ mới", "New profile", "新建配置文件")}
            aria-label={l("Hồ sơ mới", "New profile", "新建配置文件")}
          >
            <Plus size={16} />
          </button>
        </div>
        <div className="rp-search">
          <Search size={14} aria-hidden="true" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={l("Tìm hồ sơ", "Search profiles", "搜索配置文件")}
            aria-label={l("Tìm hồ sơ", "Search profiles", "搜索配置文件")}
          />
        </div>
        {onlySignInNeeded && (
          <div className="rp-login-filter" role="status">
            <span>{l("Cần đăng nhập", "Sign-in needed", "需要登录")} · {signInProfileIds.length}</span>
            <button type="button" onClick={() => setOnlySignInNeeded(false)}>{l("Hiện tất cả", "Show all", "显示全部")}</button>
          </div>
        )}
        <div className="rp-nav-list">
          {visibleProfiles.map((item) => (
            <button
              key={item.id}
              className={`rp-nav-item ${selectedId === item.id ? "active" : ""}`}
              onClick={() => selectProfile(item.id)}
            >
              <span className={`rp-avatar ${item.avatar ? "img" : ""}`}>
                {item.avatar ? <img src={item.avatar} alt="" /> : (item.name || item.id).slice(0, 1).toUpperCase()}
              </span>
              <span className="rp-nav-copy">
                <strong>{item.name}</strong>
                <small>{l("Mã", "ID", "编号")}: {item.id}</small>
                {signInChecks.some((check) => check.profile_id === item.id) && (
                  <small className="rp-login-label">
                    {l("Cần đăng nhập", "Sign-in needed", "需要登录")}: {signInChecks.filter((check) => check.profile_id === item.id).map((check) => platformLabel(check.platform)).join(", ")}
                  </small>
                )}
              </span>
              <PlatformMarks platforms={item.platforms} onlyEnabled />
            </button>
          ))}
          {visibleProfiles.length === 0 && (
            <p className="rp-nav-empty">
              {onlySignInNeeded && !signInProfileIds.length
                ? l("Không còn hồ sơ nào cần đăng nhập lại.", "No profiles need to sign in again.", "没有需要重新登录的配置文件。")
                : l("Không tìm thấy hồ sơ.", "No matching profiles.", "没有匹配的配置文件。")}
            </p>
          )}
        </div>
      </aside>

      <main className="rp-main">
        {!profile ? (
          <SkeletonRows count={7} />
        ) : (
          <div className="rp-page">
            {profileSignInChecks.length > 0 && (
              <div className="rp-login-notice" role="status" ref={loginNotice}>
                <AlertTriangle size={16} aria-hidden="true" />
                <div>
                  <strong>{l("Cần đăng nhập lại", "Sign in again", "需要重新登录")}: {profileSignInChecks.map((check) => platformLabel(check.platform)).join(", ")}</strong>
                  {profileSignInChecks.map((check) => <p key={check.platform}>{platformLabel(check.platform)}: {check.message || l("Phiên đăng nhập đã hết hạn.", "Your sign-in session has expired.", "登录会话已过期。")}</p>)}
                  <p>{l("Bấm “Đăng nhập” bên dưới để mở trình duyệt của hồ sơ này.", "Use “Sign in” below to open this profile’s browser.", "点击下方“登录”打开此配置文件的浏览器。")}</p>
                </div>
              </div>
            )}
            <header className="rp-hero">
              <div className="rp-header">
                <AvatarPicker id={profile.id} avatar={profile.avatar} onChange={(avatar) => update({ avatar })} />
                <div className="rp-header-copy">
                  <div className="rp-title-line">
                  <input
                    className="rp-name"
                    // Only as wide as the name itself (a little extra to type into), never the full row.
                    style={{ width: `${Math.min(30, Math.max(6, [...profile.name].length + 3))}ch` }}
                    value={profile.name}
                    aria-label={l("Tên hồ sơ", "Profile name", "配置文件名称")}
                    onChange={(event) => update({ name: event.target.value })}
                  />
                    <span className="rp-profile-id" title={l("Mã hồ sơ", "Profile ID", "配置文件编号")}>
                      {l("Mã", "ID", "编号")}: {profile.id}
                    </span>
                  </div>
                  <p>
                    {signedInProfile
                      ? `${l("Kiểm tra đăng nhập gần nhất", "Last sign-in check", "上次登录检查")}: ${
                          lastLoginCheckAgo(browser, profile) || l("chưa kiểm tra", "never", "尚未检查")
                        }`
                      : ""}
                  </p>
                </div>
                {signedInProfile && <ProfileSignInActions browser={browser} editorProfile={profile} />}
                <div className="rp-menu" ref={menuRef}>
                  <button
                    className="rp-icon"
                    onClick={() => setMenuOpen(!menuOpen)}
                    aria-haspopup="menu"
                    aria-expanded={menuOpen}
                    title={l("Thêm", "More options", "更多选项")}
                    aria-label={l("Thêm", "More options", "更多选项")}
                  >
                    <MoreHorizontal size={16} />
                  </button>
                  {menuOpen && (
                    <div className="rp-menu-pop" role="menu">
                      <button
                        role="menuitem"
                        onClick={() => {
                          setMenuOpen(false);
                          setDeleteOpen(true);
                        }}
                      >
                        <Trash2 size={14} />
                        {l("Xóa hồ sơ", "Delete Profile", "删除配置文件")}
                      </button>
                    </div>
                  )}
                </div>
              </div>
              {signedInProfile && <LoginCheckStatus key={profile.id} browser={browser} profile={profile} />}
              <div className="rp-toolbar">
                {signedInProfile && (
                  <>
                    <button
                      type="button"
                      className={`rp-button ${proxy?.enabled ? "on" : ""}`}
                      onClick={() => setProxyOpen(true)}
                      title={proxy?.enabled ? proxy.server : l("Chưa dùng proxy", "No proxy", "未使用代理")}
                    >
                      <Globe size={14} />
                      Proxy
                      {proxy?.enabled && <i aria-hidden="true" />}
                    </button>
                  </>
                )}
              </div>
              {signedInProfile && <ProfileBrowserPath key={profile.id} browser={browser} editorProfile={profile} />}
            </header>

            {messageError && !saving && (
              <div className="rp-alert" role="alert">
                <AlertTriangle size={15} />
                <span>{message}</span>
                <button onClick={() => void save()}>{l("Thử lại", "Retry", "重试")}</button>
              </div>
            )}
            {browser.message && browser.messageError && (
              <div className="rp-alert">
                <BrowserMessage browser={browser} />
              </div>
            )}

            <section className="rp-card">
              <div className="rp-card-head">
                <div>
                  <h3>{l("Nền tảng đăng", "Publishing platforms", "发布平台")}</h3>
                </div>
              </div>
              <div className="rp-rows">
                {platforms.map(([key, label]) => {
                  const enabled = profile[key]?.enabled === true;
                  const minGap = key === "tiktok" ? 1 : 0;
                  const dailyLimit = profile[key]?.daily_limit ?? 0;
                  const gap = profile[key]?.min_interval_minutes ?? (key === "tiktok" ? 10 : 0);
                  const check = browser.readinessByKey?.get(`${profile.id}:${key}`);
                  const hasOptions = sources.length > 0 || ["tiktok", "youtube", "x"].includes(key);
                  return (
                    <div key={key} className={`rp-row ${enabled ? "on" : ""}`} data-platform={key}>
                      <div className="rp-row-main">
                        <span className="rp-logo">
                          <PlatformLogo platform={key} size={18} />
                        </span>
                        <div className="rp-row-text">
                          <strong>{label}</strong>
                          <p>{enabled ? l("Bật", "On", "已开启") : l("Tắt", "Off", "已关闭")}</p>
                        </div>
                        {enabled && hasOptions && (
                          <button
                            type="button"
                            className="rp-more"
                            aria-expanded={openRows.includes(key)}
                            onClick={() =>
                              setOpenRows(
                                openRows.includes(key) ? openRows.filter((k) => k !== key) : [...openRows, key],
                              )
                            }
                          >
                            {l("Tùy chọn", "Options", "选项")}
                            <ChevronDown size={14} aria-hidden="true" />
                          </button>
                        )}
                        {check && <PlatformSignInStatus browser={browser} profileId={profile.id} platform={key} />}
                        <label
                          className="rp-switch"
                          title={enabled ? l("Đang bật", "On", "已启用") : l("Đang tắt", "Off", "已关闭")}
                        >
                          <input
                            type="checkbox"
                            checked={enabled}
                            onChange={(event) => updatePlatform(key, "enabled", event.target.checked)}
                            aria-label={`${label}: ${l("Bật", "On", "启用")}`}
                          />
                          <i aria-hidden="true" />
                        </label>
                      </div>
                      {enabled && hasOptions && openRows.includes(key) && (
                        <div className="rp-fields">
                          {sources.length > 0 && <>
                          <label>
                            <span>{l("Tối đa mỗi ngày", "Max per day", "每日上限")}</span>
                            <input
                              type="number"
                              min={0}
                              max={200}
                              value={dailyLimit === 0 ? "" : dailyLimit}
                              placeholder={l("Không giới hạn", "No limit", "不限制")}
                              onChange={(event) =>
                                updatePlatform(key, "daily_limit", Math.max(0, Number(event.target.value) || 0))
                              }
                            />
                            <small className="rp-hint">
                              {l(
                                "Quá số này, video còn lại được dời sang ngày hôm sau. Để trống là không giới hạn.",
                                "Past this number the rest move to the next day. Empty means no limit.",
                                "超过后其余视频顺延到次日。留空表示不限制。",
                              )}
                            </small>
                          </label>
                          <label
                            title={l(
                              "Khoảng cách tối thiểu giữa hai lần đăng",
                              "Minimum gap between two posts",
                              "两次发布的最小间隔",
                            )}
                          >
                            <span>{l("Giãn cách (phút)", "Gap (minutes)", "间隔（分钟）")}</span>
                            <input
                              type="number"
                              min={minGap}
                              max={1440}
                              value={gap === 0 ? "" : gap}
                              placeholder="0"
                              onChange={(event) =>
                                updatePlatform(
                                  key,
                                  "min_interval_minutes",
                                  Math.max(minGap, Number(event.target.value) || 0),
                                )
                              }
                            />
                            <small className="rp-hint">
                              {l(
                                "Hai video cách nhau ít nhất bấy nhiêu phút, để tài khoản không đăng dồn dập.",
                                "Posts are at least this many minutes apart, so the account does not post in bursts.",
                                "两条视频至少间隔这么多分钟，避免账号连续密集发布。",
                              )}
                            </small>
                          </label>
                          </>}
                          {key === "x" && (
                            <label
                              title={l(
                                "Tài khoản thường đăng được video tối đa 140 giây; Premium dài hơn. Video quá dài sẽ bị bỏ qua.",
                                "A free account can post videos up to 140 seconds; Premium allows longer. Longer videos are skipped.",
                                "免费账号最长可发 140 秒视频，Premium 更长。超长视频将被跳过。",
                              )}
                            >
                              <span>{l("Video dài tối đa (giây)", "Longest video (seconds)", "视频最长（秒）")}</span>
                              <input
                                type="number"
                                min={1}
                                max={14400}
                                value={profile.x?.max_video_seconds ?? 140}
                                onChange={(event) =>
                                  updatePlatform(
                                    "x",
                                    "max_video_seconds",
                                    Math.max(1, Number(event.target.value) || 140),
                                  )
                                }
                              />
                              <small className="rp-hint">
                                {l(
                                  "Tài khoản thường đăng được tối đa 140 giây. Video dài hơn sẽ bị bỏ qua.",
                                  "Free accounts post up to 140 s. Longer videos are skipped.",
                                  "免费账号最长 140 秒，更长的视频会被跳过。",
                                )}
                              </small>
                            </label>
                          )}
                          {key === "youtube" && (
                            <>
                              <label>
                                <span>{l("Video ngang trên YouTube", "Landscape videos on YouTube", "YouTube 横屏视频")}</span>
                                <select
                                  value={profile.youtube?.video_type || "shorts"}
                                  onChange={(event) => updatePlatform("youtube", "video_type", event.target.value)}
                                >
                                  <option value="shorts">{l("Chuyển thành Shorts", "Turn into Shorts", "转为 Shorts")}</option>
                                  <option value="regular">
                                    {l("Giữ video ngang", "Keep landscape", "保持横屏")}
                                  </option>
                                </select>
                                <small className="rp-hint">
                                  {profile.youtube?.video_type === "regular"
                                    ? l(
                                        "Video ngang giữ nguyên khung hình. Video dọc tới 3 phút luôn là Shorts.",
                                        "Landscape videos keep their shape. Upright videos up to 3 minutes are always Shorts.",
                                        "横屏视频保持原画面。3 分钟以内的竖屏视频始终为 Shorts。",
                                      )
                                    : l(
                                        "Video ngang tới 3 phút được chuyển sang khổ dọc 9:16. Video dọc tới 3 phút luôn là Shorts.",
                                        "Landscape videos up to 3 minutes are converted to vertical 9:16. Upright ones that short are always Shorts.",
                                        "3 分钟以内的横屏视频会转换为竖屏 9:16，同样长度的竖屏视频始终为 Shorts。",
                                      )}
                                </small>
                              </label>
                              {profile.youtube?.video_type !== "regular" && (
                                <>
                                  <label>
                                    <span>{l("Tốc độ nén", "Encoding speed", "编码速度")}</span>
                                    <select
                                      value={profile.youtube?.preset || "veryfast"}
                                      onChange={(event) => updatePlatform("youtube", "preset", event.target.value)}
                                    >
                                      {["veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"].map(
                                        (preset) => (
                                          <option key={preset}>{preset}</option>
                                        ),
                                      )}
                                    </select>
                                    <small className="rp-hint">
                                      {l(
                                        "Video được chuyển sang khổ dọc 9:16 (1080×1920, nền mờ) trước khi đăng Shorts. Chậm hơn thì đẹp hơn nhưng lâu hơn và tệp nặng hơn; YouTube vẫn nén lại nên chọn nhanh là đủ.",
                                        "Videos are converted to vertical 9:16 (1080×1920, blurred background) for Shorts. Slower looks a bit nicer but takes longer and makes a bigger file; YouTube re-encodes anyway, so fast is enough.",
                                        "视频会先转为竖屏 9:16（1080×1920，模糊背景）再发布 Shorts。越慢文件越小、画质越好，但耗时更长。",
                                      )}
                                    </small>
                                  </label>
                                  <label
                                    title={l(
                                      "Càng thấp càng nét, tệp càng nặng",
                                      "Lower is sharper and larger",
                                      "越低越清晰，文件越大",
                                    )}
                                  >
                                    <span>CRF</span>
                                    <input
                                      type="number"
                                      min={0}
                                      max={51}
                                      value={profile.youtube?.crf ?? 21}
                                      onChange={(event) =>
                                        updatePlatform("youtube", "crf", Number(event.target.value) || 0)
                                      }
                                    />
                                    <small className="rp-hint">
                                      {l(
                                        "Độ nét khi chuyển 9:16: số càng thấp càng nét nhưng tệp càng nặng. 18–23 là hợp lý.",
                                        "Quality of the 9:16 conversion: lower is sharper but bigger. 18–23 is sensible.",
                                        "转 9:16 的画质：数值越低越清晰，文件越大。建议 18–23。",
                                      )}
                                    </small>
                                  </label>
                                </>
                              )}
                            </>
                          )}
                          {key === "tiktok" && (
                            <label
                              className="rp-check"
                              title={l(
                                "Bấm đăng ngay khi tải xong, không đợi TikTok kiểm tra bản quyền và nội dung.",
                                "Post as soon as the upload finishes, without waiting for the copyright and content checks.",
                                "上传完成后立即发布，不等待版权和内容检查。",
                              )}
                            >
                              <input
                                type="checkbox"
                                checked={Boolean(profile[key]?.skip_checks)}
                                onChange={(event) => updatePlatform(key, "skip_checks", event.target.checked)}
                              />
                              {l("Không chờ kiểm tra bản quyền", "Skip copyright checks", "跳过版权检查")}
                              <small className="rp-hint">
                                {l(
                                  "Bấm đăng ngay khi tải xong, không đợi TikTok kiểm tra. Nhanh hơn nhưng nếu vi phạm thì biết muộn.",
                                  "Post right after upload without waiting for TikTok's checks. Faster, but problems show up later.",
                                  "上传完成后立即发布，不等 TikTok 检查。更快，但问题会更晚发现。",
                                )}
                              </small>
                            </label>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>

            {sources.length > 0 && (
              <section className="rp-card">
                <div className="rp-card-head">
                  <div>
                    <h3>{l("Mô tả bài đăng", "Post caption", "发布文案")}</h3>
                  </div>
                </div>
                <div className="rp-body">
                  <div
                    className="rp-segment"
                    style={
                      {
                        "--n": captionModes.length,
                        "--i": Math.max(
                          0,
                          captionModes.findIndex((mode) => mode.id === captionMode),
                        ),
                      } as CSSProperties
                    }
                    role="radiogroup"
                    aria-label={l("Nguồn mô tả", "Caption source", "文案来源")}
                  >
                    {captionModes.map((mode) => (
                      <button
                        key={mode.id}
                        type="button"
                        role="radio"
                        aria-checked={captionMode === mode.id}
                        className={captionMode === mode.id ? "on" : ""}
                        onClick={() => setCaptionMode(mode.id)}
                      >
                        {mode.title}
                      </button>
                    ))}
                  </div>
                  {captionMode !== "default" && (
                    <p className="rp-note">{captionModes.find((mode) => mode.id === captionMode)?.hint}</p>
                  )}
                  {captionMode === "default" && (
                    <label className="rp-field">
                      <span>
                        {l("Danh sách mô tả", "Caption list", "文案列表")}
                        <em>
                          {currentCaptions.length}{" "}
                          {l("mô tả · đăng lần lượt, xoay vòng", "captions · used in turn", "条文案 · 轮流使用")}
                        </em>
                        {currentCaptions.length > 0 && (
                          <button type="button" className="rp-link" onClick={handleClearAllCaptions}>
                            {l("Xóa hết", "Clear all", "清空")}
                          </button>
                        )}
                      </span>
                      <textarea
                        rows={6}
                        value={bulkText}
                        onChange={(e) => handleBulkTextChange(e.target.value)}
                        placeholder={l(
                          "Mỗi dòng một mô tả. Dán nhiều dòng cùng lúc cũng được.",
                          "One caption per line. Pasting many at once works.",
                          "每行一条文案，可一次粘贴多行。",
                        )}
                      />
                    </label>
                  )}
                  {captionMode === "translate" && (
                    <label className="rp-field">
                      <span>{l("Prompt dịch", "Translation prompt", "翻译提示词")}</span>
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
                    <>
                      <label className="rp-field">
                        <span>{l("Prompt viết mô tả", "Caption prompt", "文案提示词")}</span>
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
                      <CaptionPromptTest prompt={profile.caption_options?.ai_generate_prompt || ""} />
                    </>
                  )}
                </div>
              </section>
            )}

            <FirstCommentCard profile={profile} update={update} l={l} />

            <section className="rp-card">
              <div className="rp-card-head">
                <div>
                  <h3>
                    {l("Nguồn theo dõi", "Tracking sources", "跟踪来源")}
                    {sources.length > 0 && <em className="rp-count">{sources.length}</em>}
                  </h3>
                  <p>
                    {l(
                      "Kênh mà Relay canh video mới để tự tải về và đăng lại.",
                      "Channels Relay watches for new videos to download and repost.",
                      "Relay 监控新视频并自动下载、转发的频道。",
                    )}
                  </p>
                </div>
                {sources.length > 0 && (
                  <button
                    className="rp-button"
                    onClick={() => setSourcesCollapsed(!sourcesCollapsed)}
                    aria-expanded={!sourcesCollapsed}
                  >
                    {sourcesCollapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
                    {sourcesCollapsed ? l("Mở", "Expand", "展开") : l("Thu gọn", "Collapse", "收起")}
                  </button>
                )}
              </div>
              {!sourcesCollapsed && (
                <div className="rp-body">
                  <div className="rp-add-source">
                    <div className="rp-add-row">
                      <select
                        value={bulkPlatform}
                        aria-label={l("Nền tảng của kênh", "Channel platform", "频道平台")}
                        onChange={(event) => setBulkPlatform(event.target.value as SourcePlatform | "auto")}
                      >
                        <option value="auto">{l("Tự nhận", "Auto-detect", "自动识别")}</option>
                        {SOURCE_PLATFORMS.map((platform) => (
                          <option key={platform} value={platform}>
                            {SOURCE_PLATFORM_NAME[platform]}
                          </option>
                        ))}
                      </select>
                      <textarea
                        rows={bulkSources.includes("\n") ? 3 : 1}
                        value={bulkSources}
                        onChange={(event) => setBulkSources(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" && (event.ctrlKey || !bulkSources.includes("\n")) && !event.shiftKey) {
                            event.preventDefault();
                            addBulkSources();
                          }
                        }}
                        aria-label={l("Link hoặc tên kênh", "Channel link or name", "频道链接或名称")}
                        placeholder={l(
                          "Dán link kênh hoặc @tên. Nhiều kênh: mỗi dòng một kênh (Shift+Enter xuống dòng).",
                          "Paste a channel link or @name. Several: one per line (Shift+Enter for a new line).",
                          "粘贴频道链接或 @名称。多个频道每行一个（Shift+Enter 换行）。",
                        )}
                      />
                      <button className="rp-button primary" disabled={!addableCount} onClick={addBulkSources}>
                        <Plus size={14} />
                        {addableCount > 1
                          ? l(`Thêm ${addableCount}`, `Add ${addableCount}`, `添加 ${addableCount}`)
                          : l("Thêm", "Add", "添加")}
                      </button>
                    </div>
                    {bulkPreview.length > 0 ? (
                      <div className="rp-detect" aria-live="polite">
                        {bulkPreview.map((item, index) =>
                          item.source ? (
                            <span
                              key={index}
                              className={`rp-detect-chip ${item.duplicate ? "muted" : ""}`}
                              title={item.line}
                            >
                              <SourceLogo platform={item.source.platform} size={12} />
                              {sourceChipLabel(item.source)}
                              {item.duplicate && <small>{l("đã có", "already added", "已存在")}</small>}
                            </span>
                          ) : (
                            <span key={index} className="rp-detect-chip bad" title={item.line}>
                              {l("Không nhận ra", "Not a channel", "无法识别")}: {item.line.slice(0, 40)}
                            </span>
                          ),
                        )}
                      </div>
                    ) : (
                      <div className="rp-detect">
                        <span className="rp-hint">{l("Hỗ trợ", "Supported", "支持")}</span>
                        {SOURCE_PLATFORMS.map((platform) => (
                          <span key={platform} className="rp-detect-chip plain">
                            <SourceLogo platform={platform} size={12} />
                            {SOURCE_PLATFORM_NAME[platform]}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  {sourceTestMessage && (
                    <div className={`rp-alert ${sourceTestError ? "" : "ok"}`}>{sourceTestMessage}</div>
                  )}
                  {sources.length > 0 && (
                    <div className="rp-sources">
                      {sources.map((source, index) => (
                        <div className="rp-source" key={index}>
                          <label className="rp-source-platform">
                            <SourceLogo platform={source.platform} />
                            <select
                              value={source.platform}
                              aria-label={l("Nền tảng nguồn", "Source platform", "来源平台")}
                              onChange={(event) => updateSource(index, "platform", event.target.value)}
                            >
                              {SOURCE_PLATFORMS.map((platform) => (
                                <option key={platform} value={platform}>
                                  {SOURCE_PLATFORM_NAME[platform]}
                                </option>
                              ))}
                            </select>
                          </label>
                          <input
                            placeholder={l("Tên gợi nhớ", "Display name", "备注名称")}
                            value={source.display_name || ""}
                            onChange={(event) => updateSource(index, "display_name", event.target.value)}
                          />
                          <div className="rp-source-account">
                            <input
                              className="mono"
                              placeholder={accountPlaceholder(source.platform)}
                              aria-label={l("Kênh", "Channel", "频道")}
                              value={sourceInputValue(source)}
                              onChange={(event) => updateSourceAccount(index, event.target.value)}
                            />
                            {source.platform === "youtube" && (
                              <label
                                className="rp-source-option"
                                title={l(
                                  "Bỏ chọn để lấy cả video dài, không chỉ Shorts.",
                                  "Clear to take long videos too, not only Shorts.",
                                  "取消勾选则同时获取长视频。",
                                )}
                              >
                                <input
                                  type="checkbox"
                                  checked={source.shorts_only !== false}
                                  onChange={(event) => updateSource(index, "shorts_only", event.target.checked)}
                                />
                                {l("Chỉ Shorts", "Shorts only", "仅 Shorts")}
                              </label>
                            )}
                          </div>
                          <label
                            className="rp-switch"
                            title={l("Bật/tắt nguồn này", "Turn this source on or off", "开关此来源")}
                          >
                            <input
                              type="checkbox"
                              checked={source.enabled !== false}
                              onChange={(event) => updateSource(index, "enabled", event.target.checked)}
                              aria-label={l("Bật nguồn", "Source on", "启用来源")}
                            />
                            <i aria-hidden="true" />
                          </label>
                          <button
                            className="rp-button"
                            disabled={testingSource >= 0}
                            onClick={() => void testSource(index)}
                          >
                            {testingSource === index
                              ? l("Đang thử...", "Testing...", "测试中...")
                              : l("Thử", "Test", "测试")}
                          </button>
                          <button
                            className="rp-icon danger"
                            onClick={() => removeSource(index)}
                            title={l("Xóa nguồn", "Delete source", "删除来源")}
                            aria-label={l("Xóa nguồn", "Delete source", "删除来源")}
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>

            {sources.length > 0 && (
              <section className="rp-card">
                <div className="rp-card-head">
                  <div>
                    <h3>{l("Thư mục lưu video", "Video folder", "视频保存文件夹")}</h3>
                  </div>
                </div>
                <div className="rp-body">
                  <div className="rp-inline">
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
                      className="rp-button"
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
                      <FolderOpen size={14} />
                      {l("Chọn thư mục", "Choose folder", "选择文件夹")}
                    </button>
                  </div>
                </div>
              </section>
            )}
          </div>
        )}
      </main>

      {createOpen && (
        <Modal
          className="rp-modal rp-modal-new"
          title={l("Hồ sơ mới", "New profile", "新建配置文件")}
          onClose={() => setCreateOpen(false)}
          footer={
            <>
              <button className="rp-button" onClick={() => setCreateOpen(false)}>
                {l("Hủy", "Cancel", "取消")}
              </button>
              <button className="rp-button primary" disabled={saving} onClick={() => void createProfile()}>
                {l("Tạo hồ sơ", "Create profile", "创建")}
              </button>
            </>
          }
        >
          <label className="rp-field">
            <span>{l("Tên hồ sơ", "Profile name", "配置文件名称")}</span>
            <input
              autoFocus
              value={createName}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !saving) void createProfile();
              }}
              onChange={(event) => setCreateName(event.target.value)}
              placeholder={l("Ví dụ: Kênh chính", "e.g. Main channel", "例如：主频道")}
            />
            <small className="rp-hint">
              {l(
                "Có thể để trống, Relay sẽ tự đặt tên. Đổi lại được bất cứ lúc nào.",
                "Optional. Relay names it for you, and you can rename it any time.",
                "可留空，Relay 会自动命名，之后随时可改。",
              )}
            </small>
          </label>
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
          className="rp-modal rp-delete-dialog"
          title={l("Xóa hồ sơ", "Delete profile", "删除配置文件")}
          onClose={() => setDeleteOpen(false)}
          footer={
            <>
              <button type="button" className="rp-button" onClick={() => setDeleteOpen(false)}>
                {l("Hủy", "Cancel", "取消")}
              </button>
              <button type="button" className="rp-button danger" disabled={saving} onClick={() => void deleteProfile()}>
                <Trash2 size={14} />
                {l("Xóa hồ sơ", "Delete Profile", "删除配置文件")}
              </button>
            </>
          }
        >
          <div className="rp-delete-symbol"><Trash2 size={24} strokeWidth={1.6} aria-hidden="true" /></div>
          <h3 className="rp-delete-question">{l(`Xóa hồ sơ “${profile.name}”?`, `Delete “${profile.name}”?`, `删除“${profile.name}”？`)}</h3>
          <div className="rp-delete-target">
            <ProfileAvatar id={profile.id} name={profile.name} avatar={profile.avatar} size={40} />
            <div><strong>{profile.name}</strong><span>{l("Mã hồ sơ", "Profile ID", "配置文件编号")}: {profile.id}</span></div>
          </div>
          <p className="rp-delete-description">{l("Cấu hình của hồ sơ này sẽ bị xóa khỏi Relay.", "This profile’s settings will be removed from Relay.", "此配置文件的设置将从 Relay 中删除。")}</p>
          <p className="rp-delete-history">{l("Lịch sử hàng đợi được giữ lại.", "Queue history will be kept.", "队列历史将予以保留。")}</p>
        </Modal>
      )}
    </div>
  );
}
