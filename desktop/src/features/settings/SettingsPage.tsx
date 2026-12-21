import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, ChevronRight, KeyRound, Puzzle, SlidersHorizontal, Sparkles } from "lucide-react";
import { request } from "../../shared/api/client";
import { EmptyState, SkeletonRows } from "../../shared/components/Common";
import type { AppSettings } from "../../shared/types";
import { useI18n, type Language } from "../../shared/i18n";
import IntegrationsSection from "./IntegrationsSection";
import StartupSection from "./StartupSection";
import TranslationApiSection from "./TranslationApiSection";
import "./settings.css";

export default function SettingsPage({
  theme,
  language,
  onTheme,
  onLanguage,
}: {
  theme: "system" | "light" | "dark";
  language: Language;
  onTheme(value: "system" | "light" | "dark"): void;
  onLanguage(value: Language): void;
}) {
  const { l } = useI18n();
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [section, setSection] = useState("general");
  useEffect(() => {
    void request<{ settings: AppSettings }>("/api/settings")
      .then((result) => setSettings(result.settings))
      .catch((caught) => setError(caught instanceof Error ? caught.message : String(caught)));
  }, []);
  // Changes are saved automatically shortly after the last edit; there is no Save button.
  const [edits, setEdits] = useState(0);

  function changeTheme(value: "system" | "light" | "dark") {
    setEdits((count) => count + 1);
    setSaved(false);
    onTheme(value);
  }

  function changeLanguage(value: Language) {
    setEdits((count) => count + 1);
    setSaved(false);
    onLanguage(value);
  }

  function changeSettings(next: Partial<AppSettings>) {
    setSettings((current) => (current ? { ...current, ...next } : current));
    setEdits((count) => count + 1);
    setSaved(false);
  }

  const save = useCallback(async () => {
    if (!settings) return;
    setSaving(true);
    try {
      const next = { ...settings, UI_THEME: theme, UI_LANGUAGE: language };
      const result = await request<{ settings: AppSettings }>("/api/settings", {
        method: "PUT",
        body: { settings: next },
      });
      setSettings(result.settings);
      setSaved(true);
      setError("");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSaving(false);
    }
  }, [settings, theme, language]);

  // Always run the newest save(), so a theme/language change made by the parent is included.
  const latestSave = useRef(save);
  useEffect(() => {
    latestSave.current = save;
  }, [save]);

  useEffect(() => {
    if (edits === 0) return;
    const timer = window.setTimeout(() => void latestSave.current(), 500);
    return () => window.clearTimeout(timer);
  }, [edits]);

  if (!settings && !error) return <SkeletonRows count={8} />;
  if (!settings) return <EmptyState error message={error} />;
  const sections = [
    {
      key: "general",
      icon: SlidersHorizontal,
      label: l("Chung", "General", "常规"),
      title: l("Thiết lập chung", "General settings", "常规设置"),
    },
    {
      key: "signin",
      icon: KeyRound,
      label: l("Đăng nhập", "Sign-in", "登录"),
      title: l("Đăng nhập tài khoản", "Account sign-in", "账户登录"),
    },
    {
      key: "ai",
      icon: Sparkles,
      label: l("API AI", "AI API", "AI API"),
      title: l("Kết nối AI", "AI connection", "AI 连接"),
    },
    {
      key: "integrations",
      icon: Puzzle,
      label: l("Tích hợp", "Integrations", "集成"),
      title: l("Ứng dụng tích hợp", "Connected apps", "集成应用"),
    },
  ];
  const currentSection = sections.find((item) => item.key === section)!;
  return (
    <div className="settings-page">
      <aside className="settings-nav">
        <div className="settings-nav-heading">
          <h1>{l("Cài đặt", "Settings", "设置")}</h1>
        </div>
        <nav
          role="tablist"
          aria-label={l("Danh mục cài đặt", "Settings categories", "设置分类")}
          aria-orientation="vertical"
        >
          {sections.map(({ key, icon: Icon, label }) => (
            <button
              type="button"
              key={key}
              id={`settings-tab-${key}`}
              role="tab"
              aria-selected={section === key}
              aria-controls={`settings-panel-${key}`}
              onClick={() => setSection(key)}
            >
              <Icon size={17} aria-hidden="true" />
              <span>{label}</span>
              <ChevronRight size={14} className="settings-nav-arrow" aria-hidden="true" />
            </button>
          ))}
        </nav>
      </aside>
      <div className="settings-body">
        <header className="settings-heading">
          <h2>{currentSection.title}</h2>
        </header>
        <div
          id="settings-panel-general"
          role="tabpanel"
          aria-labelledby="settings-tab-general"
          hidden={section !== "general"}
        >
          <section className="form-section">
            <h3>{l("Giao diện", "Appearance", "界面")}</h3>
            <div className="settings-row">
              <div>
                <strong>{l("Chủ đề", "Theme", "主题")}</strong>
              </div>
              <div className="segmented">
                <button className={theme === "system" ? "selected" : ""} onClick={() => changeTheme("system")}>
                  {l("Hệ thống", "System", "系统")}
                </button>
                <button className={theme === "light" ? "selected" : ""} onClick={() => changeTheme("light")}>
                  {l("Sáng", "Light", "浅色")}
                </button>
                <button className={theme === "dark" ? "selected" : ""} onClick={() => changeTheme("dark")}>
                  {l("Tối", "Dark", "深色")}
                </button>
              </div>
            </div>
            <div className="settings-row">
              <div>
                <strong>{l("Ngôn ngữ", "Language", "语言")}</strong>
              </div>
              <div className="segmented">
                <button className={language === "vi" ? "selected" : ""} onClick={() => changeLanguage("vi")}>
                  Tiếng Việt
                </button>
                <button className={language === "en" ? "selected" : ""} onClick={() => changeLanguage("en")}>
                  English
                </button>
                <button className={language === "zh" ? "selected" : ""} onClick={() => changeLanguage("zh")}>
                  中文简体
                </button>
                <button className={language === "zh-TW" ? "selected" : ""} onClick={() => changeLanguage("zh-TW")}>
                  中文繁體
                </button>
              </div>
            </div>
          </section>
          <StartupSection>
            <div className="settings-row">
              <div>
                <strong>{l("Cửa sổ trình duyệt", "Browser windows", "浏览器窗口")}</strong>
              </div>
              <div
                className="segmented"
                role="group"
                aria-label={l("Cửa sổ trình duyệt", "Browser windows", "浏览器窗口")}
              >
                <button
                  type="button"
                  aria-pressed={settings.BROWSER_HEADLESS !== false}
                  className={settings.BROWSER_HEADLESS !== false ? "selected" : ""}
                  onClick={() => changeSettings({ BROWSER_HEADLESS: true })}
                >
                  {l("Ẩn cửa sổ", "Hide windows", "隐藏窗口")}
                </button>
                <button
                  type="button"
                  aria-pressed={settings.BROWSER_HEADLESS === false}
                  className={settings.BROWSER_HEADLESS === false ? "selected" : ""}
                  onClick={() => changeSettings({ BROWSER_HEADLESS: false })}
                >
                  {l("Hiện cửa sổ", "Show windows", "显示窗口")}
                </button>
              </div>
            </div>
          </StartupSection>
        </div>
        <div
          id="settings-panel-signin"
          role="tabpanel"
          aria-labelledby="settings-tab-signin"
          hidden={section !== "signin"}
        >
          <section className="form-section">
            <h3>{l("Kiểm tra đăng nhập định kỳ", "Scheduled sign-in checks", "定期登录检查")}</h3>
            <div className="settings-row">
              <div>
                <strong>{l("Tự động kiểm tra đăng nhập", "Automatic sign-in checks", "自动检查登录")}</strong>
                <span>
                  {l(
                    "Kiểm tra ngầm các nền tảng đang bật và báo khi cần đăng nhập lại. Bỏ qua hồ sơ đang đăng bài.",
                    "Check enabled platforms in the background and flag expired sessions. Profiles currently publishing are skipped.",
                    "在后台检查已启用的平台，登录过期时提醒。跳过正在发布的配置文件。",
                  )}
                </span>
              </div>
              <div
                className="segmented"
                role="group"
                aria-label={l("Tự động kiểm tra đăng nhập", "Automatic sign-in checks", "自动检查登录")}
              >
                <button
                  type="button"
                  aria-pressed={settings.LOGIN_CHECK_ENABLED !== false}
                  className={settings.LOGIN_CHECK_ENABLED !== false ? "selected" : ""}
                  onClick={() => changeSettings({ LOGIN_CHECK_ENABLED: true })}
                >
                  {l("Bật", "On", "开启")}
                </button>
                <button
                  type="button"
                  aria-pressed={settings.LOGIN_CHECK_ENABLED === false}
                  className={settings.LOGIN_CHECK_ENABLED === false ? "selected" : ""}
                  onClick={() => changeSettings({ LOGIN_CHECK_ENABLED: false })}
                >
                  {l("Tắt", "Off", "关闭")}
                </button>
              </div>
            </div>
            <div className="settings-row">
              <div>
                <strong>{l("Chu kỳ kiểm tra", "Check interval", "检查周期")}</strong>
                <span>
                  {l(
                    "Chỉ chạy khi máy bật và Relay đang hoạt động.",
                    "Runs while your computer is on and Relay is running.",
                    "仅在电脑开机且 Relay 运行时执行。",
                  )}
                </span>
              </div>
              <select
                className="settings-interval"
                aria-label={l("Chu kỳ kiểm tra đăng nhập", "Sign-in check interval", "登录检查周期")}
                disabled={settings.LOGIN_CHECK_ENABLED === false}
                value={settings.LOGIN_CHECK_INTERVAL_MINUTES ?? 30}
                onChange={(event) => changeSettings({ LOGIN_CHECK_INTERVAL_MINUTES: Number(event.target.value) })}
              >
                {[...new Set([5, 10, 15, 30, 60, 120, 360, 720, 1440, settings.LOGIN_CHECK_INTERVAL_MINUTES ?? 30])]
                  .sort((a, b) => a - b)
                  .map((minutes) => (
                    <option key={minutes} value={minutes}>
                      {minutes < 60
                        ? `${minutes} ${l("phút", "minutes", "分钟")}`
                        : `${minutes / 60} ${l("giờ", "hours", "小时")}`}
                    </option>
                  ))}
              </select>
            </div>
            <p className="settings-login-note">
              {l(
                "Tắt quét định kỳ không ảnh hưởng đến kiểm tra thủ công hoặc kiểm tra trước khi đăng.",
                "Turning this off does not affect manual checks or checks before publishing.",
                "关闭定期检查不会影响手动检查或发布前的检查。",
              )}
            </p>
          </section>
        </div>
        <div id="settings-panel-ai" role="tabpanel" aria-labelledby="settings-tab-ai" hidden={section !== "ai"}>
          <TranslationApiSection />
        </div>
        <div
          id="settings-panel-integrations"
          role="tabpanel"
          aria-labelledby="settings-tab-integrations"
          hidden={section !== "integrations"}
        >
          <IntegrationsSection />
        </div>
        <div className="settings-actions" role="status" aria-live="polite">
          {!error && !saving && !saved && ["general", "signin"].includes(section) && (
            <span>{l("Các thay đổi được tự động lưu.", "Changes are saved automatically.", "更改会自动保存。")}</span>
          )}
          {error && <span className="danger-text">{error}</span>}
          {saving && <span>{l("Đang lưu...", "Saving...", "正在保存...")}</span>}
          {!saving && saved && (
            <span className="success-text">
              <CheckCircle2 size={14} aria-hidden="true" />
              {l("Đã lưu cài đặt", "Settings saved", "设置已保存")}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
