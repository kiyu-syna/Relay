import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProxyDialog from "./ProxyDialog";

afterEach(cleanup);

const save = () => fireEvent.click(screen.getByRole("button", { name: /Lưu|Save|保存/ }));

describe("ProxyDialog", () => {
  it("fills every field from a pasted proxy string and saves it", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();
    render(<ProxyDialog profileName="P1" proxy={undefined} onSave={onSave} onClose={onClose} />);

    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.paste(screen.getByPlaceholderText("123.45.67.89"), {
      clipboardData: { getData: () => "10.0.0.1:8080:me:secret" },
    });
    save();

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(onSave).toHaveBeenCalledWith({
      enabled: true,
      server: "http://10.0.0.1:8080",
      username: "me",
      password: "secret",
      password_set: true,
      bypass: "",
    });
  });

  it("keeps the stored password when it is not retyped", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const proxy = { enabled: true, server: "http://10.0.0.1:8080", username: "me", password_set: true };
    render(<ProxyDialog profileName="P1" proxy={proxy} onSave={onSave} onClose={vi.fn()} />);
    save();

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0]).toMatchObject({ password: "", password_set: true });
  });

  it("refuses SOCKS5 with a username", () => {
    const onSave = vi.fn();
    const proxy = { enabled: true, server: "socks5://10.0.0.1:1080", username: "me" };
    render(<ProxyDialog profileName="P1" proxy={proxy} onSave={onSave} onClose={vi.fn()} />);
    save();

    expect(screen.getByRole("alert").textContent).toContain("SOCKS5");
    expect(onSave).not.toHaveBeenCalled();
  });
});
