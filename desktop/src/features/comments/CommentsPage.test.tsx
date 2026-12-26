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
        voice: "npc",
        context_count: 4,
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
    styles: ["natural", "crowd", "creator", "funny", "npc", "toxic", "brand_new"].map((id) => ({ id, name: `Tên ${id}` })),
    max_length: { tiktok: 150, youtube: 500, facebook: 500, instagram: 300, x: 280 },
  };
}

const profiles = {
  profiles: [{ id: "5", name: "Jett", enabled: true, available: true, reason: "", platforms: { tiktok: true, youtube: true, facebook: true, instagram: true, x: true } }],
};

const row = { author: "An", author_id: "an", created_at: 0, is_reply: false, parent_id: "" };
const thread = [
  { ...row, id: "c1", text: "Cười xỉu" },
  { ...row, id: "c2", text: "Của mình", mine: true },
  { ...row, id: "c3", text: "Mèo nhà ai đấy" },
];
const preview = {
  own: { handle: "me", name: "Me", profile_url: "" },
  found: 1,
  skipped: {},
  summary: "tìm thấy 1; tạo 1",
  items: [{ post: { url: "https://www.tiktok.com/@a/video/7", id: "7", text: "Mèo nấu ăn", author: "a" }, comment: null, content: "Nội dung bổ ích quá ạ", source: "ai", ai_error: "", voice: "npc", thread: ["Cười xỉu", "Mèo nhà ai đấy"] }],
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
          if (options.path === "/api/comments/rules/preview") return preview;
          if (options.path === "/api/comments/read") return { post_url: "https://www.tiktok.com/@a/video/7", post_text: "Mèo nấu ăn", comments: thread };
          if (options.path === "/api/comments/suggest") return { content: "Đầu bếp mới đây rồi" };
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

  it("names the voice an AI comment was written in", async () => {
    render(<CommentsPage />);
    const tag = await screen.findByText("AI · NPC");
    expect(tag).toHaveAttribute("title", expect.stringContaining("4 bình luận"));
  });

  it("lets a rule mix several voices, warns about the bold ones, and shows what the AI read", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Quy tắc tự động/ }));
    await user.click(screen.getByRole("button", { name: /Thêm quy tắc/ }));
    const dialog = within(screen.getByRole("dialog", { name: "Quy tắc mới" }));
    expect(dialog.getByRole("checkbox", { name: "Chủ kênh trả lời fan" })).toBeChecked();
    expect(dialog.getByRole("checkbox", { name: "Tên brand_new" })).toBeInTheDocument(); // a voice this page does not know

    // Commenting on other people's posts starts with the voice that blends in.
    await user.click(dialog.getByRole("radio", { name: "Tự bình luận" }));
    const crowd = dialog.getByRole("checkbox", { name: "Hòa theo bình luận dưới bài" });
    expect(crowd).toBeChecked();

    // It can be swapped by unticking it first, but a rule needs one voice.
    await user.click(crowd);
    expect(dialog.getByText("Hãy chọn ít nhất một kiểu.")).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: /Lưu quy tắc/ })).toBeDisabled();
    await user.click(dialog.getByRole("checkbox", { name: "Toxic (cà khịa gắt)" }));
    await user.click(dialog.getByRole("checkbox", { name: "NPC" }));
    expect(dialog.queryByText("Hãy chọn ít nhất một kiểu.")).not.toBeInTheDocument();

    // The bold ones only raise the alarm when they would be sent unseen.
    expect(dialog.queryByText(/bạn không xem trước/)).not.toBeInTheDocument();
    const review = dialog.getByRole("checkbox", { name: /Duyệt từng bình luận/ });
    await user.click(review);
    expect(dialog.getByText(/bạn không xem trước/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Bật duyệt từng câu" }));
    expect(review).toBeChecked();

    await user.click(dialog.getByRole("button", { name: /Xem trước/ }));
    expect(await dialog.findByText("AI đã đọc 2 bình luận dưới bài")).toBeInTheDocument();
    const sent = calls.find((call) => call.path === "/api/comments/rules/preview")!.body as Record<string, unknown>;
    expect(sent).toMatchObject({ mode: "auto_comment", ai_styles: ["toxic", "npc"], language: "post", read_context: true });
    expect(String(sent.templates)).not.toContain("Cảm ơn"); // that is for answering one's own viewers
  });

  it("shows what each voice sounds like, and asks for the language apart from the voice", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Quy tắc tự động/ }));
    await user.click(screen.getByRole("button", { name: /Thêm quy tắc/ }));
    const dialog = within(screen.getByRole("dialog", { name: "Quy tắc mới" }));
    expect(dialog.getByText(/ví dụ cho bài “Phở bò nhà nấu/)).toBeInTheDocument();
    expect(dialog.getByRole("checkbox", { name: "NPC" }).closest("label")).toHaveTextContent("Chúc bạn một ngày tốt lành");

    expect(dialog.getByRole("radio", { name: /Theo người bình luận/ })).toBeChecked();
    await user.click(dialog.getByRole("radio", { name: "Tự bình luận" }));
    expect(dialog.getByRole("radio", { name: /Theo bài \(/ })).toBeChecked();
    await user.click(dialog.getByRole("radio", { name: "Luôn tiếng Việt" }));
    expect(dialog.getByRole("radio", { name: "Luôn tiếng Việt" })).toBeChecked();
    expect(dialog.getByRole("checkbox", { name: "Hòa theo bình luận dưới bài" })).toBeChecked(); // the voice stays
  });

  it("always uses the words typed in the filter", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Quy tắc tự động/ }));
    await user.click(screen.getByRole("button", { name: "Sửa" }));
    const dialog = within(screen.getByRole("dialog", { name: "Sửa quy tắc" }));
    const saved = () => calls.filter((call) => call.path === "/api/comments/rules/preview").pop()!.body as Record<string, unknown>;

    expect(dialog.queryByRole("radio", { name: "Có một từ là được" })).not.toBeInTheDocument(); // nothing to match yet
    await user.type(dialog.getByRole("textbox", { name: "Phải có từ" }), "giá\nmua ở đâu");
    expect(dialog.getByRole("radio", { name: "Có một từ là được" })).toBeChecked();
    await user.click(dialog.getByRole("button", { name: /Xem trước/ }));
    await dialog.findByText("AI đã đọc 2 bình luận dưới bài");
    expect(saved()).toMatchObject({ match_mode: "any", include: ["giá", "mua ở đâu"], max_age_hours: 72 });

    await user.click(dialog.getByRole("radio", { name: "Phải có đủ các từ" }));
    await user.selectOptions(dialog.getByRole("combobox", { name: "Viết trong" }), "7 ngày qua");
    await user.click(dialog.getByRole("button", { name: /Xem trước/ }));
    await dialog.findByText("AI đã đọc 2 bình luận dưới bài");
    expect(saved()).toMatchObject({ match_mode: "all_terms", max_age_hours: 168 });

    await user.clear(dialog.getByRole("textbox", { name: "Phải có từ" }));
    await user.click(dialog.getByRole("button", { name: /Xem trước/ }));
    await dialog.findByText("AI đã đọc 2 bình luận dưới bài");
    expect(saved()).toMatchObject({ match_mode: "all", include: [] });
  });

  it("only offers the conditions that can work for the rule", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Quy tắc tự động/ }));
    await user.click(screen.getByRole("button", { name: "Sửa" }));
    const dialog = within(screen.getByRole("dialog", { name: "Sửa quy tắc" }));
    expect(dialog.getByText("Trả lời bình luận nào")).toBeInTheDocument();
    await user.click(dialog.getByRole("radio", { name: "Tự bình luận" }));
    expect(dialog.getByText("Bình luận vào bài nào")).toBeInTheDocument();
    expect(dialog.getByRole("combobox", { name: "Đăng trong" })).toBeInTheDocument();
    expect(dialog.getByRole("spinbutton", { name: "Độ dài" })).toBeInTheDocument();
    // A pasted link has no date, and a template does not care what the post says.
    await user.click(dialog.getByRole("radio", { name: "Các link bài đã chọn" }));
    expect(dialog.queryByRole("combobox", { name: "Đăng trong" })).not.toBeInTheDocument();
    await user.click(dialog.getByRole("radio", { name: "Chỉ mẫu câu" }));
    expect(dialog.queryByRole("spinbutton", { name: "Độ dài" })).not.toBeInTheDocument();
  });

  it("keeps the voices already chosen when the kind of rule changes", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Quy tắc tự động/ }));
    await user.click(screen.getByRole("button", { name: /Thêm quy tắc/ }));
    const dialog = within(screen.getByRole("dialog", { name: "Quy tắc mới" }));
    await user.click(dialog.getByRole("checkbox", { name: "Hài hước" }));
    await user.click(dialog.getByRole("radio", { name: "Tự bình luận" }));
    expect(dialog.getByRole("checkbox", { name: "Hài hước" })).toBeChecked();
    expect(dialog.getByRole("checkbox", { name: "Hòa theo bình luận dưới bài" })).not.toBeChecked();
  });

  it("gives the AI the post's text and the other people's comments when suggesting by hand", async () => {
    const user = userEvent.setup();
    render(<CommentsPage />);
    await user.click(await screen.findByRole("tab", { name: /Trả lời tay/ }));
    await user.click(screen.getByRole("button", { name: "Chọn tài khoản" }));
    await user.click(screen.getByRole("radio", { name: "TikTok" }));
    await user.type(await screen.findByRole("textbox", { name: "Link bài đăng" }), "https://www.tiktok.com/@a/video/7");
    await user.click(screen.getByRole("button", { name: /Đọc bình luận/ }));
    await user.click(within((await screen.findByText("Mèo nhà ai đấy")).closest("li")!).getByRole("button", { name: /Trả lời/ }));
    await user.click(screen.getByRole("button", { name: /AI gợi ý/ }));
    expect(await screen.findByDisplayValue("Đầu bếp mới đây rồi")).toBeInTheDocument();
    const sent = calls.find((call) => call.path === "/api/comments/suggest")!.body;
    expect(sent).toMatchObject({ language: "post", post_text: "Mèo nấu ăn", comment_text: "Mèo nhà ai đấy", thread: ["Cười xỉu"] });
  });
});
