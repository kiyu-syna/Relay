import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client";
import { EmptyState, SkeletonRows } from "../../shared/components/Common";
import type { AppSettings } from "../../shared/types";
import { useI18n, type Language } from "../../shared/i18n";
import AccountSection from "../account/AccountSection";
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
  return (
    <div className="settings-page">
      <section className="form-section">
        <h3>{l("Giao diện", "Appearance", "界面")}</h3>
        <div className="settings-row">
          <div>
            <strong>{l("Chủ đề", "Theme", "主题")}</strong>
            <span>{l("Màu sắc giao diện ứng dụng", "Application color theme", "应用界面配色")}</span>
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
            <span>{l("Ngôn ngữ hiển thị mặc định", "Default display language", "默认显示语言")}</span>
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
      <TranslationApiSection />
      <StartupSection />
      <IntegrationsSection />
      <AccountSection />
      <div className="settings-actions">
        {error && <span className="danger-text">{error}</span>}
        {saving && <span>{l("Đang lưu...", "Saving...", "正在保存...")}</span>}
        {!saving && saved && (
          <span className="success-text">{l("Đã lưu cài đặt", "Settings saved", "设置已保存")}</span>
        )}
      </div>
    </div>
  );
}
