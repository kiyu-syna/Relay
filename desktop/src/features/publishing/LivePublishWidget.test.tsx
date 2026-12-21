import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import LivePublishWidget from "./LivePublishWidget";

const shot = {
  name: "facebook_3",
  platform: "facebook",
  profile_id: "3",
  step: 4,
  message: "Đang chờ tải lên 100%.",
  level: "info",
  status: "running",
  seconds_old: 2,
  image: "data:image/jpeg;base64,anBlZw==",
};

describe("LivePublishWidget", () => {
  beforeEach(() => {
    localStorage.clear();
    Object.defineProperty(window, "dyna", {
      configurable: true,
      value: { request: vi.fn().mockResolvedValue({ shots: [shot] }) },
    });
  });

  it("shows the step and picture, enlarges it, and can be minimised", async () => {
    const user = userEvent.setup();
    render(<LivePublishWidget />);

    expect(await screen.findByText("Bước 4/7")).toBeInTheDocument();
    expect(screen.getByText("Đang chờ tải lên 100%.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Phóng to ảnh Facebook" }));
    expect(screen.getByRole("img", { name: "Facebook" })).toHaveAttribute("src", shot.image);
    await user.click(screen.getByRole("button", { name: "Đóng" }));
    expect(screen.queryByRole("img", { name: "Facebook" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Thu nhỏ" }));
    expect(screen.queryByText("Bước 4/7")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Đang đăng \(1\)/ })).toBeInTheDocument();
  });

  it("shows the actual failure instead of the last progress message", async () => {
    vi.mocked(window.dyna!.request).mockResolvedValue({ shots: [{ ...shot, status: "failed", error: "X yêu cầu xác minh bảo mật (CAPTCHA)." }] });
    render(<LivePublishWidget />);
    expect(await screen.findByText("X yêu cầu xác minh bảo mật (CAPTCHA).")).toBeInTheDocument();
    expect(screen.queryByText(shot.message)).not.toBeInTheDocument();
  });

  it("opens links from completed uploads in the external browser", async () => {
    const user = userEvent.setup();
    const url = "https://www.tiktok.com/@relay/video/123456789";
    const openExternal = vi.fn();
    window.dyna!.openExternal = openExternal;
    vi.mocked(window.dyna!.request).mockResolvedValue({ shots: [{ ...shot, status: "done", message: `Link video TikTok: ${url}` }] });
    render(<LivePublishWidget />);
    const link = await screen.findByRole("link", { name: url });
    expect(link.closest("li")).toHaveAttribute("data-status", "done");
    await user.click(link);
    expect(openExternal).toHaveBeenCalledWith(url);
  });
});
