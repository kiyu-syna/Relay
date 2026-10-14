import type { Job, PlatformKey } from "./index";

/** A Publish Center video as the calendar sees it (same shape as a queue job). */
export type CalendarItem = Job & {
  scheduled_at: string;
  caption: string;
  batch_name: string;
};

export type CalendarProfile = {
  name: string;
  daily_limits: Record<PlatformKey, number>;
  min_gaps: Record<PlatformKey, number>;
  publish_hours: string[];
  enabled_platforms: PlatformKey[];
};

export type CalendarOverview = {
  items: CalendarItem[];
  unscheduled: CalendarItem[];
  profiles: Record<string, CalendarProfile>;
};

export type CalendarWarning = {
  type: string;
  profile_id: string;
  date: string;
  count: number;
  limit: number;
  message: string;
};

export type CalendarMove = {
  profile_id: string;
  video_id: string;
  /** ISO time, or null to take the video off the calendar. */
  scheduled_at: string | null;
};

export type CalendarMoveResult = {
  applied: boolean;
  warnings: CalendarWarning[];
  moved: CalendarItem[];
};

export type PlanAssignment = {
  profile_id: string;
  video_id: string;
  scheduled_at: string;
  local_date: string;
};

export type CalendarPlan = {
  assignments: PlanAssignment[];
  unplaced: Array<{ profile_id: string; video_id: string }>;
  warnings: string[];
};
