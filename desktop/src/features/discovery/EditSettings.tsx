import { LoaderCircle, X } from "lucide-react";
import { useState } from "react";
import { useI18n } from "../../shared/i18n";

/** DynaCut's own settings panel, shown inside Relay. It stays loaded while hidden, so it shows at once. */
export function SettingsFrame({ url, note, hidden, onClose }: { url: string; note?: string; hidden?: boolean; onClose(): void }) {
  const { l } = useI18n();
  const title = l("Dịch video tự động", "Auto translate", "自动翻译视频");
  const [loaded, setLoaded] = useState("");
  return (
    <aside className="disc-settings" hidden={hidden}>
      <header>
        <span>{title}</span>
        <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
          <X size={16} />
        </button>
      </header>
      <div className="disc-settings-body">
        {url && (
          <iframe src={url} title={title} sandbox="allow-scripts allow-same-origin allow-forms" allow="autoplay" onLoad={() => setLoaded(url)} />
        )}
        {(!url || loaded !== url) && (
          <p className="disc-settings-wait" role="status">
            {!note && <LoaderCircle size={18} className="spin" />}
            {note || l("Đang mở cài đặt…", "Opening the settings…", "正在打开设置…")}
          </p>
        )}
      </div>
    </aside>
  );
}
