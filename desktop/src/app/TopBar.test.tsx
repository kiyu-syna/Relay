import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TopBar from "./TopBar";

const pollingMock = vi.hoisted(() => vi.fn());
const requestMock = vi.hoisted(() => vi.fn());
vi.mock("../shared/hooks/usePolling", () => ({ usePolling: pollingMock }));
vi.mock("../shared/api/client", async (original) => ({
  ...(await original<typeof import("../shared/api/client")>()),
  request: requestMock,
}));
vi.mock("./UpdateNotice", () => ({ default: () => null }));

const now = Date.now() / 1000;
const qr = {
  id: "a1",
  profile_id: "5",
  profile_name: "Jett",
  platform: "x",
  area: "publish",
  area_name: "Đăng bài",
  kind: "qr",
  title: "cần quét mã QR để xác minh",
  message: "X đang yêu cầu xác minh bạn là người (quét mã QR bằng điện thoại).",
  first_at: now - 120,
  last_at: now - 60,
  count: 2,
  muted: false,
};
const signedOut = {
  ...qr,
  id: "a2",
  platform: "instagram",
  area: "tracking",
  area_name: "Theo dõi kênh",
  kind: "login",
  title: "chưa đăng nhập hoặc hết phiên",
  message: "Instagram yêu cầu đăng nhập.",
};

function polls(alerts: unknown[]) {
  const setData = vi.fn();
  pollingMock.mockImplementation((path: string) => {
    if (path === "/api/account-alerts") return { data: { alerts }, error: "", setData, refresh: vi.fn() };
    return { data: null, error: "" };
  });
  return setData;
}

describe("TopBar account alerts", () => {
  beforeEach(() => {
    sessionStorage.clear();
    requestMock.mockReset().mockResolvedValue({ ok: true });
  });

  it("opens the list by itself for a new problem and says what to do", () => {
    polls([qr, signedOut]);
    render(<TopBar page="publish" logsOpen={false} onPage={() => {}} onToggleLogs={() => {}} />);
    expect(screen.getByRole("button", { name: /Tài khoản cần xử lý/ })).toHaveTextContent("2");
    const panel = screen.getByRole("dialog");
    expect(panel).toHaveTextContent("Jett · X");
    expect(panel).toHaveTextContent("cần quét mã QR để xác minh");
    expect(panel).toHaveTextContent("Đăng bài");
    expect(panel).toHaveTextContent("quét mã QR bằng điện thoại");
    expect(panel).toHaveTextContent("Instagram yêu cầu đăng nhập.");
  });

  it("does not open again for problems already shown", () => {
    sessionStorage.setItem("relay.accountAlerts.seen", JSON.stringify(["a1"]));
    polls([qr]);
    render(<TopBar page="publish" logsOpen={false} onPage={() => {}} onToggleLogs={() => {}} />);
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Tài khoản cần xử lý/ }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("opens the profile's browser, shows the profile and hides an alert", async () => {
    const setData = polls([qr]);
    const onOpenProfile = vi.fn();
    render(<TopBar page="publish" logsOpen={false} onPage={() => {}} onToggleLogs={() => {}} onOpenProfile={onOpenProfile} />);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: /Mở trình duyệt/ })));
    expect(requestMock).toHaveBeenCalledWith("/api/browser-profiles/5/open", expect.objectContaining({ method: "POST" }));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: /^Ẩn$/ })));
    expect(setData).toHaveBeenCalledWith({ alerts: [] });
    expect(requestMock).toHaveBeenCalledWith("/api/account-alerts/a1/dismiss", { method: "POST" });
    fireEvent.click(screen.getByRole("button", { name: /Xem hồ sơ/ }));
    expect(onOpenProfile).toHaveBeenCalledWith("5");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("stays hidden when no account needs anything", () => {
    polls([{ ...qr, muted: true }]);
    render(<TopBar page="publish" logsOpen={false} onPage={() => {}} onToggleLogs={() => {}} />);
    expect(screen.queryByRole("button", { name: /Tài khoản cần xử lý/ })).toBeNull();
  });
});
