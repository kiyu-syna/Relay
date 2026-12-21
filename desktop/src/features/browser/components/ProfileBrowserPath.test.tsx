import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProfileConfig } from "../../../shared/types";
import { ProfileBrowserPath, type BrowserAutomation } from "./ProfileSignIn";

afterEach(() => {
  delete (window as { dyna?: unknown }).dyna;
});

describe("ProfileBrowserPath", () => {
  it("shows and opens the selected Profile's data folder", async () => {
    const revealFile = vi.fn().mockResolvedValue({ ok: true });
    (window as unknown as { dyna: object }).dyna = { revealFile, selectBrowser: vi.fn() };
    const profile = {
      id: "3",
      browser: {
        user_data_dir: "C:/Relay/browser-profiles/profile-3",
        executable_path: "C:/Program Files/Google/Chrome/Application/chrome.exe",
      },
    } as ProfileConfig;
    const browser = {
      l: (_vi: string, en: string) => en,
      profiles: { "3": profile },
      busyIds: [],
      setups: { data: { sessions: {} } },
    } as unknown as BrowserAutomation;

    render(<ProfileBrowserPath browser={browser} editorProfile={profile} />);
    expect(screen.getByRole("textbox")).toHaveValue("C:/Relay/browser-profiles/profile-3");
    expect(screen.queryByDisplayValue(profile.browser?.executable_path || "")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open folder" }));
    await waitFor(() => expect(revealFile).toHaveBeenCalledWith("C:/Relay/browser-profiles/profile-3"));
  });
});
