import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import LiveWallPage from "./LiveWallPage";

const shot = (platform: string, profile: string, extra = {}) => ({
  name: `${platform}_${profile}`,
  platform,
  profile_id: profile,
  step: 3,
  total_steps: 7,
  message: `Đang đăng ${platform}`,
  level: "info",
  status: "running",
  seconds_old: 1,
  image: "data:image/jpeg;base64,anBlZw==",
  ...extra,
});

function respond(shots: unknown[]) {
  Object.defineProperty(window, "dyna", {
    configurable: true,
    value: { request: vi.fn().mockImplementation(async () => ({ shots })) },
  });
}

describe("LiveWallPage", () => {
  beforeEach(() => localStorage.clear());

  it("shows every upload, grouped by profile and in a fixed platform order", async () => {
    respond([shot("youtube", "10"), shot("facebook", "2"), shot("tiktok", "2", { status: "done" })]);
    render(<LiveWallPage onOpenPublish={vi.fn()} />);

    expect(await screen.findByText("2 đang chạy")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 3 }).map((item) => item.textContent)).toEqual(["Hồ sơ 2", "Hồ sơ 10"]);
    expect(screen.getAllByRole("article").map((item) => within(item).getByText(/^(TikTok|Facebook|YouTube)$/).textContent)).toEqual([
      "TikTok",
      "Facebook",
      "YouTube",
    ]);
    expect(window.dyna!.request).toHaveBeenCalledWith(expect.objectContaining({ path: "/api/publisher/live?wall=true" }));
  });

  it("enlarges one screen", async () => {
    const user = userEvent.setup();
    respond([shot("facebook", "2"), shot("x", "2", { image: "" })]);
    render(<LiveWallPage onOpenPublish={vi.fn()} />);

    expect(await screen.findByRole("button", { name: "Phóng to ảnh X" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Phóng to ảnh Facebook" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Đóng" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("points to Publish when nothing is running", async () => {
    const user = userEvent.setup();
    const onOpenPublish = vi.fn();
    respond([]);
    render(<LiveWallPage onOpenPublish={onOpenPublish} />);
    await user.click(await screen.findByRole("button", { name: "Mở Đăng bài" }));
    expect(onOpenPublish).toHaveBeenCalled();
  });
});
