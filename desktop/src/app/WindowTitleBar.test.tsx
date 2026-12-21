import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import WindowTitleBar from "./WindowTitleBar";

const originalBridge = window.dyna;
afterEach(() => { window.dyna = originalBridge; });

describe("window controls", () => {
  it("reflects native maximize state and keeps each button connected to its action", async () => {
    let maximized = true;
    const windowControl = vi.fn(async (action: string) => { if (action === "maximize") maximized = !maximized; });
    window.dyna = { windowControl, isWindowMaximized: vi.fn(async () => maximized) } as unknown as NonNullable<Window["dyna"]>;
    render(<WindowTitleBar />);
    await screen.findByRole("button", { name: "Khôi phục" });
    fireEvent.click(screen.getByRole("button", { name: "Thu nhỏ" }));
    expect(windowControl).toHaveBeenCalledWith("minimize");
    fireEvent.click(screen.getByRole("button", { name: "Khôi phục" }));
    await screen.findByRole("button", { name: "Phóng to" });
    maximized = true; // Native maximize, for example by double-clicking the title bar.
    fireEvent(window, new Event("resize"));
    await screen.findByRole("button", { name: "Khôi phục" });
    fireEvent.click(screen.getByRole("button", { name: "Đóng" }));
    await waitFor(() => expect(windowControl).toHaveBeenCalledWith("close"));
  });
});
