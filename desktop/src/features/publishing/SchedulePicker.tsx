import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight, Clock3 } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { useI18n } from "../../shared/i18n";

const pad = (value: number) => String(value).padStart(2, "0");
const isoDate = (date: Date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
const HOURS = Array.from({ length: 24 }, (_, index) => index);
const MINUTES = Array.from({ length: 12 }, (_, index) => index * 5);

/** Closes the popover on a click outside it or on Escape. */
function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return { open, setOpen, ref };
}

/** One scrolling column; the row in the middle is the chosen one. */
function WheelColumn({
  values,
  selected,
  onPick,
}: {
  values: number[];
  selected: number;
  onPick(value: number): void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const index = Math.max(0, values.indexOf(selected));
    if (box.current) box.current.scrollTop = index * 36;
  }, [values, selected]);
  return (
    <div className="sp-wheel" ref={box}>
      <i className="sp-pad" />
      {values.map((value) => (
        <button key={value} type="button" className={value === selected ? "on" : ""} onClick={() => onPick(value)}>
          {pad(value)}
        </button>
      ))}
      <i className="sp-pad" />
    </div>
  );
}

function TimeButton({ value, onChange, invalid }: { value: string; onChange(next: string): void; invalid: boolean }) {
  const { l } = useI18n();
  const { open, setOpen, ref } = usePopover();
  const [hour, minute] = (value || "00:00").split(":").map(Number);
  const snapped = Math.round(minute / 5) * 5 >= 60 ? 55 : Math.round(minute / 5) * 5;
  return (
    <div className="sp-anchor" ref={ref}>
      <button
        type="button"
        className={`sp-field ${invalid ? "invalid" : ""}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={l("Chọn giờ", "Choose time", "选择时间")}
        onClick={() => setOpen(!open)}
      >
        <Clock3 size={15} />
        <span>{value || "--:--"}</span>
        <ChevronDown size={15} />
      </button>
      {open && (
        <div className="sp-pop sp-time" role="dialog">
          <i className="sp-band" aria-hidden="true" />
          <WheelColumn values={HOURS} selected={hour} onPick={(next) => onChange(`${pad(next)}:${pad(minute)}`)} />
          <b>:</b>
          <WheelColumn values={MINUTES} selected={snapped} onPick={(next) => onChange(`${pad(hour)}:${pad(next)}`)} />
        </div>
      )}
    </div>
  );
}

function DateButton({ value, min, onChange }: { value: string; min: string; onChange(next: string): void }) {
  const { l } = useI18n();
  const { open, setOpen, ref } = usePopover();
  const selected = value ? new Date(`${value}T00:00:00`) : new Date();
  const [month, setMonth] = useState(new Date(selected.getFullYear(), selected.getMonth(), 1));
  useEffect(() => {
    if (open) setMonth(new Date(selected.getFullYear(), selected.getMonth(), 1));
  }, [open]);
  const first = (month.getDay() + 6) % 7; // week starts on Monday
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const cells: Array<number | null> = [
    ...Array(first).fill(null),
    ...Array.from({ length: days }, (_, index) => index + 1),
  ];
  const label = value ? `${value.slice(8, 10)}/${value.slice(5, 7)}/${value.slice(0, 4)}` : "--/--/----";
  const monthLabel = `${l("Tháng", "Month", "月")} ${month.getMonth() + 1}, ${month.getFullYear()}`;
  const weekdays = [
    l("T2", "Mo", "一"),
    l("T3", "Tu", "二"),
    l("T4", "We", "三"),
    l("T5", "Th", "四"),
    l("T6", "Fr", "五"),
    l("T7", "Sa", "六"),
    l("CN", "Su", "日"),
  ];
  return (
    <div className="sp-anchor" ref={ref}>
      <button
        type="button"
        className="sp-field"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={l("Chọn ngày", "Choose date", "选择日期")}
        onClick={() => setOpen(!open)}
      >
        <CalendarDays size={15} />
        <span>{label}</span>
        <ChevronDown size={15} />
      </button>
      {open && (
        <div className="sp-pop sp-date" role="dialog">
          <div className="sp-month">
            <button
              type="button"
              onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}
              aria-label="‹"
            >
              <ChevronLeft size={16} />
            </button>
            <strong>{monthLabel}</strong>
            <button
              type="button"
              onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}
              aria-label="›"
            >
              <ChevronRight size={16} />
            </button>
          </div>
          <div className="sp-grid">
            {weekdays.map((name) => (
              <small key={name}>{name}</small>
            ))}
            {cells.map((day, index) => {
              if (!day) return <i key={`e${index}`} />;
              const iso = isoDate(new Date(month.getFullYear(), month.getMonth(), day));
              const past = iso < min.slice(0, 10);
              return (
                <button
                  key={iso}
                  type="button"
                  disabled={past}
                  className={iso === value ? "on" : iso === min.slice(0, 10) ? "today" : ""}
                  onClick={() => {
                    onChange(iso);
                    setOpen(false);
                  }}
                >
                  {day}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

/** "When to post": Now / Schedule radios, and a date and a time chooser once Schedule is picked. Value is YYYY-MM-DDTHH:mm or "". */
export function SchedulePicker({ value, min, onChange }: { value: string; min: string; onChange(next: string): void }) {
  const { l } = useI18n();
  // Two pickers can be on the page at once; one shared radio name made them undo each other.
  const group = useId();
  const date = value.slice(0, 10);
  const time = value.slice(11, 16);
  const join = (nextDate: string, nextTime: string) =>
    `${nextDate || min.slice(0, 10)}T${nextTime || min.slice(11, 16)}`;
  return (
    <div className="sp">
      <div className="sp-radios" role="radiogroup" aria-label={l("Giờ đăng", "Publish time", "发布时间")}>
        <label>
          <input type="radio" name={group} checked={!value} onChange={() => onChange("")} />
          <span>{l("Đăng ngay", "Now", "立即")}</span>
        </label>
        <label>
          <input type="radio" name={group} checked={Boolean(value)} onChange={() => !value && onChange(min)} />
          <span>{l("Hẹn giờ", "Schedule", "定时")}</span>
        </label>
      </div>
      {value && (
        <>
          <div className="sp-fields">
            <DateButton value={date} min={min} onChange={(next) => onChange(join(next, time))} />
            <TimeButton value={time} invalid={value < min} onChange={(next) => onChange(join(date, next))} />
          </div>
          <p className="sp-note" role="note">
            {l(
              "Lưu ý: Đến giờ đăng, máy phải đang bật, không ở chế độ ngủ và Relay phải đang chạy.",
              "Note: At the scheduled time, your computer must be on and awake, with Relay running.",
              "注意：到达发布时间时，电脑必须保持开机、未进入睡眠状态，且 Relay 正在运行。",
            )}
          </p>
        </>
      )}
    </div>
  );
}
