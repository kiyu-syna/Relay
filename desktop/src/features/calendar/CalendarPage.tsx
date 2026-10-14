import { CalendarPlus, ChevronLeft, ChevronRight, CircleAlert, Clock3, FilePlus2, X } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { formatDateTime, request } from "../../shared/api/client";
import { EmptyState, Section } from "../../shared/components/Common";
import {
  CaptionEditDialog,
  ScheduleEditDialog,
  VideoPlayerDialog,
  formatCountdown,
  useNow,
} from "../../shared/components/JobCells";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type {
  CalendarItem,
  CalendarMove,
  CalendarMoveResult,
  CalendarOverview,
  PlanAssignment,
} from "../../shared/types/calendar";
import AutoPlanDialog from "./AutoPlanDialog";
import NewJobDialog from "./NewJobDialog";
import { CalendarCard, DayRow, UnscheduledCard } from "./CalendarCards";
import {
  daysCovered,
  dayKey,
  dayLoad,
  groupByDay,
  gridRange,
  itemKey,
  monthGrid,
  moveFor,
  parseDayKey,
  startOfDay,
} from "./calendarModel";
import "./calendar.css";

const MAX_CARDS_PER_DAY = 3;

export default function CalendarPage() {
  const { l } = useI18n();
  const now = useNow(30_000);
  const today = useMemo(() => startOfDay(new Date(now)), [now]);
  const [cursor, setCursor] = useState(() => ({ year: new Date().getFullYear(), month: new Date().getMonth() }));
  const [profileFilter, setProfileFilter] = useState<string[]>([]);
  const [selectedDay, setSelectedDay] = useState("");
  const [selection, setSelection] = useState<string[]>([]);
  const [dragKey, setDragKey] = useState("");
  const [dropDay, setDropDay] = useState("");
  const [preview, setPreview] = useState<PlanAssignment[]>([]);
  const [planOpen, setPlanOpen] = useState(false);
  const [editingCaption, setEditingCaption] = useState<CalendarItem | null>(null);
  const [rescheduling, setRescheduling] = useState<CalendarItem | null>(null);
  const [playing, setPlaying] = useState<CalendarItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [newJob, setNewJob] = useState<{ day: Date | null } | null>(null);

  const range = useMemo(() => gridRange(cursor.year, cursor.month), [cursor]);
  const overview = usePolling<CalendarOverview>(
    `/api/calendar?start=${encodeURIComponent(range.start)}&end=${encodeURIComponent(range.end)}`,
    8000,
  );
  const data = overview.data;
  const profiles = useMemo(() => data?.profiles || {}, [data?.profiles]);
  const profileIds = Object.keys(profiles);
  const visible = useCallback(
    (item: { profile_id: string }) => !profileFilter.length || profileFilter.includes(item.profile_id),
    [profileFilter],
  );
  const items = useMemo(() => (data?.items || []).filter(visible), [data?.items, visible]);
  const unscheduled = useMemo(() => (data?.unscheduled || []).filter(visible), [data?.unscheduled, visible]);
  const byDay = useMemo(() => groupByDay(items), [items]);
  const byKey = useMemo(
    () => new Map([...(data?.items || []), ...(data?.unscheduled || [])].map((item) => [itemKey(item), item])),
    [data],
  );
  const ghosts = useMemo(() => {
    const ghostItems = preview
      .map((entry) => {
        const base = byKey.get(itemKey(entry));
        return base ? ({ ...base, scheduled_at: entry.scheduled_at, status: "scheduled" } as CalendarItem) : null;
      })
      .filter((entry): entry is CalendarItem => entry !== null);
    return groupByDay(ghostItems);
  }, [preview, byKey]);
  const selectedVideos = useMemo(
    () => unscheduled.filter((item) => selection.includes(itemKey(item))),
    [unscheduled, selection],
  );
  const covered = daysCovered(data?.items || [], new Date(now));
  // A profile that has used the calendar but has three days or fewer left (or none) needs videos.
  const runningOut = useMemo(
    () =>
      Object.keys(profiles)
        .map((id) => {
          const own = (data?.items || []).filter((item) => item.profile_id === id);
          return { id, days: daysCovered(own, new Date(now)), used: own.length > 0 };
        })
        .filter(({ days, used }) => used && days <= 3)
        .filter(({ id }) => !profileFilter.length || profileFilter.includes(id)),
    [profiles, data?.items, now, profileFilter],
  );
  const days = useMemo(() => monthGrid(cursor.year, cursor.month), [cursor]);
  const monthTitle = new Date(cursor.year, cursor.month, 1).toLocaleDateString(document.documentElement.lang || "vi", {
    month: "long",
    year: "numeric",
  });

  function shiftMonth(delta: number) {
    const next = new Date(cursor.year, cursor.month + delta, 1);
    setCursor({ year: next.getFullYear(), month: next.getMonth() });
  }

  function toggleProfile(id: string) {
    setProfileFilter((current) => (current.includes(id) ? current.filter((value) => value !== id) : [...current, id]));
  }

  async function sendMoves(moves: CalendarMove[]) {
    if (!moves.length) return;
    setBusy(true);
    setError("");
    try {
      let result = await request<CalendarMoveResult>("/api/calendar/move", { method: "POST", body: { moves } });
      if (!result.applied && result.warnings.length) {
        const text = result.warnings.map((warning) => warning.message).join("\n");
        if (!window.confirm(`${text}\n\n${l("Vẫn đổi lịch?", "Change the schedule anyway?", "仍要修改排期吗？")}`))
          return;
        result = await request<CalendarMoveResult>("/api/calendar/move", {
          method: "POST",
          body: { moves, allow_over_limit: true },
        });
      }
      await overview.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  function dropOn(day: Date) {
    const key = dragKey;
    setDragKey("");
    setDropDay("");
    const item = byKey.get(key);
    if (!item) return;
    const move = moveFor(item, day, profiles, new Date());
    if (!move) {
      setError(
        l(
          "Không thể đặt lịch vào ngày đã qua hoặc khi hôm nay không còn đủ thời gian.",
          "Cannot schedule on a day that is over or when too little of today is left.",
          "无法排到已过去的日期，或今天剩余时间不足。",
        ),
      );
      return;
    }
    void sendMoves([move]);
  }

  async function publishNow(item: CalendarItem) {
    if (!window.confirm(l("Đăng video này ngay bây giờ?", "Publish this video right now?", "现在立即发布这个视频吗？")))
      return;
    setBusy(true);
    setError("");
    try {
      await request("/api/publisher/jobs/schedule", {
        method: "POST",
        body: { profile_id: item.profile_id, video_id: item.video_id, publish_now: true },
      });
      await overview.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  function toggleSelect(item: CalendarItem) {
    const key = itemKey(item);
    setSelection((current) => (current.includes(key) ? current.filter((value) => value !== key) : [...current, key]));
  }

  const dayItems = selectedDay ? byDay.get(selectedDay) || [] : [];
  const weekdayNames = [
    l("T2", "Mon", "周一"),
    l("T3", "Tue", "周二"),
    l("T4", "Wed", "周三"),
    l("T5", "Thu", "周四"),
    l("T6", "Fri", "周五"),
    l("T7", "Sat", "周六"),
    l("CN", "Sun", "周日"),
  ];
  const noContent = !overview.loading && !items.length && !unscheduled.length;

  return (
    <div className="calendar-page">
      <Section
        title={l("Lịch đăng", "Publish calendar", "发布日历")}
        action={
          <div className="calendar-toolbar">
            <button
              className="icon-button"
              onClick={() => shiftMonth(-1)}
              title={l("Tháng trước", "Previous month", "上个月")}
            >
              <ChevronLeft size={16} />
            </button>
            <strong className="calendar-month-title">{monthTitle}</strong>
            <button
              className="icon-button"
              onClick={() => shiftMonth(1)}
              title={l("Tháng sau", "Next month", "下个月")}
            >
              <ChevronRight size={16} />
            </button>
            <button
              className="small-button"
              onClick={() => setCursor({ year: new Date().getFullYear(), month: new Date().getMonth() })}
            >
              {l("Hôm nay", "Today", "今天")}
            </button>
          </div>
        }
      >
        <div className="calendar-filters">
          {profileIds.length > 1 && (
            <>
              <span>{l("Hồ sơ:", "Profiles:", "配置文件：")}</span>
              {profileIds.map((id) => (
                <button
                  key={id}
                  className={`calendar-chip ${!profileFilter.length || profileFilter.includes(id) ? "on" : ""}`}
                  onClick={() => toggleProfile(id)}
                >
                  P{id} · {profiles[id].name}
                </button>
              ))}
            </>
          )}
          <span className="calendar-coverage">
            {covered > 0
              ? l(
                  `Lịch đã xếp tới ${covered} ngày nữa.`,
                  `Scheduled for the next ${covered} days.`,
                  `已排期至未来 ${covered} 天。`,
                )
              : l("Chưa có video nào được hẹn giờ.", "Nothing is scheduled yet.", "尚无已定时的视频。")}
          </span>
        </div>
        {runningOut.map(({ id, days }) => (
          <div className="calendar-banner warning" key={id}>
            <CircleAlert size={15} />
            {days > 0
              ? l(
                  `Hồ sơ P${id} · ${profiles[id]?.name} sắp hết lịch: chỉ còn ${days} ngày có video. Thêm video hoặc dùng "Tự xếp lịch".`,
                  `Profile P${id} · ${profiles[id]?.name} is running out: only ${days} days have videos. Add videos or use "Auto-schedule".`,
                  `配置文件 P${id} · ${profiles[id]?.name} 即将用完：仅剩 ${days} 天有视频。请添加视频或使用“自动排期”。`,
                )
              : l(
                  `Hồ sơ P${id} · ${profiles[id]?.name} đã hết lịch: không còn video nào hẹn giờ.`,
                  `Profile P${id} · ${profiles[id]?.name} has nothing scheduled any more.`,
                  `配置文件 P${id} · ${profiles[id]?.name} 已无定时视频。`,
                )}
          </div>
        ))}
        {notice && (
          <div className="calendar-banner success" role="status">
            <Clock3 size={15} />
            <span>{notice}</span>
            <button className="icon-button" onClick={() => setNotice("")} title={l("Đóng", "Close", "关闭")}>
              <X size={14} />
            </button>
          </div>
        )}
        {error && (
          <div className="calendar-banner danger" role="alert">
            <CircleAlert size={15} />
            <span>{error}</span>
            <button className="icon-button" onClick={() => setError("")} title={l("Đóng", "Close", "关闭")}>
              <X size={14} />
            </button>
          </div>
        )}
        {overview.error && !data ? (
          <EmptyState error message={overview.error} />
        ) : (
          <div className={`calendar-layout ${selectedDay ? "with-panel" : ""}`}>
            <aside className="calendar-unscheduled">
              <header>
                <strong>
                  {l("Chưa xếp lịch", "Unscheduled", "未排期")} · {unscheduled.length}
                </strong>
                {unscheduled.length > 0 && (
                  <button
                    className="small-button"
                    onClick={() =>
                      setSelection(
                        selectedVideos.length === unscheduled.length ? [] : unscheduled.map((item) => itemKey(item)),
                      )
                    }
                  >
                    {selectedVideos.length === unscheduled.length
                      ? l("Bỏ chọn", "Clear", "取消选择")
                      : l("Chọn tất cả", "Select all", "全选")}
                  </button>
                )}
              </header>
              {unscheduled.length === 0 ? (
                <p className="calendar-empty-note">
                  {l(
                    'Chưa có video nào chờ. Khi tạo tác vụ ở Trung tâm đăng, chọn "Đưa vào kho chờ xếp lịch" để video nằm ở đây.',
                    'Nothing waiting. When creating jobs in the Publish Center choose "Put in the unscheduled list" to see videos here.',
                    "暂无等待排期的视频。在发布中心创建任务时选择“放入待排期列表”即可在此看到。",
                  )}
                </p>
              ) : (
                <>
                  <button
                    className="primary-button calendar-plan-button"
                    disabled={busy}
                    onClick={() => setPlanOpen(true)}
                  >
                    <CalendarPlus size={14} />
                    {l(
                      `Tự xếp lịch (${selectedVideos.length || unscheduled.length})`,
                      `Auto-schedule (${selectedVideos.length || unscheduled.length})`,
                      `自动排期（${selectedVideos.length || unscheduled.length}）`,
                    )}
                  </button>
                  <div
                    className={`calendar-unscheduled-list ${dropDay === "unscheduled" ? "drop-target" : ""}`}
                    onDragOver={(event) => {
                      if (!dragKey) return;
                      event.preventDefault();
                      setDropDay("unscheduled");
                    }}
                    onDragLeave={() => setDropDay("")}
                    onDrop={(event) => {
                      event.preventDefault();
                      const item = byKey.get(dragKey);
                      setDragKey("");
                      setDropDay("");
                      if (item && item.status === "scheduled") {
                        void sendMoves([{ profile_id: item.profile_id, video_id: item.video_id, scheduled_at: null }]);
                      }
                    }}
                  >
                    {unscheduled.map((item) => (
                      <UnscheduledCard
                        key={itemKey(item)}
                        item={item}
                        selected={selection.includes(itemKey(item))}
                        dragging={dragKey === itemKey(item)}
                        onToggle={() => toggleSelect(item)}
                        onDragStart={() => setDragKey(itemKey(item))}
                        onDragEnd={() => {
                          setDragKey("");
                          setDropDay("");
                        }}
                        onEdit={() => setEditingCaption(item)}
                        onPublishNow={() => void publishNow(item)}
                      />
                    ))}
                  </div>
                  <p className="calendar-empty-note">
                    {l(
                      "Kéo video vào một ngày trên lịch. Kéo video đã hẹn giờ về đây để bỏ lịch.",
                      "Drag a video onto a day. Drag a scheduled video back here to take it off.",
                      "把视频拖到某一天。把已定时的视频拖回此处可取消排期。",
                    )}
                  </p>
                </>
              )}
            </aside>

            <div className="calendar-main">
              <div className="calendar-weekdays">
                {weekdayNames.map((name) => (
                  <span key={name}>{name}</span>
                ))}
              </div>
              <div className="calendar-grid">
                {days.map((day) => {
                  const key = dayKey(day);
                  const list = byDay.get(key) || [];
                  const ghostList = ghosts.get(key) || [];
                  const load = dayLoad([...list, ...ghostList], profiles);
                  const isPast = day.getTime() < today.getTime();
                  const shown = [...list, ...ghostList].slice(0, MAX_CARDS_PER_DAY);
                  const more = list.length + ghostList.length - shown.length;
                  const className = [
                    "calendar-cell",
                    day.getMonth() !== cursor.month ? "other-month" : "",
                    day.getTime() === today.getTime() ? "today" : "",
                    isPast ? "past" : "",
                    dropDay === key ? "drop-target" : "",
                    load.over ? "over" : "",
                    selectedDay === key ? "selected" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");
                  return (
                    <div
                      key={key}
                      className={className}
                      title={
                        isPast
                          ? undefined
                          : l("Bấm vào ngày để tạo tác vụ", "Click the day to create a job", "点击日期创建任务")
                      }
                      onClick={() => {
                        // A day that is over can only be looked at; any other day creates a job.
                        if (isPast) setSelectedDay(selectedDay === key && list.length ? "" : list.length ? key : "");
                        else setNewJob({ day });
                      }}
                      onDragOver={(event) => {
                        if (!dragKey || isPast) return;
                        event.preventDefault();
                        setDropDay(key);
                      }}
                      onDragLeave={() => setDropDay((current) => (current === key ? "" : current))}
                      onDrop={(event) => {
                        event.preventDefault();
                        dropOn(parseDayKey(key));
                      }}
                    >
                      <div className="calendar-cell-head">
                        <span className="calendar-day-number">{day.getDate()}</span>
                        {load.count > 0 && (
                          <span
                            className={`calendar-load ${load.over ? "over" : ""}`}
                            title={
                              load.limit
                                ? l(
                                    `Giới hạn ${load.limit} video/ngày`,
                                    `Limit ${load.limit} videos/day`,
                                    `每日上限 ${load.limit}`,
                                  )
                                : undefined
                            }
                          >
                            {load.limit ? `${load.count}/${load.limit}` : load.count}
                          </span>
                        )}
                      </div>
                      <div className="calendar-cell-body">
                        {shown.map((item, index) => (
                          <CalendarCard
                            key={`${itemKey(item)}:${index}`}
                            item={item}
                            ghost={index >= list.length}
                            dragging={dragKey === itemKey(item)}
                            onDragStart={() => setDragKey(itemKey(item))}
                            onDragEnd={() => {
                              setDragKey("");
                              setDropDay("");
                            }}
                            onOpen={() => setSelectedDay(key)}
                          />
                        ))}
                        {more > 0 && (
                          <button
                            className="calendar-more"
                            onClick={(event) => {
                              event.stopPropagation();
                              setSelectedDay(key);
                            }}
                          >
                            +{more}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              {noContent && (
                <p className="calendar-empty-note center">
                  {l(
                    "Chưa có video nào trên lịch. Tạo tác vụ có hẹn giờ ở Trung tâm đăng để thấy chúng ở đây.",
                    "No videos on the calendar yet. Create jobs with a schedule in the Publish Center to see them here.",
                    "日历上暂无视频。在发布中心创建带排期的任务即可在此看到。",
                  )}
                </p>
              )}
            </div>

            {selectedDay && (
              <aside className="calendar-day-panel">
                <header>
                  <strong>
                    {parseDayKey(selectedDay).toLocaleDateString(document.documentElement.lang || "vi", {
                      weekday: "long",
                      day: "2-digit",
                      month: "2-digit",
                    })}
                  </strong>
                  <button className="icon-button" onClick={() => setSelectedDay("")} title={l("Đóng", "Close", "关闭")}>
                    <X size={16} />
                  </button>
                </header>
                {parseDayKey(selectedDay).getTime() >= today.getTime() && (
                  <button
                    className="small-button calendar-day-add"
                    onClick={() => setNewJob({ day: parseDayKey(selectedDay) })}
                  >
                    <FilePlus2 size={13} />
                    {l("Tạo tác vụ cho ngày này", "New job for this day", "为这一天新建任务")}
                  </button>
                )}
                {dayItems.length === 0 ? (
                  <p className="calendar-empty-note">
                    {l("Không có video nào ngày này.", "No videos on this day.", "这天没有视频。")}
                  </p>
                ) : (
                  <div className="calendar-day-list">
                    {dayItems.map((item) => (
                      <DayRow
                        key={itemKey(item)}
                        item={item}
                        now={now}
                        profileName={profiles[item.profile_id]?.name || ""}
                        onPlay={() => setPlaying(item)}
                        onEditCaption={() => setEditingCaption(item)}
                        onEditSchedule={() => setRescheduling(item)}
                        onPublishNow={() => void publishNow(item)}
                        onUnschedule={() =>
                          void sendMoves([{ profile_id: item.profile_id, video_id: item.video_id, scheduled_at: null }])
                        }
                      />
                    ))}
                  </div>
                )}
                {dayItems.some((item) => item.status === "scheduled") && (
                  <p className="calendar-day-hint">
                    <Clock3 size={12} />
                    {l("Video kế tiếp còn", "Next video in", "下一个视频还有")}{" "}
                    {formatCountdown(dayItems.find((item) => item.status === "scheduled")?.scheduled_at, now, l)}
                    {" · "}
                    {formatDateTime(dayItems.find((item) => item.status === "scheduled")?.scheduled_at)}
                  </p>
                )}
              </aside>
            )}
          </div>
        )}
      </Section>

      {planOpen && (
        <AutoPlanDialog
          videos={selectedVideos.length ? selectedVideos : unscheduled}
          profiles={profiles}
          onPreview={setPreview}
          onClose={() => {
            setPlanOpen(false);
            setPreview([]);
          }}
          onApplied={async () => {
            setSelection([]);
            await overview.refresh();
          }}
        />
      )}
      {newJob && (
        <NewJobDialog
          profiles={profiles}
          initialDay={newJob.day}
          onClose={() => setNewJob(null)}
          onCreated={async (message) => {
            setNotice(message);
            await overview.refresh();
          }}
        />
      )}
      {editingCaption && (
        <CaptionEditDialog
          job={editingCaption}
          onClose={() => setEditingCaption(null)}
          onSaved={async () => void (await overview.refresh())}
        />
      )}
      {rescheduling && (
        <ScheduleEditDialog
          job={rescheduling}
          onClose={() => setRescheduling(null)}
          onSaved={async () => void (await overview.refresh())}
        />
      )}
      {playing && (
        <VideoPlayerDialog job={playing} onClose={() => setPlaying(null)} onOpenLink={() => setPlaying(null)} />
      )}
    </div>
  );
}
