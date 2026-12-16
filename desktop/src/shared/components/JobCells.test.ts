import { describe, expect, it } from "vitest";
import {
  formatCountdown,
  friendlyJobError,
  isCaptionEditable,
  isRetryWaiting,
  isScheduleEditable,
  jobTone,
  orderQueueRows,
  partialFailure,
  queueGroup,
  scheduledPillText,
  scheduleSummary,
} from "./JobCells";

const job = (id: string, status: string, updated_at: string) => ({ id, status, updated_at });

describe("queue order", () => {
  it("puts the running video first, waiting ones in queue order, then finished ones newest first", () => {
    const rows = orderQueueRows([
      job("done-old", "completed", "2026-10-14T15:43:00"),
      job("waiting-late", "detected", "2026-10-14T15:46:02"),
      job("running", "uploading", "2026-10-14T15:44:31"),
      job("done-new", "completed", "2026-10-14T15:47:40"),
      job("waiting-early", "detected", "2026-10-14T15:44:47"),
      job("failed", "failed_upload", "2026-10-14T15:45:00"),
    ]);

    expect(rows.map((row) => row.id)).toEqual([
      "running",
      "waiting-early",
      "waiting-late",
      "done-new",
      "failed",
      "done-old",
    ]);
  });

  it("groups statuses", () => {
    expect(queueGroup({ status: "downloading" })).toBe("running");
    expect(queueGroup({ status: "caption_ready" })).toBe("waiting");
    expect(queueGroup({ status: "cancelled" })).toBe("finished");
    expect(queueGroup({ status: "failed_download" })).toBe("finished");
  });
});

describe("partial failure", () => {
  const platforms = (tiktok: string, youtube: string, facebook: string) => ({
    tiktok: { status: tiktok },
    youtube: { status: youtube },
    facebook: { status: facebook },
  });
  const enabled = ["tiktok", "youtube", "facebook"] as const;

  it("names the failed platform when others published", () => {
    expect(
      partialFailure({
        status: "failed_upload",
        enabled_platforms: [...enabled],
        platforms: platforms("success", "failed", "success"),
      }),
    ).toEqual({ failed: ["youtube"], total: 3 });
  });

  it("is not partial when everything failed or nothing published", () => {
    expect(
      partialFailure({
        status: "failed_upload",
        enabled_platforms: [...enabled],
        platforms: platforms("failed", "failed", "failed"),
      }),
    ).toBeNull();
    expect(
      partialFailure({
        status: "failed_upload",
        enabled_platforms: [...enabled],
        platforms: platforms("pending", "failed", "skipped"),
      }),
    ).toBeNull();
  });

  it("only applies to failed uploads", () => {
    expect(
      partialFailure({
        status: "completed",
        enabled_platforms: [...enabled],
        platforms: platforms("success", "failed", "success"),
      }),
    ).toBeNull();
  });
});

describe("retry waiting", () => {
  it("flags a waiting video that already has results from the last attempt", () => {
    expect(isRetryWaiting({ status: "detected", platforms: { tiktok: { status: "failed" } } })).toBe(true);
    expect(isRetryWaiting({ status: "detected", platforms: { tiktok: { status: "pending" } } })).toBe(false);
    expect(isRetryWaiting({ status: "detected", platforms: {} })).toBe(false);
    expect(isRetryWaiting({ status: "uploading", platforms: { tiktok: { status: "success" } } })).toBe(false);
  });
});

describe("scheduled videos and captions", () => {
  it("lists scheduled videos by their time, after the ones waiting for their turn", () => {
    const rows = orderQueueRows([
      { id: "later", status: "scheduled", updated_at: "2026-10-14T20:36:00", scheduled_at: "2026-10-18T10:00:00Z" },
      { id: "finished", status: "completed", updated_at: "2026-10-14T21:00:00" },
      { id: "sooner", status: "scheduled", updated_at: "2026-10-14T20:37:00", scheduled_at: "2026-10-16T10:00:00Z" },
      { id: "waiting", status: "detected", updated_at: "2026-10-14T22:00:00" },
    ]);

    expect(rows.map((row) => row.id)).toEqual(["waiting", "sooner", "later", "finished"]);
    expect(queueGroup({ status: "scheduled" })).toBe("scheduled");
  });

  it("allows caption edits until the video is publishing or finished", () => {
    expect(isCaptionEditable({ status: "scheduled", active: false })).toBe(true);
    expect(isCaptionEditable({ status: "failed_upload", active: false })).toBe(true);
    expect(isCaptionEditable({ status: "uploading", active: true })).toBe(false);
    expect(isCaptionEditable({ status: "completed", active: false })).toBe(false);
    expect(isCaptionEditable({ status: "detected", active: true })).toBe(false);
  });
});

describe("status tones", () => {
  it("maps queue states to visual tones", () => {
    expect(jobTone("completed")).toBe("success");
    expect(jobTone("failed_upload")).toBe("danger");
    expect(jobTone("failed_upload", true)).toBe("warning");
    expect(jobTone("uploading")).toBe("info");
    expect(jobTone("scheduled")).toBe("info");
    expect(jobTone("detected")).toBe("warning");
  });
});

describe("scheduled countdown", () => {
  const l = (vi: string) => vi;
  const now = Date.parse("2026-10-14T13:00:00Z");

  it("counts down in days and hours, hours and minutes, then minutes", () => {
    expect(formatCountdown("2026-10-16T09:00:00Z", now, l)).toBe("1 ngày 20 giờ");
    expect(formatCountdown("2026-10-17T13:00:00Z", now, l)).toBe("3 ngày");
    expect(formatCountdown("2026-10-14T18:12:00Z", now, l)).toBe("5 giờ 12 phút");
    expect(formatCountdown("2026-10-14T14:00:00Z", now, l)).toBe("1 giờ");
    expect(formatCountdown("2026-10-14T13:12:30Z", now, l)).toBe("12 phút");
  });

  it("says it is starting soon when the time has come", () => {
    expect(formatCountdown("2026-10-14T12:59:00Z", now, l)).toBe("sắp đến giờ");
    expect(formatCountdown("2026-10-14T13:00:30Z", now, l)).toBe("sắp đến giờ");
    expect(formatCountdown(undefined, now, l)).toBe("");
  });

  it("builds the status text", () => {
    expect(scheduledPillText({ scheduled_at: "2026-10-16T09:00:00Z" }, now, l)).toBe("Hẹn giờ · Còn 1 ngày 20 giờ");
    expect(scheduledPillText({}, now, l)).toBe("Hẹn giờ");
  });

  it("lets only waiting or failed videos change their time", () => {
    expect(isScheduleEditable({ status: "scheduled", active: false })).toBe(true);
    expect(isScheduleEditable({ status: "failed_upload", active: false })).toBe(true);
    expect(isScheduleEditable({ status: "uploading", active: true })).toBe(false);
    expect(isScheduleEditable({ status: "completed", active: false })).toBe(false);
  });
});

describe("schedule summary", () => {
  const now = Date.parse("2026-10-14T13:00:00Z");

  it("finds the next time and the videos already past due", () => {
    const summary = scheduleSummary(
      [
        { status: "scheduled", scheduled_at: "2026-10-14T10:00:00Z" },
        { status: "scheduled", scheduled_at: "2026-10-18T10:00:00Z" },
        { status: "scheduled", scheduled_at: "2026-10-16T10:00:00Z" },
        { status: "completed", scheduled_at: "2026-10-15T10:00:00Z" },
        { status: "scheduled", scheduled_at: "2026-10-15T10:00:00Z", active: true },
      ],
      now,
    );

    expect(summary).toEqual({ scheduled: 3, overdue: 1, next: "2026-10-16T10:00:00.000Z" });
  });

  it("is empty without scheduled videos", () => {
    expect(scheduleSummary([{ status: "completed" }], now)).toEqual({ scheduled: 0, overdue: 0, next: "" });
  });
});

describe("friendlyJobError", () => {
  const vi = (text: string) => text;

  it("explains a locked job file instead of showing the Windows error", () => {
    const raw = String.raw`[WinError 5] Access is denied: 'C:\DYNA\Dyna Tool\runtime\state\video_jobs.json.tmp' -> 'C:\DYNA\Dyna Tool\runtime\state\video_jobs.json'`;
    expect(friendlyJobError(raw, vi)).toBe("Không lưu được trạng thái (file đang bị khóa). Bấm Thử lại.");
  });

  it("drops the error code and folder from other errors", () => {
    expect(friendlyJobError(String.raw`[WinError 2] Not found: 'C:\videos\clip.mp4'`, vi)).toBe("Not found: clip.mp4");
  });

  it("keeps an ordinary message as it is", () => {
    expect(friendlyJobError("Hết phiên đăng nhập", vi)).toBe("Hết phiên đăng nhập");
    expect(friendlyJobError("", vi)).toBe("");
  });
});
