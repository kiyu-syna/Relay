import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import AccountNotice from "./AccountNotice";
import AccountSection from "./AccountSection";

vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
const requestMock = vi.mocked(request);

function answer(account: object) {
  requestMock.mockImplementation((async (path: string) => (path === "/api/account" ? account : { url: "https://pay.example.test" })) as typeof request);
}

afterEach(() => {
  cleanup();
  requestMock.mockReset();
});

describe("account", () => {
  it("shows nothing in a copy without accounts", async () => {
    answer({ required: false, can_publish: true, signed_in: false });
    const { container } = render(<><AccountNotice onOpen={() => undefined} /><AccountSection /></>);
    await waitFor(() => expect(requestMock).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("sells the plans the server lists to an ended account", async () => {
    window.dyna = { openExternal: vi.fn() } as unknown as typeof window.dyna;
    answer({ required: true, can_publish: false, signed_in: true, status: "expired", email: "a@example.test",
      plans: [{ code: "combo_1m", name: "Combo", periods: 1, price_vnd: 219000 }] });
    render(<><AccountNotice onOpen={() => undefined} /><AccountSection /></>);
    fireEvent.click(await screen.findByRole("button", { name: /219\.000đ/ }));
    await waitFor(() => expect(window.dyna?.openExternal).toHaveBeenCalledWith("https://pay.example.test"));
    expect(requestMock).toHaveBeenCalledWith("/api/account/order", { method: "POST", body: { plan_code: "combo_1m" } });
    expect(screen.getByRole("button", { name: "Mua gói" })).toBeInTheDocument();
  });
});
