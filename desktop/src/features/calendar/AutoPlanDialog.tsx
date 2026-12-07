import { CalendarPlus, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { request } from "../../shared/api/client";
import { DateField, TimeField } from "../../shared/components/DateTimeFields";
import { useI18n } from "../../shared/i18n";
import type {
  CalendarItem,
  CalendarMoveResult,
  CalendarPlan,
  CalendarProfile,
  PlanAssignment,
} from "../../shared/types/calendar";
import { addDays, dayKey, itemKey, pad, startOfDay } from "./calendarModel";

type Mode = "hours" | "spread";

function weekday(l: (vi: string, en: string, zh: string) => string, date: Date) {
  const names = [
    l("CN", "Sun", "日"),
    l("T2", "Mon", "一"),
    l("T3", "Tue", "二"),
    l("T4", "Wed", "三"),
    l("T5", "Thu", "四"),
    l("T6", "Fri", "五"),
    l("T7", "Sat", "六"),
  ];
  return names[date.getDay()];
}

export default function AutoPlanDialog({
  videos,
  profiles,
  onPreview,
  onClose,
  onApplied,
}: {
  videos: CalendarItem[];
  profiles: Record<string, CalendarProfile>;
  onPreview(assignments: PlanAssignment[]): void;
  onClose(): void;
  onApplied(): Promise<void>;
}) {
  const { l } = useI18n();
  const firstProfile = profiles[videos[0]?.profile_id || ""];
  const [startDay, setStartDay] = useState(dayKey(addDays(startOfDay(new Date()), 1)));
  const [perDay, setPerDay] = useState(1);
  const [dayStep, setDayStep] = useState(1);
  const [mode, setMode] = useState<Mode>("hours");
  const [hoursText, setHoursText] = useState((firstProfile?.publish_hours || ["17:00"]).join(", "));
  const [windowStart, setWindowStart] = useState("10:00");
  const [windowEnd, setWindowEnd] = useState("21:00");
  const [jitter, setJitter] = useState(15);
  const [plan, setPlan] = useState<CalendarPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Any change to the settings makes an earlier preview stale.
  useEffect(() => {
    setPlan(null);
    onPreview([]);
    // onPreview is stable enough for this: it only sets state in the page.
  }, [startDay, perDay, dayStep, mode, hoursText, windowStart, windowEnd, jitter]);

  useEffect(() => () => onPreview([]), [onPreview]);

  const hours = useMemo(
    () =>
      hoursText
        .split(/[,\s;]+/)
        .map((value) => value.trim())
        .filter((value) => /^\d{1,2}:\d{2}$/.test(value)),
    [hoursText],
  );
  const byKey = useMemo(() => new Map(videos.map((video) => [itemKey(video), video])), [videos]);

  async function preview() {
    setBusy(true);
    setError("");
    try {
      const result = await request<CalendarPlan>("/api/calendar/plan", {
        method: "POST",
        body: {
          videos: videos.map((video) => ({ profile_id: video.profile_id, video_id: video.video_id })),
          start_day: startDay,
          per_day: perDay,
          day_step: dayStep,
          hours: mode === "hours" ? hours : [],
          window_start: windowStart,
          window_end: windowEnd,
          jitter_minutes: jitter,
        },
      });
      setPlan(result);
      onPreview(result.assignments);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!plan?.assignments.length) return;
    setBusy(true);
    setError("");
    try {
      const moves = plan.assignments.map((entry) => ({
        profile_id: entry.profile_id,
        video_id: entry.video_id,
        scheduled_at: entry.scheduled_at,
      }));
      let result = await request<CalendarMoveResult>("/api/calendar/move", { method: "POST", body: { moves } });
      if (!result.applied) {
        const text = result.warnings.map((warning) => warning.message).join("\n");
        if (!window.confirm(`${text}\n\n${l("Vẫn xếp lịch?", "Schedule anyway?", "仍要排期吗？")}`)) {
          setBusy(false);
          return;
        }
        result = await request<CalendarMoveResult>("/api/calendar/move", {
          method: "POST",
          body: { moves, allow_over_limit: true },
        });
      }
      await onApplied();
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setBusy(false);
    }
  }

  const summary = useMemo(() => {
    if (!plan || !plan.assignments.length) return "";
    const days = plan.assignments.map((entry) => entry.local_date).sort();
    const first = new Date(`${days[0]}T00:00:00`);
    const last = new Date(`${days[days.length - 1]}T00:00:00`);
    const format = (date: Date) => `${pad(date.getDate())}/${pad(date.getMonth() + 1)}`;
    return l(
      `${plan.assignments.length} video, từ ${format(first)} đến ${format(last)}.`,
      `${plan.assignments.length} videos, from ${format(first)} to ${format(last)}.`,
      `${plan.assignments.length} 个视频，${format(first)} 至 ${format(last)}。`,
    );
  }, [plan, l]);

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="calendar-plan-dialog"
        role="dialog"
        aria-modal="true"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <strong>
            <CalendarPlus size={16} />
            {l(
              `Tự xếp lịch cho ${videos.length} video`,
              `Auto-schedule ${videos.length} videos`,
              `自动排期 ${videos.length} 个视频`,
            )}
          </strong>
          <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
            <X size={18} />
          </button>
        </header>

        <div className="calendar-plan-grid two">
          <label>
            <span>{l("Bắt đầu từ ngày", "Start day", "开始日期")}</span>
            <DateField value={startDay} min={dayKey(new Date())} onChange={setStartDay} />
          </label>
          <label>
            <span>{l("Số video mỗi ngày", "Videos per day", "每天视频数")}</span>
            <input
              type="number"
              min={1}
              max={20}
              value={perDay}
              onChange={(event) => setPerDay(Math.max(1, Number(event.target.value) || 1))}
            />
          </label>
          <label>
            <span>{l("Cách mấy ngày đăng một lần", "Post every N days", "每隔几天发布")}</span>
            <input
              type="number"
              min={1}
              max={30}
              value={dayStep}
              onChange={(event) => setDayStep(Math.max(1, Number(event.target.value) || 1))}
            />
          </label>
          <label>
            <span>{l("Lệch ngẫu nhiên ± phút", "Random offset ± minutes", "随机偏移 ± 分钟")}</span>
            <input
              type="number"
              min={0}
              max={120}
              value={jitter}
              onChange={(event) => setJitter(Math.min(120, Math.max(0, Number(event.target.value) || 0)))}
            />
          </label>
        </div>

        <div className="calendar-plan-mode">
          <label>
            <input type="radio" checked={mode === "hours"} onChange={() => setMode("hours")} />
            {l("Giờ cố định", "Fixed times", "固定时间")}
          </label>
          <label>
            <input type="radio" checked={mode === "spread"} onChange={() => setMode("spread")} />
            {l("Rải đều trong khung giờ", "Spread across a window", "在时间段内均匀分布")}
          </label>
        </div>
        {mode === "hours" ? (
          <label className="calendar-plan-field">
            <span>{l("Các giờ đăng (cách nhau dấu phẩy)", "Times (comma separated)", "发布时间（逗号分隔）")}</span>
            <input
              value={hoursText}
              placeholder="12:00, 19:00"
              onChange={(event) => setHoursText(event.target.value)}
            />
          </label>
        ) : (
          <div className="calendar-plan-grid two">
            <label>
              <span>{l("Từ giờ", "From", "从")}</span>
              <TimeField value={windowStart} onChange={setWindowStart} />
            </label>
            <label>
              <span>{l("Đến giờ", "To", "到")}</span>
              <TimeField value={windowEnd} onChange={setWindowEnd} />
            </label>
          </div>
        )}
        <p className="calendar-plan-note">
          {l(
            "Relay tôn trọng giới hạn mỗi ngày và giãn cách tối thiểu đã đặt cho hồ sơ, và tính cả các video đã có trên lịch.",
            "Relay respects each profile's daily limit and minimum gap and counts videos already on the calendar.",
            "Relay 会遵守各配置文件的每日上限和最小间隔，并计入日历上已有的视频。",
          )}
        </p>

        {plan && (
          <div className="calendar-plan-result">
            {summary && <strong>{summary}</strong>}
            {plan.warnings.map((warning) => (
              <div className="calendar-plan-warning" key={warning}>
                {warning}
              </div>
            ))}
            {plan.assignments.length > 0 && (
              <div className="calendar-plan-list">
                {plan.assignments.slice(0, 60).map((entry) => {
                  const video = byKey.get(itemKey(entry));
                  const when = new Date(entry.scheduled_at);
                  return (
                    <div key={itemKey(entry)}>
                      <span>
                        {weekday(l, when)} {pad(when.getDate())}/{pad(when.getMonth() + 1)} {pad(when.getHours())}:
                        {pad(when.getMinutes())}
                      </span>
                      <span>P{entry.profile_id}</span>
                      <span className="calendar-plan-caption">{video?.caption || "—"}</span>
                    </div>
                  );
                })}
                {plan.assignments.length > 60 && <small>… +{plan.assignments.length - 60}</small>}
              </div>
            )}
          </div>
        )}
        {error && <div className="action-error">{error}</div>}

        <footer>
          <button className="small-button" onClick={onClose} disabled={busy}>
            {l("Hủy", "Cancel", "取消")}
          </button>
          <button
            className="small-button"
            onClick={() => void preview()}
            disabled={busy || (mode === "hours" && !hours.length)}
          >
            {busy && !plan ? l("Đang tính...", "Calculating...", "计算中...") : l("Xem trước", "Preview", "预览")}
          </button>
          <button
            className="small-button primary"
            onClick={() => void apply()}
            disabled={busy || !plan?.assignments.length}
          >
            {l("Áp dụng", "Apply", "应用")}
          </button>
        </footer>
      </section>
    </div>
  );
}
