import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import { usePolling } from "../../shared/hooks/usePolling";
import ErrorHistoryPage from "./ErrorHistoryPage";

vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
vi.mock("../../shared/hooks/usePolling", () => ({ usePolling: vi.fn() }));
vi.mock("../../shared/i18n", () => ({
  useI18n: () => ({ l: (_vi: string, en: string) => en }),
}));

const requestMock = vi.mocked(request);
const pollingMock = vi.mocked(usePolling);
const profile = {};
const runtime = {};
const profileRefresh = vi.fn();
const runtimeRefresh = vi.fn();

describe("ErrorHistoryPage", () => {
  it("opens a screenshot from automatic error history", async () => {
    requestMock.mockResolvedValue({ data_url: "data:image/png;base64,cG5n" });
    pollingMock.mockImplementation((path) => {
      if (path === "/api/profiles") {
        return {
          data: { profiles: [profile] },
          error: "",
          loading: false,
          refresh: profileRefresh,
          setData: vi.fn(),
        } as never;
      }
      if (path === "/api/runtime") {
        return {
          data: runtime,
          error: "",
          loading: false,
          refresh: runtimeRefresh,
          setData: vi.fn(),
        } as never;
      }
      if (path === "/api/diagnostics/history?limit=200") {
        return {
          data: {
            items: [
              {
                event_id: "event-1",
                occurred_at: "2026-09-14T17:23:00",
                profile_id: "1",
                video_id: "video-1",
                platform: "tiktok",
                url: "https://www.tiktok.com/tiktokstudio/upload",
                error: "TikTok không xác nhận đăng trong 45 giây.",
                last_response: {},
                screenshot_available: true,
                screenshot_error: "",
              },
            ],
          },
          error: "",
          loading: false,
          refresh: vi.fn(),
          setData: vi.fn(),
        } as never;
      }
      return {
        data: { profiles: {} },
        error: "",
        loading: false,
        refresh: vi.fn(),
        setData: vi.fn(),
      } as never;
    });

    render(<ErrorHistoryPage />);
    fireEvent.click(screen.getByText(/TikTok không xác nhận đăng/i));

    await waitFor(() => {
      expect(requestMock).toHaveBeenCalledWith("/api/diagnostics/history/event-1/screenshot");
    });
    expect(await screen.findByAltText("Screenshot at failure")).toHaveAttribute("src", "data:image/png;base64,cG5n");
  });
});
