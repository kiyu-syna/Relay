import { useEffect, useState } from "react";
import { useI18n } from "../shared/i18n";

const CHECK_EVERY_MS = 6 * 60 * 60 * 1000;

/** Status bar button shown when a newer release exists. Nothing is installed until it is pressed. */
export default function UpdateNotice() {
  const { l } = useI18n();
  const [version, setVersion] = useState("");
  const [installing, setInstalling] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let disposed = false;
    const check = () => {
      void window.dyna
        ?.checkUpdate?.()
        .then((update) => {
          if (!disposed) setVersion(update?.version ?? "");
        })
        // Offline or no release published yet: try again at the next check.
        .catch(() => undefined);
    };
    check();
    const timer = window.setInterval(check, CHECK_EVERY_MS);
    return () => {
      disposed = true;
      window.clearInterval(timer);
    };
  }, []);

  if (!version) return null;

  async function install() {
    setInstalling(true);
    setError("");
    try {
      await window.dyna?.installUpdate?.();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setInstalling(false);
    }
  }

  return (
    <span className="statusbar-update">
      {error && <span className="statusbar-update-error">{error}</span>}
      <button type="button" disabled={installing} onClick={() => void install()}>
        {installing
          ? l("Đang tải bản mới…", "Downloading update…", "正在下载更新…")
          : l(`Cập nhật lên v${version}`, `Update to v${version}`, `更新到 v${version}`)}
      </button>
    </span>
  );
}
