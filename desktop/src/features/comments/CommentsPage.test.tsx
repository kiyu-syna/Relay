import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CommentsPage from "./CommentsPage";
import type { CommentsOverview } from "./types";

function overview(): CommentsOverview {
  return {
    rules: [
      {
        id: "r1",
        name: "Trả lời fan TikTok",
        profile_id: "5",
        platform: "tiktok",
        mode: "auto_reply",
        target: "own_posts",
        keywords: [],
        post_urls: [],
        compose: "ai_fallback",
        templates: ["Cảm ơn {nick}"],
        ai_style: "creator",
        ai_extra: "",
        allow_links: false,
        match_mode: "all",
        include: [],
        exclude: [],
        scope: "top_only",
        require_review: true,
        enabled: true,
        daily_cap: 20,
        max_per_run: 5,
        interval_minutes: 30,
        recent_posts: 5,
        min_length: 2,
        max_age_hours: 72,
        max_chars: 0,
        last_result: "tìm thấy 3; tạo 1; bỏ qua: đã làm 3, của chính mình 2",
      },
    ],
    tasks: [
      {
        id: "t1",
        rule_id: "r1",
        profile_id: "5",
        platform: "tiktok",
        kind: "reply",
        post_url: "https://www.tiktok.com/@me/video/1",
        post_text: "",
        target_comment: { id: "c1", text: "Giá bao nhiêu?", author: "An", author_id: "an", created_at: 0, is_reply: false, parent_id: "" },
        content: "Cảm ơn An nhé",
        source: "ai",
        ai_error: "",
        status: "draft",
        scheduled_at: "",
        attempts: 0,
        error: "",
        result: {},
        created_at: "2026-12-21T10:00:00",
        updated_at: "2026-12-21T10:00:00",
        done_at: "",
      },
      {
        id: "t2",
        rule_id: "",
        profile_id: "5",
        platform: "youtube",
        kind: "comment",
        post_url: "https://www.youtube.com/watch?v=abcdefghijk",
        post_text: "",
        target_comment: null,
        content: "Video hay",
        source: "manual",
        ai_error: "",
        status: "uncertain",
        scheduled_at: "",
        attempts: 1,
        error: "Đã bấm gửi nhưng YouTube không trả lời",
        result: {},
        created_at: "2026-12-21T10:00:00",
        updated_at: "2026-12-21T10:00:00",
        done_at: "2026-12-21T10:01:00",
      },
    ],
    total_tasks: 2,
    counts: { draft: 1, pending: 0, sending: 0, uncertain: 1, done: 0, failed: 0, canceled: 0 },
    accounts: [
      { key: "5:x", profile_id: "5", profile_name: "Jett", platform: "x", sent_today: 0, sent_hour: 0, handle: "", block: { kind: "verification", message: "X đang yêu cầu xác minh.", at: "" } },
    ],
    settings: { enabled: true, quiet_start: 23, quiet_end: 7, account_daily_cap: 30, account_hourly_cap: 8, min_gap_seconds: 90 },
    quiet_now: false,
    activity: "",
    worker_running: true,
    styles: [{ id: "natural", name: "Tự nhiên" }, { id: "creator", name: "Chủ kênh" }],
    max_length: { tiktok: 150, youtube: 500, facebook: 500, instagram: 300, x: 280 },
  };
}

const profiles = {
  profiles: [{ id: "5", name: "Jett", enabled: true, available: true, reason: "", platforms: { tiktok: true, youtube: true, facebook: true, instagram: true, x: true } }],
};

describe("CommentsPage", () => {
  let calls: { path: string; method?: string; body?: unknown }[];

  beforeEach(() => {
    calls = [];
    Object.defineProperty(window, "dyna", {
      configurable: true,
      value: {
        request: vi.fn(async (options: { path: string; method?: string; body?: unknown }) => {
          calls.push(options);
          if (options.path === "/api/comments") return overview();
          if (options.path === "/api/publisher/profiles") return profiles;
          return { count: 1 };
        }),
        openExternal: vi.fn(),
      },
    });
  });

  it("shows drafts to review, approves one, and warns about a blocked account", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);

    expect(await screen.findByText("Cảm ơn An nhé")).toBeInTheDocument();
    expect(screen.getByText("Giá bao nhiêu?")).toBeInTheDocument();
    expect(screen.getByText(/X đang yêu cầu xác minh\./)).toBeInTheDocument();

    const row = screen.getByText("Cảm ơn An nhé").closest("li")!;
    await user.click(within(row).getByRole("button", { name: /Duyệt/ }));
    expect(calls.some((call) => call.path === "/api/comments/tasks/approve" && JSON.stringify(call.body) === JSON.stringify({ ids: ["t1"] }))).toBe(true);
  });

  it("asks before resending an unconfirmed comment", async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Cần xem/ }));
    await user.click(screen.getByRole("button", { name: /Không có, gửi lại/ }));
    expect(confirm).toHaveBeenCalled();
    expect(calls.some((call) => call.path.endsWith("/retry"))).toBe(false);
    confirm.mockRestore();
  });

  it("lists rules and opens the editor", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Quy tắc tự động/ }));
    expect(screen.getByText("Trả lời fan TikTok")).toBeInTheDocument();
    const result = screen.getByText("Tìm thấy").closest(".cm-tags")!;
    expect(result).toHaveTextContent("Tìm thấy 3");
    expect(result).toHaveTextContent("Tạo 1");
    expect(result).toHaveTextContent("Bỏ qua 5đã làm 3, của chính mình 2");
    await user.click(screen.getByRole("button", { name: /Thêm quy tắc/ }));
    expect(screen.getByRole("dialog", { name: "Quy tắc mới" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Xem trước/ })).toBeInTheDocument();
  });
});
