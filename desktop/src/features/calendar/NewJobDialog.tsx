import { FilePlus2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { request } from "../../shared/api/client";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey } from "../../shared/types";
import type { CalendarProfile } from "../../shared/types/calendar";
import { pad } from "./calendarModel";

type When = "now" | "schedule" | "park";
const PLATFORM_LABELS: Record<PlatformKey, string> = { tiktok: "TikTok", youtube: "YouTube", facebook: "Facebook" };

function toInputValue(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function baseName(path: string) {
  return path.split(/[\\/]/).pop() || path;
}

/** Create a publishing job straight from the calendar: publish now, at a time, or park it. */
export default function NewJobDialog({
  profiles,
  initialDay,
  onClose,
  onCreated,
}: {
  profiles: Record<string, CalendarProfile>;
  initialDay: Date | null;
  onClose(): void;
  onCreated(message: string): Promise<void>;
}) {
  const { l } = useI18n();
  const profileIds = Object.keys(profiles);
  const [files, setFiles] = useState<string[]>([]);
  const [captions, setCaptions] = useState<Record<string, string>>({});
  const [targets, setTargets] = useState<Record<string, PlatformKey[]>>({});
  const [when, setWhen] = useState<When>(initialDay ? "schedule" : "now");
  const [time, setTime] = useState(() => {
    const base = initialDay ? new Date(initialDay) : new Date();
    const first = (profiles[profileIds[0]]?.publish_hours?.[0] || "17:00").split(":").map(Number);
    if (initialDay) base.setHours(first[0] || 17, first[1] || 0, 0, 0);
    else base.setMinutes(base.getMinutes() + 10, 0, 0);
    return toInputValue(base);
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const minimum = toInputValue(new Date(Date.now() + 2 * 60_000));
  const selectedTargets = useMemo(
    () => Object.entries(targets).filter(([, platforms]) => platforms.length > 0),
    [targets],
  );
  const missingCaptions = files.filter((file) => !(captions[file] || "").trim()).length;
  const scheduleInvalid = when === "schedule" && (!time || time < minimum);
  const canSubmit =
    files.length > 0 && missingCaptions === 0 && selectedTargets.length > 0 && !scheduleInvalid && !busy;

  async function chooseFiles() {
    setError("");
    try {
      const chosen = (await window.dyna?.selectMedia?.()) || [];
      if (!chosen.length) return;
      setFiles((current) => [...new Set([...current, ...chosen])].slice(0, 50));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  function togglePlatform(profileId: string, platform: PlatformKey) {
    setTargets((current) => {
      const own = current[profileId] || [];
      const next = own.includes(platform) ? own.filter((value) => value !== platform) : [...own, platform];
      return { ...current, [profileId]: next };
    });
  }

  function fillAll(text: string) {
    setCaptions(Object.fromEntries(files.map((file) => [file, text])));
  }

  async function submit() {
    if (!canSubmit) return;
    if (
      when === "now" &&
      !window.confirm(
        l(
          `Đăng ${files.length} video ngay bây giờ?`,
          `Publish ${files.length} videos right now?`,
          `现在立即发布 ${files.length} 个视频吗？`,
        ),
      )
    )
      return;
    setBusy(true);
    setError("");
    try {
      const stamp = new Date();
      await request("/api/publisher/jobs", {
        method: "POST",
        timeoutMs: 120_000,
        body: {
          batch_name: `${l("Tác vụ nhanh", "Quick job", "快速任务")} ${pad(stamp.getDate())}/${pad(stamp.getMonth() + 1)} ${pad(stamp.getHours())}:${pad(stamp.getMinutes())}`,
          hold_unscheduled: when === "park",
          items: files.map((file) => ({
            file_path: file,
            caption: (captions[file] || "").trim(),
            scheduled_at: when === "schedule" ? new Date(time).toISOString() : "",
          })),
          targets: selectedTargets.map(([profile_id, platforms]) => ({ profile_id, platforms })),
        },
      });
      await onCreated(
        when === "now"
          ? l("Đã tạo tác vụ, Relay đang đăng.", "Job created; Relay is publishing.", "已创建任务，Relay 正在发布。")
          : when === "park"
            ? l("Đã đưa vào danh sách chưa xếp lịch.", "Added to the unscheduled list.", "已加入待排期列表。")
            : l("Đã hẹn giờ đăng.", "Scheduled.", "已定时发布。"),
      );
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="calendar-plan-dialog calendar-newjob"
        role="dialog"
        aria-modal="true"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <strong>
            <FilePlus2 size={16} />
            {l("Tạo tác vụ đăng video", "Create a publishing job", "创建发布任务")}
          </strong>
          <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
            <X size={18} />
          </button>
        </header>

        <div className="newjob-section">
          <div className="newjob-row">
            <strong>{l("Video", "Videos", "视频")}</strong>
            <button
              className="small-button"
              onClick={() => void chooseFiles()}
              disabled={busy || !window.dyna?.selectMedia}
            >
              {l("Chọn video...", "Choose videos...", "选择视频...")}
            </button>
          </div>
          {files.length > 1 && (
            <label className="calendar-plan-field">
              <span>{l("Mô tả chung cho tất cả video", "One caption for all videos", "所有视频使用同一文案")}</span>
              <input placeholder="#hashtag..." onChange={(event) => fillAll(event.target.value)} />
            </label>
          )}
          {files.length === 0 ? (
            <p className="calendar-empty-note">{l("Chưa chọn video nào.", "No video chosen yet.", "尚未选择视频。")}</p>
          ) : (
            <div className="newjob-files">
              {files.map((file) => (
                <div key={file} className="newjob-file">
                  <span title={file}>{baseName(file)}</span>
                  <input
                    value={captions[file] || ""}
                    placeholder={l("Mô tả video", "Caption", "视频文案")}
                    onChange={(event) => setCaptions((current) => ({ ...current, [file]: event.target.value }))}
                  />
                  <button
                    className="icon-button"
                    onClick={() => setFiles((current) => current.filter((value) => value !== file))}
                    title={l("Bỏ video này", "Remove", "移除")}
                  >
                    <X size={14} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="newjob-section">
          <strong>{l("Đăng lên", "Publish to", "发布到")}</strong>
          {profileIds.length === 0 ? (
            <p className="calendar-empty-note">
              {l(
                "Chưa có hồ sơ nào bật nền tảng đăng.",
                "No profile has a platform enabled.",
                "没有已启用发布平台的配置文件。",
              )}
            </p>
          ) : (
            profileIds.map((id) => (
              <div key={id} className="newjob-profile">
                <span>
                  P{id} · {profiles[id].name}
                </span>
                {(profiles[id].enabled_platforms || []).map((platform) => (
                  <label key={platform} className="newjob-platform">
                    <input
                      type="checkbox"
                      checked={(targets[id] || []).includes(platform)}
                      onChange={() => togglePlatform(id, platform)}
                    />
                    {PLATFORM_LABELS[platform]}
                  </label>
                ))}
              </div>
            ))
          )}
        </div>

        <div className="newjob-section">
          <strong>{l("Khi nào", "When", "何时")}</strong>
          <div className="calendar-plan-mode">
            <label>
              <input type="radio" checked={when === "now"} onChange={() => setWhen("now")} />
              {l("Đăng ngay", "Publish now", "立即发布")}
            </label>
            <label>
              <input type="radio" checked={when === "schedule"} onChange={() => setWhen("schedule")} />
              {l("Hẹn giờ", "At a time", "定时")}
            </label>
            <label>
              <input type="radio" checked={when === "park"} onChange={() => setWhen("park")} />
              {l("Chưa xếp lịch", "Unscheduled", "待排期")}
            </label>
          </div>
          {when === "schedule" && (
            <label className="calendar-plan-field">
              <span>{l("Đăng vào lúc", "Publish at", "发布时间")}</span>
              <input
                type="datetime-local"
                value={time}
                min={minimum}
                onChange={(event) => setTime(event.target.value)}
              />
            </label>
          )}
          {when === "now" && (
            <p className="calendar-plan-note">
              {l(
                "Relay bắt đầu đăng ngay sau khi kiểm tra tài khoản sẵn sàng, bỏ qua lịch.",
                "Relay starts publishing as soon as the accounts are checked, ignoring the calendar.",
                "Relay 会在检查账户就绪后立即发布，不受日历限制。",
              )}
            </p>
          )}
        </div>

        {error && <div className="action-error">{error}</div>}
        <footer>
          <button className="small-button" onClick={onClose} disabled={busy}>
            {l("Hủy", "Cancel", "取消")}
          </button>
          <button className="small-button primary" onClick={() => void submit()} disabled={!canSubmit}>
            {busy
              ? l("Đang tạo...", "Creating...", "创建中...")
              : when === "now"
                ? l("Đăng ngay", "Publish now", "立即发布")
                : when === "schedule"
                  ? l("Hẹn giờ", "Schedule", "定时")
                  : l("Thêm vào kho chờ", "Add to the unscheduled list", "加入待排期")}
          </button>
        </footer>
      </section>
    </div>
  );
}
