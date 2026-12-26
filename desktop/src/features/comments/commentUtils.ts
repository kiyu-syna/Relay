import type { TaskStatus } from "./types";
import { voiceName } from "./voices";

type L = (vi: string, en: string, zh: string) => string;

export function statusLabel(status: TaskStatus, l: L): string {
  switch (status) {
    case "draft":
      return l("Chờ duyệt", "Needs review", "待审核");
    case "pending":
      return l("Đang chờ gửi", "Waiting", "等待发送");
    case "sending":
      return l("Đang gửi", "Sending", "发送中");
    case "uncertain":
      return l("Chưa chắc", "Unconfirmed", "未确认");
    case "done":
      return l("Đã gửi", "Sent", "已发送");
    case "failed":
      return l("Lỗi", "Failed", "失败");
    case "canceled":
      return l("Đã hủy", "Canceled", "已取消");
  }
}

export function statusTone(status: TaskStatus): "success" | "danger" | "warning" | "info" | "neutral" {
  if (status === "done") return "success";
  if (status === "failed") return "danger";
  if (status === "uncertain" || status === "draft") return "warning";
  if (status === "sending" || status === "pending") return "info";
  return "neutral";
}

export function sourceLabel(source: string, l: L, voice = ""): string {
  const edited = source.endsWith("+edited");
  const base = source.replace("+edited", "");
  const name =
    base === "ai"
      ? voice
        ? `AI · ${voiceName(voice, l)}`
        : "AI"
      : base === "template"
        ? l("Mẫu câu", "Template", "模板")
        : base === "ai_fallback"
          ? l("Mẫu câu (AI lỗi)", "Template (AI failed)", "模板（AI 失败）")
          : base === "manual"
            ? l("Tự viết", "Written by you", "手写")
            : base === "first_comment"
              ? l("Sau khi đăng", "After posting", "发布后")
            : l("Cần viết", "Needs text", "待填写");
  return edited ? `${name} · ${l("đã sửa", "edited", "已编辑")}` : name;
}

export const MODE_LABEL = {
  auto_reply: ["Trả lời bình luận", "Reply to comments", "回复评论"],
  auto_comment: ["Tự bình luận", "Auto comment", "自动评论"],
} as const;

export const TARGET_LABEL = {
  own_posts: ["Bài mới của tài khoản", "The account's recent posts", "账号的最新作品"],
  keyword: ["Tìm bài theo từ khóa", "Posts found by keyword", "按关键词搜索作品"],
  urls: ["Các link bài đã chọn", "Chosen post links", "指定作品链接"],
} as const;

export const COMPOSE_LABEL = {
  ai_fallback: ["AI viết, lỗi thì dùng mẫu câu", "AI, templates if it fails", "AI 生成，失败时用模板"],
  ai: ["Chỉ AI (lỗi thì để bạn viết)", "AI only (you write if it fails)", "仅 AI（失败时由你填写）"],
  template: ["Chỉ mẫu câu", "Templates only", "仅模板"],
} as const;

export function lines(value: string): string[] {
  return value
    .split("\n")
    .map((item) => item.trim())
    .filter(Boolean);
}

export function errorText(caught: unknown): string {
  return caught instanceof Error ? caught.message : String(caught);
}
