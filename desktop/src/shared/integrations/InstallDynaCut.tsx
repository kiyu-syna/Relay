import { Download } from "lucide-react";
import { useEffect, useState } from "react";
import { request } from "../api/client";
import { useI18n } from "../i18n";
import { refreshDynaCut, useDynaCut } from "./dynaCut";

type Install = { phase: "idle" | "downloading" | "installing" | "failed"; received: number; total: number; error: string };

const PATH = "/api/integrations/dynacut/install";
const IDLE: Install = { phase: "idle", received: 0, total: 0, error: "" };

/** Where automatic translation would be, on a computer without DynaCut. Nothing once it is installed. */
export default function InstallDynaCut() {
  const { l } = useI18n();
  const dynaCut = useDynaCut();
  const missing = dynaCut.loaded && !dynaCut.installed;
  const [install, setInstall] = useState<Install>(IDLE);
  const busy = install.phase === "downloading" || install.phase === "installing";

  const read = () => request<Install>(PATH).then((answer) => setInstall(answer?.phase ? answer : IDLE));

  // A download started from another page is still running.
  useEffect(() => {
    if (missing) void read().catch(() => undefined);
  }, [missing]);

  useEffect(() => {
    if (!missing || !busy) return;
    const timer = window.setInterval(() => {
      void (install.phase === "installing" ? refreshDynaCut() : read()).catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [missing, busy, install.phase]);

  if (!missing) return null;

  const start = () =>
    void request<Install>(PATH, { method: "POST" })
      .then(setInstall)
      .catch((reason) => setInstall({ ...IDLE, phase: "failed", error: reason instanceof Error ? reason.message : String(reason) }));

  const percent = install.total ? Math.floor((install.received / install.total) * 100) : 0;
  return (
    <>
      {install.phase === "failed" && <span className="danger-text">{install.error}</span>}
      <button
        type="button"
        className="small-button"
        disabled={busy}
        title={l("DynaCut dịch video tự động. Bộ cài khoảng 700 MB.", "DynaCut translates videos automatically. About 700 MB.", "DynaCut 自动翻译视频，安装包约 700 MB。")}
        onClick={start}
      >
        <Download size={13} />{" "}
        {install.phase === "downloading"
          ? l(`Đang tải DynaCut ${percent}%`, `Downloading DynaCut ${percent}%`, `正在下载 DynaCut ${percent}%`)
          : install.phase === "installing"
            ? l("Làm theo cửa sổ cài đặt", "Follow the installer", "请按安装窗口操作")
            : l("Cài DynaCut để dịch video", "Install DynaCut to translate", "安装 DynaCut 以翻译视频")}
      </button>
    </>
  );
}
