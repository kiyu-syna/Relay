import { describe, expect, it } from "vitest";
import type { CalendarItem, CalendarProfile } from "../../shared/types/calendar";
import {
  daysCovered,
  dayKey,
  dayLoad,
  gridRange,
  groupByDay,
  monthGrid,
  timeForDrop,
  timeLabel,
} from "./calendarModel";

const profile: CalendarProfile = {
  name: "Creator",
  daily_limits: { tiktok: 2, facebook: 0, youtube: 0 },
  min_gaps: { tiktok: 0, facebook: 0, youtube: 0 },
  publish_hours: ["19:30"],
  enabled_platforms: ["tiktok"],
};
const profiles = { "1": profile };

function item(video_id: string, scheduled_at: string, extra: Partial<CalendarItem> = {}): CalendarItem {
  return {
    profile_id: "1",
    video_id,
    status: "scheduled",
    scheduled_at,
    caption: "",
    batch_name: "",
    enabled_platforms: ["tiktok"],
    ...extra,
  } as CalendarItem;
}

describe("month grid", () => {
  it("has six Monday-first weeks that contain the whole month", () => {
    const days = monthGrid(2026, 9); // October 2026 starts on a Thursday
    expect(days).toHaveLength(42);
    expect(dayKey(days[0])).toBe("2026-09-28");
    expect(days[0].getDay()).toBe(1);
    expect(days.map(dayKey)).toContain("2026-10-31");
  });

  it("starts on the 1st when the month begins on a Monday", () => {
    expect(dayKey(monthGrid(2026, 5)[0])).toBe("2026-06-01");
  });

  it("gives an ISO range for the whole grid", () => {
    const range = gridRange(2026, 9);
    expect(new Date(range.start).getTime()).toBeLessThan(new Date(range.end).getTime());
  });
});

describe("grouping", () => {
  it("groups by local day and sorts by time", () => {
    const groups = groupByDay([
      item("b", new Date(2026, 9, 16, 19, 0).toISOString()),
      item("a", new Date(2026, 9, 16, 9, 0).toISOString()),
      item("c", new Date(2026, 9, 17, 8, 0).toISOString()),
    ]);

    expect([...groups.keys()]).toEqual(["2026-10-16", "2026-10-17"]);
    expect(groups.get("2026-10-16")?.map((entry) => entry.video_id)).toEqual(["a", "b"]);
    expect(timeLabel(new Date(2026, 9, 16, 9, 5).toISOString())).toBe("09:05");
  });
});

describe("dropping a video on a day", () => {
  const now = new Date(2026, 9, 14, 20, 0);

  it("keeps the time of day of a scheduled video", () => {
    const when = timeForDrop(
      item("a", new Date(2026, 9, 16, 12, 30).toISOString()),
      new Date(2026, 9, 20),
      profiles,
      now,
    );
    expect(timeLabel(when as string)).toBe("12:30");
    expect(dayKey(new Date(when as string))).toBe("2026-10-20");
  });

  it("uses the profile's first default hour for an unscheduled video", () => {
    const when = timeForDrop({ profile_id: "1" }, new Date(2026, 9, 20), profiles, now);
    expect(timeLabel(when as string)).toBe("19:30");
  });

  it("refuses days that are over", () => {
    expect(timeForDrop({ profile_id: "1" }, new Date(2026, 9, 13), profiles, now)).toBeNull();
  });

  it("moves a passed time on today to the next free step after the lead", () => {
    const when = timeForDrop(
      item("a", new Date(2026, 9, 16, 9, 0).toISOString()),
      new Date(2026, 9, 14),
      profiles,
      now,
    );
    expect(timeLabel(when as string)).toBe("20:05");
  });

  it("refuses today when nothing is left of it", () => {
    const late = new Date(2026, 9, 14, 23, 58);
    expect(timeForDrop({ profile_id: "1" }, new Date(2026, 9, 14), profiles, late)).toBeNull();
  });
});

describe("daily load", () => {
  it("flags a profile that is over its daily limit", () => {
    const day = new Date(2026, 9, 16, 10, 0).toISOString();
    expect(dayLoad([item("a", day), item("b", day)], profiles)).toEqual({ count: 2, over: false, limit: 2 });
    expect(dayLoad([item("a", day), item("b", day), item("c", day)], profiles)).toMatchObject({ over: true });
    expect(dayLoad([item("a", day)], {})).toEqual({ count: 1, over: false, limit: 0 });
  });
});

describe("days covered", () => {
  const now = new Date(2026, 9, 14, 12, 0);

  it("counts days from today to the last scheduled video", () => {
    expect(daysCovered([item("a", new Date(2026, 9, 16, 10).toISOString())], now)).toBe(3);
    expect(daysCovered([], now)).toBe(0);
    expect(daysCovered([item("a", new Date(2026, 9, 10, 10).toISOString())], now)).toBe(0);
    expect(daysCovered([item("a", new Date(2026, 9, 16, 10).toISOString(), { status: "completed" })], now)).toBe(0);
  });
});
