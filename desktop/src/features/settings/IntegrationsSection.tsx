import { ExternalLink } from "lucide-react";
import { useI18n } from "../../shared/i18n";

const DYNACUT_URL = "https://dynacut.site/";

export default function IntegrationsSection() {
  const { l } = useI18n();
  return (
    <section className="form-section">
      <h3>{l("Tích hợp", "Integrations", "集成")}</h3>
      <div className="settings-row">
        <div>
          <strong>DynaCut</strong>
          <span>{l("Tự động dịch và lồng tiếng video trước khi đăng.", "Translates and dubs videos before they are posted.", "发布前自动翻译视频并配音。")}</span>
        </div>
        <button type="button" className="small-button" onClick={() => void window.dyna?.openExternal(DYNACUT_URL)}>
          <ExternalLink size={13} /> dynacut.site
        </button>
      </div>
    </section>
  );
}
