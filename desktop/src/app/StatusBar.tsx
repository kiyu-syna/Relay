import { usePolling } from "../shared/hooks/usePolling";
import { useI18n } from "../shared/i18n";
import type { RuntimeSnapshot } from "../shared/types";
import UpdateNotice from "./UpdateNotice";

export default function StatusBar() {
  const { l } = useI18n();
  const runtime = usePolling<RuntimeSnapshot>("/api/runtime", 3000);
  const connected = !runtime.error;
  return (
    <footer className="statusbar">
      <span className={`statusbar-state ${connected ? "ok" : "down"}`}>
        <i />
        {connected
          ? l("Backend kết nối", "Backend connected", "后端已连接")
          : l("Mất kết nối backend", "Backend unreachable", "后端无法连接")}
      </span>
      <span className="statusbar-end">
        <UpdateNotice />
        <span className="statusbar-version">v{__APP_VERSION__}</span>
      </span>
    </footer>
  );
}
