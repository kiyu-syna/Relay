import { useEffect, useState } from "react";
import { useI18n } from "../../shared/i18n";

export default function StartupSection() {
  const { l } = useI18n();
  // undefined: still asking; null: this build cannot start with Windows.
  const [enabled, setEnabled] = useState<boolean | null | undefined>(undefined);
  const [error, setError] = useState("");

  const report = (reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason));

  useEffect(() => {
    void window.dyna?.getAutostart?.().then(setEnabled).catch(report);
  }, []);

  if (!window.dyna?.getAutostart) return null;

  function change(next: boolean) {
    setError("");
    void window.dyna!.setAutostart!(next)
      .then(() => setEnabled(next))
      .catch(report);
  }

  const unavailable = typeof enabled !== "boolean";
  return (
    <section className="form-section">
      <h3>{l("Hệ thống", "System", "系统")}</h3>
      <div className="settings-row">
        <div>
          <strong>{l("Khởi động cùng Windows", "Start with Windows", "开机自启")}</strong>
          <span>
            {l(
              "Relay tự chạy khi đăng nhập Windows và nằm dưới khay hệ thống.",
              "Relay starts when you sign in to Windows and stays in the system tray.",
              "登录 Windows 时自动启动 Relay，并停留在系统托盘。",
            )}
          </span>
          {enabled === null && <span>{l("Chỉ có ở bản cài đặt.", "Only in the installed app.", "仅安装版支持。")}</span>}
          {error && <span className="danger-text">{error}</span>}
        </div>
        <div className="segmented">
          <button className={enabled === true ? "selected" : ""} disabled={unavailable} onClick={() => change(true)}>
            {l("Bật", "On", "开启")}
          </button>
          <button className={enabled === false ? "selected" : ""} disabled={unavailable} onClick={() => change(false)}>
            {l("Tắt", "Off", "关闭")}
          </button>
        </div>
      </div>
    </section>
  );
}
