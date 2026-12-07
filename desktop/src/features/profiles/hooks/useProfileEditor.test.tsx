import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "../../../shared/api/client";
import { usePolling } from "../../../shared/hooks/usePolling";
import type { ProfileConfig, ProfileSummary } from "../../../shared/types";
import { useProfileEditor } from "./useProfileEditor";

vi.mock("../../../shared/api/client", () => ({ request: vi.fn() }));
vi.mock("../../../shared/hooks/usePolling", () => ({ usePolling: vi.fn() }));

const requestMock = vi.mocked(request);
const pollingMock = vi.mocked(usePolling);
const refresh = vi.fn().mockResolvedValue(undefined);
const summary = {
  id: "1",
  name: "Profile 1",
  enabled: true,
  source_count: 1,
  enabled_source_count: 1,
  check_interval_minutes: 30,
  platforms: { tiktok: true, youtube: false, facebook: false },
  running: false,
  current_video: "",
  queue_count: 0,
  error_count: 0,
} satisfies ProfileSummary;

describe("useProfileEditor", () => {
  beforeEach(() => {
    requestMock.mockReset();
    refresh.mockClear();
    pollingMock.mockReturnValue({
      data: { profiles: [summary] },
      error: "",
      loading: false,
      refresh,
      setData: vi.fn(),
    });
  });

  it("loads, edits, and saves while preserving browser settings owned by the browser feature", async () => {
    const initial = {
      id: "1",
      name: "Profile 1",
      enabled: true,
      browser: { provider: "local_chromium", headless: false },
      tiktok: { enabled: true },
    } as ProfileConfig;
    const latest = {
      ...initial,
      browser: { provider: "local_chromium", headless: true, user_data_dir: "C:/profiles/1" },
    } as ProfileConfig;
    let getCount = 0;
    requestMock.mockImplementation(async (_path, options) => {
      if (options?.method === "PUT") {
        return { profile: (options.body as { profile: ProfileConfig }).profile } as never;
      }
      getCount += 1;
      return { profile: getCount === 1 ? initial : latest } as never;
    });

    const { result } = renderHook(() => useProfileEditor((_vi, en) => en));
    await waitFor(() => expect(result.current.profile?.id).toBe("1"));

    act(() => result.current.update({ name: "Renamed Profile" }));
    await act(async () => result.current.save());

    const putCall = requestMock.mock.calls.find(([, options]) => options?.method === "PUT");
    expect((putCall?.[1]?.body as { profile: ProfileConfig }).profile).toMatchObject({
      name: "Renamed Profile",
      browser: latest.browser,
    });
    expect(refresh).toHaveBeenCalledOnce();
    expect(result.current.message).toBe("Profile settings saved");
  });

  it("saves an edit by itself shortly after typing stops, without pressing anything", async () => {
    const initial = { id: "1", name: "Profile 1", enabled: true, browser: {}, tiktok: { enabled: true } } as ProfileConfig;
    requestMock.mockImplementation(async (_path, options) =>
      options?.method === "PUT"
        ? ({ profile: (options.body as { profile: ProfileConfig }).profile } as never)
        : ({ profile: initial } as never),
    );
    const { result } = renderHook(() => useProfileEditor((_vi, en) => en));
    await waitFor(() => expect(result.current.profile?.id).toBe("1"));

    vi.useFakeTimers();
    try {
      act(() => result.current.update({ name: "Typed" }));
      expect(requestMock.mock.calls.some(([, options]) => options?.method === "PUT")).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
    } finally {
      vi.useRealTimers();
    }

    await waitFor(() => expect(result.current.hasChanges).toBe(false));
    const put = requestMock.mock.calls.find(([, options]) => options?.method === "PUT");
    expect((put?.[1]?.body as { profile: ProfileConfig }).profile.name).toBe("Typed");
  });

  it("does not keep retrying an edit that failed to save", async () => {
    const initial = { id: "1", name: "Profile 1", enabled: true, browser: {}, tiktok: { enabled: true } } as ProfileConfig;
    requestMock.mockImplementation(async (_path, options) => {
      if (options?.method === "PUT") throw new Error("Chu kỳ kiểm tra phải lớn hơn 0 phút.");
      return { profile: initial } as never;
    });
    const { result } = renderHook(() => useProfileEditor((_vi, en) => en));
    await waitFor(() => expect(result.current.profile?.id).toBe("1"));

    vi.useFakeTimers();
    try {
      act(() => result.current.update({ name: "Bad" }));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
    } finally {
      vi.useRealTimers();
    }

    const puts = requestMock.mock.calls.filter(([, options]) => options?.method === "PUT");
    expect(puts).toHaveLength(1);
    expect(result.current.messageError).toBe(true);
  });
});
