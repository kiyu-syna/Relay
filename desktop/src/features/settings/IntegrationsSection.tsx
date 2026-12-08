import { useEffect, useState } from "react";
import { refreshDynaCut, setDynaCutEnabled, useDynaCut } from "../../shared/integrations/dynaCut";
import { useI18n } from "../../shared/i18n";
import InstallDynaCut from "../../shared/integrations/InstallDynaCut";

export default function IntegrationsSection() {
  const { l } = useI18n();
  const dynaCut = useDynaCut();
  const [error, setError] = useState("");

  const report = (reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason));

  // Picks up a DynaCut installed since the window opened.
  useEffect(() => {
    void refreshDynaCut().catch(report);
  }, []);

  function change(enabled: boolean) {
    setError("");
    void setDynaCutEnabled(enabled).catch(report);
  }

  return (
    <section className="form-section">
      <h3>{l("Tích hợp", "Integrations", "集成")}</h3>
      <div className="settings-row">
        <div>
          <strong>DynaCut</strong>
          <span>
            {l(
              "Phần mềm riêng, không bắt buộc, dùng để tự động dịch video. Các tính năng khác của Relay không cần đến nó.",
              "A separate, optional program that translates videos automatically. The rest of Relay does not need it.",
              "可选的独立软件，用于自动翻译视频。Relay 的其他功能不依赖它。",
            )}
          </span>
          <span>
            {dynaCut.installed
              ? l("Đã tìm thấy trên máy này.", "Found on this computer.", "已在本机找到。")
              : l("Chưa cài trên máy này.", "Not installed on this computer.", "本机尚未安装。")}
          </span>
          {error && <span className="danger-text">{error}</span>}
        </div>
        <InstallDynaCut />
        {dynaCut.installed && (
          <div className="segmented">
            <button className={dynaCut.enabled ? "selected" : ""} onClick={() => change(true)}>
              {l("Bật", "On", "开启")}
            </button>
            <button className={dynaCut.enabled ? "" : "selected"} onClick={() => change(false)}>
              {l("Tắt", "Off", "关闭")}
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
