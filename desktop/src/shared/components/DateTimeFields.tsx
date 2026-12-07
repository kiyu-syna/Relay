import { useEffect, useState } from "react";
import { useI18n } from "../i18n";

/**
 * Date and time inputs that do not depend on the browser's language.
 *
 * The native date/time pickers show the webview's own locale ("dd/mm/yyyy --:-- --", English calendar),
 * which cannot be changed from the page. These are plain text fields in dd/mm/yyyy and 24-hour HH:mm, with
 * the same value formats as the native inputs (YYYY-MM-DD, HH:mm, YYYY-MM-DDTHH:mm), so callers need no change.
 */

const pad = (value: number) => String(value).padStart(2, "0");

function isoDate(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** "YYYY-MM-DD" -> "dd/mm/yyyy" */
export function formatDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : "";
}

/** "d/m/yyyy", "dd-mm-yy", "dd.mm.yyyy" or "ddmmyyyy" -> "YYYY-MM-DD", or "" when not a real date. */
export function parseDate(text: string) {
  const clean = text.trim();
  const match = /^(\d{1,2})[/.\-\s]?(\d{1,2})[/.\-\s]?(\d{2}|\d{4})$/.exec(clean);
  if (!match) return "";
  const day = Number(match[1]);
  const month = Number(match[2]);
  let year = Number(match[3]);
  if (match[3].length === 2) year += 2000;
  const date = new Date(year, month - 1, day);
  if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return "";
  return isoDate(date);
}

/** "9:5", "09:05", "0905" or "9" -> "HH:mm", or "" when not a valid 24-hour time. */
export function parseTime(text: string) {
  const clean = text.trim();
  const match = /^(\d{1,2})(?:[:.h]?(\d{2}))?$/.exec(clean) || /^(\d{1,2})[:.h](\d{1})$/.exec(clean);
  if (!match) return "";
  const hours = Number(match[1]);
  const minutes = match[2] === undefined ? 0 : Number(match[2]);
  if (hours > 23 || minutes > 59) return "";
  return `${pad(hours)}:${pad(minutes)}`;
}

function shiftDate(value: string, days: number) {
  const base = value ? new Date(`${value}T00:00:00`) : new Date();
  base.setDate(base.getDate() + days);
  return isoDate(base);
}

function shiftTime(value: string, minutes: number) {
  const [h, m] = (value || "00:00").split(":").map(Number);
  const total = (((h * 60 + m + minutes) % 1440) + 1440) % 1440;
  return `${pad(Math.floor(total / 60))}:${pad(total % 60)}`;
}

type FieldProps = {
  value: string;
  onChange(value: string): void;
  min?: string;
  className?: string;
  disabled?: boolean;
  ariaLabel?: string;
};

export function DateField({ value, onChange, min, className = "", disabled, ariaLabel }: FieldProps) {
  const { l } = useI18n();
  const [text, setText] = useState(formatDate(value));
  const [editing, setEditing] = useState(false);
  useEffect(() => {
    if (!editing) setText(formatDate(value));
  }, [value, editing]);
  const parsed = parseDate(text);
  const invalid = Boolean(text.trim()) && !parsed;
  const tooEarly = Boolean(parsed && min && parsed < min.slice(0, 10));
  function commit() {
    setEditing(false);
    if (!text.trim()) {
      onChange("");
      return;
    }
    if (parsed) {
      onChange(parsed);
      setText(formatDate(parsed));
    } else setText(formatDate(value));
  }
  return (
    <input
      className={`dt-field dt-date ${invalid || tooEarly ? "invalid" : ""} ${className}`}
      type="text"
      inputMode="numeric"
      maxLength={10}
      value={text}
      disabled={disabled}
      aria-label={ariaLabel || l("Ngày (dd/mm/yyyy)", "Date (dd/mm/yyyy)", "日期 (dd/mm/yyyy)")}
      placeholder="dd/mm/yyyy"
      title={tooEarly ? l("Ngày này đã qua", "This date is in the past", "该日期已过") : undefined}
      onFocus={() => setEditing(true)}
      onChange={(event) => setText(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit();
        if (event.key === "ArrowUp" || event.key === "ArrowDown") {
          event.preventDefault();
          const next = shiftDate(parsed || value, event.key === "ArrowUp" ? 1 : -1);
          setText(formatDate(next));
          onChange(next);
        }
      }}
    />
  );
}

export function TimeField({ value, onChange, className = "", disabled, ariaLabel }: FieldProps) {
  const { l } = useI18n();
  const [text, setText] = useState(value);
  const [editing, setEditing] = useState(false);
  useEffect(() => {
    if (!editing) setText(value);
  }, [value, editing]);
  const parsed = parseTime(text);
  const invalid = Boolean(text.trim()) && !parsed;
  function commit() {
    setEditing(false);
    if (!text.trim()) {
      onChange("");
      return;
    }
    if (parsed) {
      onChange(parsed);
      setText(parsed);
    } else setText(value);
  }
  return (
    <input
      className={`dt-field dt-time ${invalid ? "invalid" : ""} ${className}`}
      type="text"
      inputMode="numeric"
      maxLength={5}
      value={text}
      disabled={disabled}
      aria-label={ariaLabel || l("Giờ (HH:mm, 24 giờ)", "Time (HH:mm, 24-hour)", "时间 (HH:mm)")}
      placeholder="HH:mm"
      onFocus={() => setEditing(true)}
      onChange={(event) => setText(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit();
        if (event.key === "ArrowUp" || event.key === "ArrowDown") {
          event.preventDefault();
          const next = shiftTime(parsed || value, event.key === "ArrowUp" ? 5 : -5);
          setText(next);
          onChange(next);
        }
      }}
    />
  );
}

/** value / min are "YYYY-MM-DDTHH:mm". Empty means "not set". */
export function DateTimeField({ value, onChange, min, className = "", disabled }: FieldProps) {
  const { l } = useI18n();
  const date = value.slice(0, 10);
  const time = value.slice(11, 16);
  const joined = (nextDate: string, nextTime: string) => (nextDate ? `${nextDate}T${nextTime || "00:00"}` : "");
  const tooSoon = Boolean(value && min && value < min);

  return (
    <span className={`dt-group ${tooSoon ? "too-soon" : ""} ${className}`} title={tooSoon ? l("Giờ này quá gần hoặc đã qua", "This time is too soon or past", "该时间过近或已过") : undefined}>
      <DateField value={date} min={min} disabled={disabled} onChange={(next) => onChange(joined(next, time))} />
      <TimeField value={time} disabled={disabled} onChange={(next) => onChange(joined(date || isoDate(new Date()), next))} />
    </span>
  );
}
