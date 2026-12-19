import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import TopBar from "./TopBar";

const pollingMock = vi.hoisted(() => vi.fn());
vi.mock("../shared/hooks/usePolling", () => ({ usePolling: pollingMock }));
vi.mock("./UpdateNotice", () => ({ default: () => null }));

function polls(checks: unknown[]) {
  pollingMock.mockImplementation((path: string) => {
    if (path === "/api/publisher/readiness")
      return { data: { checks, checking: false, checking_profiles: [] }, error: "" };
    return { data: null, error: "" };
  });
}

describe("TopBar sign-in warning", () => {
  it("shows how many accounts need to sign in again and opens Profiles", async () => {
    polls([
      { profile_id: "2", platform: "x", status: "login_required", ready: false, message: "X chưa đăng nhập." },
      { profile_id: "3", platform: "tiktok", status: "ready", ready: true, message: "ok" },
    ]);
    const onPage = vi.fn();
    render(<TopBar page="publish" logsOpen={false} onPage={onPage} onToggleLogs={() => {}} />);
    const chip = screen.getByRole("button", { name: /Cần đăng nhập/ });
    expect(chip).toHaveTextContent("1");
    chip.click();
    expect(onPage).toHaveBeenCalledWith("profiles");
  });

  it("stays hidden when every account is signed in", () => {
    polls([{ profile_id: "3", platform: "tiktok", status: "ready", ready: true, message: "ok" }]);
    render(<TopBar page="publish" logsOpen={false} onPage={() => {}} onToggleLogs={() => {}} />);
    expect(screen.queryByRole("button", { name: /Cần đăng nhập/ })).toBeNull();
  });
});
