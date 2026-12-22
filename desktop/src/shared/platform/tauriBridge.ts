import { invoke, isTauri } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open } from "@tauri-apps/plugin-dialog";
import { openUrl, revealItemInDir } from "@tauri-apps/plugin-opener";

type Unlisten = () => void;

function subscribe<T>(event: string, callback: (payload: T) => void): Unlisten {
  let disposed = false;
  let unlisten: Unlisten | undefined;
  void listen<T>(event, ({ payload }) => callback(payload)).then((next) => {
    if (disposed) next();
    else unlisten = next;
  });
  return () => {
    disposed = true;
    unlisten?.();
  };
}

export function installTauriBridge(): void {
  if (!isTauri() || window.dyna) return;

  window.dyna = {
    request: <T>(request: DynaRequest) => invoke<T>("dyna_api", { request }),
    backendInfo: () => invoke<Record<string, unknown>>("backend_info"),
    jobMediaUrl: (profileId, videoId, kind) => invoke<string>("job_media_url", { profileId, videoId, kind }),
    localUploadUrl: () => invoke<string>("local_upload_url"),
    async selectMedia() {
      const selected = await open({
        title: "Chọn video hoặc ảnh để đăng",
        multiple: true,
        directory: false,
        filters: [{ name: "Video, ảnh", extensions: ["mp4", "m4v", "mov", "webm", "jpg", "jpeg", "png"] }],
      });
      if (!selected) return [];
      return Array.isArray(selected) ? selected : [selected];
    },
    async selectImage() {
      const selected = await open({
        title: "Chọn ảnh bìa",
        multiple: false,
        directory: false,
        filters: [{ name: "Ảnh", extensions: ["jpg", "jpeg", "png", "webp"] }],
      });
      return typeof selected === "string" ? selected : null;
    },
    async selectBrowser() {
      const selected = await open({
        title: "Chọn trình duyệt cho hồ sơ",
        multiple: false,
        directory: false,
        filters: [{ name: "Trình duyệt", extensions: ["exe"] }],
      });
      return typeof selected === "string" ? selected : null;
    },
    async selectFolder(defaultPath) {
      const selected = await open({
        title: "Chọn thư mục lưu video",
        multiple: false,
        directory: true,
        defaultPath: defaultPath || undefined,
      });
      return typeof selected === "string" ? selected : null;
    },
    async revealFile(filePath) {
      await revealItemInDir(filePath);
      return { ok: true };
    },
    async openExternal(url) {
      const parsed = new URL(url);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        throw new Error("Chỉ có thể mở liên kết HTTP hoặc HTTPS");
      }
      await openUrl(parsed.toString());
      return { ok: true };
    },
    async openLogWindow() {
      await invoke("open_log_window");
      return { ok: true };
    },
    isWindowMaximized: () => getCurrentWindow().isMaximized(),
    async windowControl(action) {
      const current = getCurrentWindow();
      if (action === "minimize") await current.minimize();
      else if (action === "maximize") await current.toggleMaximize();
      else if (action === "close") await current.close();
      else if (action === "focus") {
        await current.show();
        await current.setFocus();
      }
    },
    checkUpdate: () => invoke<{ version: string; notes?: string } | null>("check_update"),
    installUpdate: () => invoke<void>("install_update"),
    getAutostart: () => invoke<boolean | null>("get_autostart"),
    setAutostart: (enabled: boolean) => invoke<void>("set_autostart", { enabled }),
    onBackendStatus: (callback) => subscribe("dyna:backend-status", callback),
    onBackendLog: (callback) => subscribe("dyna:backend-log", callback),
    onNavigate: (callback) => subscribe("dyna:navigate", callback),
    onShowEdit: (callback) => subscribe("dyna:show-edit", callback),
  };
}
