import { PlatformList } from "../../shared/components/PlatformLogo";
import { ProfileAvatar, useProfileDirectory } from "../../shared/components/ProfileAvatar";
import type { PlatformKey } from "../../shared/types";
import { Clock3, Pencil, Play, Send, Undo2 } from "lucide-react";
import { useI18n } from "../../shared/i18n";
import { PlatformMarks, StatusPill } from "../../shared/components/Common";
import {
  failedPlatforms,
  isCaptionEditable,
  isScheduleEditable,
  jobLabel,
  jobTone,
  partialFailure,
  scheduledPillText,
  useMediaUrl,
} from "../../shared/components/JobCells";
import type { CalendarItem } from "../../shared/types/calendar";
import { itemKey, timeLabel } from "./calendarModel";

export function isMovable(item: Pick<CalendarItem, "status" | "active">) {
  return !item.active && (item.status === "scheduled" || item.status === "unscheduled");
}

function Cover({ item, className }: { item: CalendarItem; className: string }) {
  const url = useMediaUrl(item, "thumbnail", true);
  return url ? (
    <img className={className} src={url} alt="" loading="lazy" draggable={false} />
  ) : (
    <span className={`${className} calendar-cover-empty`} />
  );
}

/** Small card inside a calendar day cell; draggable while the video is still waiting. */
export function CalendarCard({
  item,
  ghost = false,
  dragging = false,
  onDragStart,
  onDragEnd,
  onOpen,
}: {
  item: CalendarItem;
  ghost?: boolean;
  dragging?: boolean;
  onDragStart?(): void;
  onDragEnd?(): void;
  onOpen?(): void;
}) {
  const directory = useProfileDirectory();
  const movable = !ghost && isMovable(item);
  const state = ghost
    ? "ghost"
    : item.status.startsWith("failed")
      ? "failed"
      : item.status === "completed"
        ? "done"
        : "waiting";
  return (
    <div
      className={`calendar-card ${state} ${dragging ? "dragging" : ""}`}
      draggable={movable}
      onDragStart={(event) => {
        event.dataTransfer.setData("text/plain", itemKey(item));
        event.dataTransfer.effectAllowed = "move";
        onDragStart?.();
      }}
      onDragEnd={onDragEnd}
      onClick={(event) => {
        event.stopPropagation();
        onOpen?.();
      }}
      title={item.caption}
    >
      <Cover item={item} className="calendar-card-cover" />
      <span className="calendar-card-text">
        <strong>{timeLabel(item.scheduled_at)}</strong>
        <small>
          <ProfileAvatar id={item.profile_id} avatar={directory[item.profile_id]?.avatar} size={16} />
          <b className="mono">P{item.profile_id}</b> <PlatformList platforms={(item.enabled_platforms || []) as PlatformKey[]} />
        </small>
      </span>
    </div>
  );
}

/** Card of a video that has no time yet. */
export function UnscheduledCard({
  item,
  selected,
  dragging,
  onToggle,
  onDragStart,
  onDragEnd,
  onEdit,
  onPublishNow,
}: {
  item: CalendarItem;
  selected: boolean;
  dragging: boolean;
  onToggle(): void;
  onDragStart(): void;
  onDragEnd(): void;
  onEdit(): void;
  onPublishNow(): void;
}) {
  const { l } = useI18n();
  return (
    <div
      className={`calendar-unscheduled-card ${selected ? "selected" : ""} ${dragging ? "dragging" : ""}`}
      draggable
      onDragStart={(event) => {
        event.dataTransfer.setData("text/plain", itemKey(item));
        event.dataTransfer.effectAllowed = "move";
        onDragStart();
      }}
      onDragEnd={onDragEnd}
    >
      <input
        type="checkbox"
        checked={selected}
        onChange={onToggle}
        aria-label={l("Chọn video", "Select video", "选择视频")}
      />
      <Cover item={item} className="calendar-unscheduled-cover" />
      <button className="calendar-unscheduled-text" onClick={onEdit} title={l("Sửa mô tả", "Edit caption", "编辑文案")}>
        <span>{item.caption || l("(chưa có mô tả)", "(no caption)", "（无文案）")}</span>
        <small>
          <b className="mono">P{item.profile_id}</b> <PlatformList platforms={(item.enabled_platforms || []) as PlatformKey[]} />
        </small>
      </button>
      <button
        className="calendar-unscheduled-publish"
        onClick={onPublishNow}
        title={l("Đăng video này ngay", "Publish this video now", "立即发布此视频")}
      >
        <Send size={12} />
        {l("Đăng ngay", "Publish now", "立即发布")}
      </button>
    </div>
  );
}

/** One row of the day panel with every action for a video. */
export function DayRow({
  item,
  now,
  profileName,
  onPlay,
  onEditCaption,
  onEditSchedule,
  onPublishNow,
  onUnschedule,
}: {
  item: CalendarItem;
  now: number;
  profileName: string;
  onPlay(): void;
  onEditCaption(): void;
  onEditSchedule(): void;
  onPublishNow(): void;
  onUnschedule(): void;
}) {
  const { l } = useI18n();
  const directory = useProfileDirectory();
  const partial = partialFailure(item);
  const waiting = item.status === "scheduled" || item.status === "unscheduled";
  return (
    <div className="calendar-day-row">
      <button
        className="calendar-day-cover"
        onClick={onPlay}
        disabled={!item.media_available}
        title={l("Phát video", "Play video", "播放视频")}
      >
        <Cover item={item} className="calendar-day-cover-img" />
        {item.media_available && (
          <span className="calendar-day-play">
            <Play size={13} fill="currentColor" />
          </span>
        )}
      </button>
      <div className="calendar-day-body">
        <div className="calendar-day-top">
          <button
            className="calendar-day-time"
            disabled={!isScheduleEditable(item)}
            onClick={onEditSchedule}
            title={l("Sửa giờ đăng", "Edit publish time", "修改发布时间")}
          >
            <Clock3 size={13} />
            {timeLabel(item.scheduled_at) || "--:--"}
            {isScheduleEditable(item) && <Pencil size={11} />}
          </button>
          <span className="calendar-day-profile">
            <ProfileAvatar id={item.profile_id} name={profileName} avatar={directory[item.profile_id]?.avatar} size={18} />
            P{item.profile_id}
            {profileName ? ` · ${profileName}` : ""}
          </span>
          <PlatformMarks
            platforms={item.enabled_platforms || []}
            failedPlatforms={failedPlatforms(item)}
            results={item.platforms || {}}
            onlyEnabled
          />
          <StatusPill
            text={item.status === "scheduled" ? scheduledPillText(item, now, l) : jobLabel(item.status, l, 0, partial)}
            tone={jobTone(item.status, Boolean(partial))}
          />
        </div>
        <button
          className="calendar-day-caption"
          disabled={!isCaptionEditable(item)}
          onClick={onEditCaption}
          title={l("Bấm để sửa mô tả", "Click to edit the caption", "点击编辑文案")}
        >
          {item.caption || l("Tự tạo khi đăng", "Generated when published", "发布时自动生成")}
        </button>
        {item.last_error && !waiting && <small className="calendar-day-error">{item.last_error}</small>}
        {isScheduleEditable(item) && (
          <div className="calendar-day-actions">
            <button className="small-button publish-now-button" onClick={onPublishNow}>
              <Send size={13} />
              {l("Đăng ngay", "Publish now", "立即发布")}
            </button>
            {waiting && (
              <button className="small-button" onClick={onUnschedule}>
                <Undo2 size={13} />
                {l("Bỏ khỏi lịch", "Take off the calendar", "移出日程")}
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
