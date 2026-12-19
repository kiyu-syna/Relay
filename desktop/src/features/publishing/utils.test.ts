import { describe, expect, it } from "vitest";
import type { Job } from "../../shared/types";
import { buildRandomSchedule, directoryName, fileName, parseScheduleTimes, publishedAt, sourceFileName } from "./utils";

describe("publishing utilities", () => {
  it("normalizes and sorts valid schedule times", () => {
    expect(parseScheduleTimes("19:00, 09:00; 19:00 25:00 9:00")).toEqual(["09:00", "19:00"]);
  });

  it("creates random daily times inside the requested range", () => {
    const values = buildRandomSchedule(5, "2030-01-02", 2, "09:00", "10:00", {
      now: new Date("2030-01-01T00:00:00").getTime(),
      random: () => 0.42,
    });

    expect(values).toHaveLength(5);
    expect(
      values.every((value) => {
        const time = value.slice(11, 16);
        return time >= "09:00" && time <= "10:00";
      }),
    ).toBe(true);
    const counts = values.reduce<Record<string, number>>((result, value) => {
      result[value.slice(0, 10)] = (result[value.slice(0, 10)] || 0) + 1;
      return result;
    }, {});
    expect(Math.max(...Object.values(counts))).toBeLessThanOrEqual(2);
  });

  it("skips days between random publishing days when a day interval is set", () => {
    const values = buildRandomSchedule(4, "2030-01-02", 1, "09:00", "10:00", {
      now: new Date("2030-01-01T00:00:00").getTime(),
      random: () => 0.3,
      dayInterval: 2,
    });

    expect(values.map((value) => value.slice(0, 10))).toEqual(["2030-01-02", "2030-01-04", "2030-01-06", "2030-01-08"]);
  });

  it("separates Windows file paths", () => {
    expect(fileName("C:\\videos\\clip.mp4")).toBe("clip.mp4");
    expect(directoryName("C:\\videos\\clip.mp4")).toBe("C:\\videos");
  });

  it("prefers the source filename embedded in a job label", () => {
    const job = { source_label: "TikTok · clip.mp4", video_id: "123" } as Job;
    expect(sourceFileName(job)).toBe("clip.mp4");
  });

  it("shows the last successful post time only for completed jobs", () => {
    const job = {
      status: "completed",
      updated_at: "2026-12-19T17:45:00",
      platforms: {
        instagram: { status: "success", updated_at: "2026-12-19T17:40:00" },
        tiktok: { status: "success", updated_at: "2026-12-19T17:35:00" },
        youtube: { status: "skipped", updated_at: "2026-12-19T17:42:00" },
      },
    };
    expect(publishedAt(job)).toBe("2026-12-19T17:40:00");
    expect(publishedAt({ ...job, status: "failed_upload" })).toBeUndefined();
    expect(publishedAt({ ...job, platforms: undefined })).toBe(job.updated_at);
  });
});
