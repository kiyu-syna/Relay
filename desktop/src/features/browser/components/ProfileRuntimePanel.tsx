import { useState } from "react";
import { request } from "../../../shared/api/client";
import type { BrowserRuntimeChoice, BrowserRuntimeProbe } from "../../../shared/types/browser";
import type { ProfileConfig } from "../../../shared/types";
import type { BrowserAutomation } from "./ProfileSignIn";

type Activity = {
  at: number;
  platform: string;
  action: string;
  area?: string;
  runtime?: string;
  task_id?: string;
  detail?: string;
};

export function ProfileRuntimePanel({ browser, profile, disabled }: {
  browser: BrowserAutomation;
  profile: ProfileConfig;
  disabled: boolean;
}) {
  const { l } = browser;
  const [runtimes, setRuntimes] = useState<BrowserRuntimeChoice[] | null>(null);
  const [activity, setActivity] = useState<Activity[] | null>(null);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const current = profile.browser?.fingerprint_runtime_id
    || runtimes?.find((row) => row.executable_path && row.executable_path === profile.browser?.executable_path)?.runtime_id;
  const runtime = runtimes?.find((row) => row.runtime_id === selected);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  async function loadRuntimes() {
    const result = await request<{ runtimes: BrowserRuntimeChoice[] }>("/api/browser-runtimes/catalog");
    setRuntimes(result.runtimes);
    const preferred = current || result.runtimes.find((row) => row.executable_path === profile.browser?.executable_path)?.runtime_id;
    setSelected((old) => result.runtimes.some((row) => row.runtime_id === old) ? old : preferred || result.runtimes[0]?.runtime_id || "");
  }

  function registerRuntime() {
    void run(async () => {
      const source = await window.dyna?.selectBrowser?.();
      if (!source) return;
      const id = window.prompt(l("ID runtime (để trống để dùng phiên bản)", "Runtime ID (blank to use the version)", "运行时 ID（留空使用版本号）"), "");
      if (id === null) return;
      const result = await request<{ runtime: BrowserRuntimeChoice }>("/api/browser-runtimes/fingerprint", {
        method: "POST",
        body: { source_executable: source, runtime_id: id.trim() },
        timeoutMs: 120_000,
      });
      await loadRuntimes();
      setSelected(result.runtime.runtime_id);
    });
  }

  function useRuntime() {
    if (!runtime || runtime.kind !== "fingerprint_chromium" || runtime.runtime_id === current) return;
    if (profile.browser?.user_data_dir && !window.confirm(l(
      "Phiên bản này dùng thư mục riêng và có thể cần đăng nhập lại. Tiếp tục?",
      "This version uses a separate folder and may require signing in again. Continue?",
      "此版本使用独立目录，可能需要重新登录。继续？",
    ))) return;
    void browser.startLocalProfile(profile, undefined, true, runtime.runtime_id);
  }

  const actionNames: Record<string, string> = {
    held: l("Chờ xác minh", "Awaiting verification", "等待验证"),
    verified: l("Đã xác minh", "Verified", "已验证"),
    recheck: l("Kiểm tra đăng nhập", "Checking sign-in", "检查登录"),
    started: l("Bắt đầu tác vụ", "Task started", "任务开始"),
    deferred: l("Giữ tác vụ", "Task deferred", "任务延后"),
    runtime_selected: l("Đã lưu phiên bản", "Runtime selected", "已选运行时"),
  };

  return (
    <section className="rp-runtime-panel">
      <div className="inline-actions">
        <button className="rp-button" type="button" disabled={busy} aria-expanded={runtimes !== null}
          onClick={() => runtimes ? setRuntimes(null) : void run(loadRuntimes)}>
          {l("Phiên bản trình duyệt", "Browser version", "浏览器版本")}
        </button>
        <button className="rp-button" type="button" disabled={busy} aria-expanded={activity !== null}
          onClick={() => activity ? setActivity(null) : void run(async () => {
            const result = await request<{ events: Activity[] }>(`/api/account-alerts/history/${encodeURIComponent(profile.id)}`);
            setActivity(result.events);
          })}>
          {l("Lịch sử tài khoản", "Account history", "账号历史")}
        </button>
      </div>
      {runtimes && (
        <div className="rp-runtime-controls">
          <label>
            {l("Runtime của hồ sơ", "Profile runtime", "配置文件运行时")}
            <select value={selected} onChange={(event) => setSelected(event.target.value)} disabled={busy || disabled}>
              {runtimes.map((entry) => (
                <option key={entry.runtime_id} value={entry.runtime_id}>
                  {entry.runtime_id}{entry.version && !entry.runtime_id.includes(entry.version) ? ` · ${entry.version}` : ""}
                  {entry.runtime_id === current ? ` · ${l("đang dùng", "in use", "使用中")}` : ""}
                </option>
              ))}
            </select>
          </label>
          <div className="inline-actions">
            <button className="rp-button" type="button" disabled={busy || disabled || !window.dyna?.selectBrowser} onClick={registerRuntime}>
              {l("Thêm Fingerprint Chromium…", "Add Fingerprint Chromium…", "添加 Fingerprint Chromium…")}
            </button>
            <button className="rp-button" type="button" disabled={busy || !runtime?.valid} onClick={() => void run(async () => {
              if (!runtime) return;
              const probe = await request<BrowserRuntimeProbe>(`/api/browser-runtimes/${encodeURIComponent(runtime.runtime_id)}/probe`, {
                method: "POST", timeoutMs: 120_000,
              });
              setRuntimes((rows) => rows?.map((row) => row.runtime_id === runtime.runtime_id ? { ...row, probe } : row) ?? null);
            })}>{l("Kiểm thử mở và đóng", "Test launch and close", "测试启动和关闭")}</button>
            <button className="rp-button" type="button" disabled={busy || disabled || !runtime || runtime.kind !== "fingerprint_chromium"
              || (!runtime.valid && !runtime.builtin) || runtime.runtime_id === current} onClick={useRuntime}>
              {l("Dùng cho hồ sơ", "Use for this profile", "用于此配置文件")}
            </button>
          </div>
          {runtime?.probe && <p role="status">{runtime.probe.ok
            ? `${l("Mở, dựng trang và đóng thành công", "Launch, render and close passed", "启动、渲染和关闭成功")} · ${runtime.probe.version || runtime.version} · ${runtime.probe.duration_ms} ms`
            : runtime.probe.error}</p>}
          {runtime?.error && <p role="alert">{runtime.error}</p>}
        </div>
      )}
      {activity && (activity.length ? (
        <ul className="rp-account-history">
          {activity.map((event, index) => (
            <li key={`${event.at}:${index}`}>
              <time>{new Date(event.at * 1000).toLocaleString()}</time>{" · "}
              <strong>{actionNames[event.action] || event.action}</strong>{" "}
              {[event.platform, event.area, event.runtime, event.task_id, event.detail].filter(Boolean).join(" · ")}
            </li>
          ))}
        </ul>
      ) : <p>{l("Chưa có sự kiện tài khoản.", "No account activity yet.", "暂无账号活动。")}</p>)}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
