import { describe, expect, it } from "vitest";
import { isRetryWaiting, orderQueueRows, partialFailure, queueGroup } from "./VideoQueueSection";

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
