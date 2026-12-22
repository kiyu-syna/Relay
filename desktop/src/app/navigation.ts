import {
  Activity,
  AlertTriangle,
  Bookmark,
  Compass,
  ListChecks,
  MessageSquare,
  MonitorPlay,
  Send,
  Settings,
  SlidersHorizontal,
  type LucideIcon,
} from "lucide-react";
import type { PageKey } from "./types";

type Localize = (vi: string, en: string, zh: string) => string;

export interface Workspace {
  key: PageKey;
  label: string;
  icon: LucideIcon;
  /** Ctrl+<shortcut> opens this workspace. */
  shortcut: string;
}

/** The workspaces, in tab order. Logs are a dock under every workspace, not a page of their own. */
export function createWorkspaces(l: Localize): Workspace[] {
  return [
    { key: "profiles", label: l("Hồ sơ", "Profiles", "配置文件"), icon: SlidersHorizontal, shortcut: "3" },
    { key: "tracking", label: l("Theo dõi kênh", "Channel tracking", "频道跟踪"), icon: Activity, shortcut: "1" },
    { key: "discovery", label: l("Khám phá", "Discover", "发现"), icon: Compass, shortcut: "6" },
    { key: "saved", label: l("Đã lưu", "Saved", "已收藏"), icon: Bookmark, shortcut: "7" },
    { key: "publish", label: l("Đăng bài", "Publish", "发布"), icon: Send, shortcut: "2" },
    { key: "queue", label: l("Hàng đợi", "Queue", "队列"), icon: ListChecks, shortcut: "8" },
    { key: "screens", label: l("Màn hình", "Screens", "屏幕"), icon: MonitorPlay, shortcut: "0" },
    { key: "comments", label: l("Bình luận", "Comments", "评论"), icon: MessageSquare, shortcut: "9" },
    { key: "settings", label: l("Cài đặt", "Settings", "设置"), icon: Settings, shortcut: "4" },
    { key: "errors", label: l("Lịch sử lỗi", "Error history", "错误历史"), icon: AlertTriangle, shortcut: "5" },
  ];
}
