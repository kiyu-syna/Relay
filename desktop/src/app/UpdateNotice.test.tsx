import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import UpdateNotice from "./UpdateNotice";

function bridge(checkUpdate: () => Promise<unknown>, installUpdate = vi.fn()) {
  window.dyna = { checkUpdate, installUpdate } as unknown as Window["dyna"];
  return installUpdate;
}

describe("UpdateNotice", () => {
  afterEach(() => {
    window.dyna = undefined;
  });

  it("stays hidden when there is no update", async () => {
    const checkUpdate = vi.fn().mockResolvedValue(null);
    bridge(checkUpdate);
    render(<UpdateNotice />);
    await vi.waitFor(() => expect(checkUpdate).toHaveBeenCalled());
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("installs only when pressed and shows why it could not", async () => {
    const install = bridge(
      vi.fn().mockResolvedValue({ version: "9.9.9" }),
      vi.fn().mockRejectedValue("Đang có video được xử lý."),
    );
    render(<UpdateNotice />);
    const button = await screen.findByRole("button", { name: /9\.9\.9/ });
    expect(install).not.toHaveBeenCalled();
    await userEvent.click(button);
    expect(await screen.findByText("Đang có video được xử lý.")).toBeInTheDocument();
    expect(button).toBeEnabled();
  });
});
