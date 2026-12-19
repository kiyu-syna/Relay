import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "../../../shared/api/client";
import { usePolling } from "../../../shared/hooks/usePolling";
import type { Job } from "../../../shared/types";
import { usePublishQueue } from "./usePublishQueue";

vi.mock("../../../shared/api/client", () => ({ request: vi.fn() }));
vi.mock("../../../shared/hooks/usePolling", () => ({ usePolling: vi.fn() }));

const requestMock = vi.mocked(request);
const pollingMock = vi.mocked(usePolling);
const refresh = vi.fn().mockResolvedValue(undefined);
const job = {
  profile_id: "1",
  video_id: "video-1",
  status: "failed_upload",
} as Job;

function deferredDeletion() {
  let resolve!: (value: { ok: boolean }) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<{ ok: boolean }>((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}

describe("usePublishQueue", () => {
  beforeEach(() => {
    requestMock.mockReset();
    refresh.mockReset().mockResolvedValue(undefined);
    pollingMock.mockReturnValue({
      data: { jobs: [job], total: 1 },
      error: "",
      loading: false,
      refresh,
      setData: vi.fn(),
    });
  });

  it("retries a failed job and refreshes the queue", async () => {
    requestMock.mockResolvedValue({ ok: true });
    const { result } = renderHook(() => {
      const [, setMessage] = useState("");
      const [, setError] = useState("");
      return usePublishQueue({ l: (_vi, en) => en, setMessage, setError });
    });

    await act(async () => result.current.jobAction("retry", job));

    expect(requestMock).toHaveBeenCalledWith("/api/publisher/jobs/retry", {
      method: "POST",
      body: { profile_id: "1", video_id: "video-1" },
    });
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("hides a deleted row before the request completes and keeps it hidden through a stale refresh", async () => {
    const deletion = deferredDeletion();
    requestMock.mockReturnValue(deletion.promise);
    const { result, rerender } = renderHook(() => {
      const [, setMessage] = useState("");
      const [, setError] = useState("");
      return usePublishQueue({ l: (_vi, en) => en, setMessage, setError });
    });
    let action!: Promise<void>;
    act(() => {
      action = result.current.jobAction("delete", job);
    });
    expect(result.current.jobs.data).toEqual({ jobs: [], total: 0 });
    expect(result.current.deletePending).toBe(true);
    expect(refresh).not.toHaveBeenCalled();
    await act(async () => {
      deletion.resolve({ ok: true });
      await action;
    });
    rerender();
    expect(result.current.jobs.data).toEqual({ jobs: [], total: 0 });
    expect(result.current.deletePending).toBe(false);
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("restores the row and exposes its error if deletion fails", async () => {
    const deletion = deferredDeletion();
    requestMock.mockReturnValue(deletion.promise);
    const { result } = renderHook(() => {
      const [, setMessage] = useState("");
      const [, setError] = useState("");
      return usePublishQueue({ l: (_vi, en) => en, setMessage, setError });
    });
    let action!: Promise<void>;
    act(() => {
      action = result.current.jobAction("delete", job);
    });
    expect(result.current.jobs.data?.jobs).toEqual([]);
    await act(async () => {
      deletion.reject(new Error("Video đang được xử lý"));
      await action;
    });
    expect(result.current.jobs.data).toEqual({ jobs: [job], total: 1 });
    expect(result.current.deleteErrorFor(job)).toBe("Video đang được xử lý");
  });

  it("resets the queue only after confirmation", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    requestMock.mockResolvedValue({ reset_count: 1 });
    const { result } = renderHook(() => {
      const [message, setMessage] = useState("");
      const [, setError] = useState("");
      return { ...usePublishQueue({ l: (_vi, en) => en, setMessage, setError }), message };
    });

    await act(async () => result.current.resetQueue());

    expect(requestMock).toHaveBeenCalledWith("/api/publisher/jobs/reset", { method: "POST" });
    expect(result.current.message).toBe("Reset 1 videos from the queue.");
  });
});
