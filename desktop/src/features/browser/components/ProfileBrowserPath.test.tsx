import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProfileConfig } from "../../../shared/types";
import { request } from "../../../shared/api/client";
import { ProfileBrowserPath, type BrowserAutomation } from "./ProfileSignIn";

vi.mock("../../../shared/api/client", () => ({ request: vi.fn() }));

afterEach(() => {
  delete (window as { dyna?: unknown }).dyna;
  vi.restoreAllMocks();
  vi.mocked(request).mockReset();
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

  it("probes a chosen installed runtime then assigns it to this profile", async () => {
    const profile = { id: "3", browser: { user_data_dir: "C:/Relay/old", fingerprint_runtime_id: "runtime-a" } } as ProfileConfig;
    const startLocalProfile = vi.fn();
    const browser = {
      l: (_vi: string, en: string) => en,
      profiles: { "3": profile }, busyIds: [], setups: { data: { sessions: {} } }, startLocalProfile,
    } as unknown as BrowserAutomation;
    vi.mocked(request).mockResolvedValueOnce({ runtimes: [
      { runtime_id: "runtime-a", version: "150", kind: "fingerprint_chromium", valid: true },
      { runtime_id: "runtime-b", version: "151", kind: "fingerprint_chromium", valid: true },
    ] }).mockResolvedValueOnce({ ok: true, version: "Chromium/151", duration_ms: 800 });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    render(<ProfileBrowserPath browser={browser} editorProfile={profile} />);
    fireEvent.click(screen.getByRole("button", { name: "Browser version" }));
    fireEvent.change(await screen.findByRole("combobox", { name: "Profile runtime" }), { target: { value: "runtime-b" } });
    fireEvent.click(screen.getByRole("button", { name: "Test launch and close" }));
    await screen.findByText(/Launch, render and close passed/);
    expect(request).toHaveBeenCalledWith("/api/browser-runtimes/runtime-b/probe", expect.objectContaining({ method: "POST" }));
    fireEvent.click(screen.getByRole("button", { name: "Use for this profile" }));
    expect(startLocalProfile).toHaveBeenCalledWith(profile, undefined, true, "runtime-b");
  });
});
