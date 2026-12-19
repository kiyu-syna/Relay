import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProfilesPage from "./ProfilesPage";
import { useProfilesController } from "./hooks/useProfilesController";

vi.mock("./hooks/useProfilesController", () => ({ useProfilesController: vi.fn() }));
vi.mock("../browser/hooks/useBrowserAutomation", () => ({
  useBrowserAutomation: () => ({ profiles: {}, busyIds: [] }),
}));
vi.mock("../browser/components/ProfileSignIn", () => ({
  BrowserMessage: () => null,
  PlatformSignInStatus: () => null,
  ProfileSignInActions: () => null,
}));

const controllerMock = vi.mocked(useProfilesController);
const update = vi.fn();

function controller(saveDir: string) {
  return {
    l: (_vi: string, en: string) => en,
    summaries: { loading: false, error: "", data: { profiles: [] } },
    selectedId: "3",
    profile: {
      id: "3",
      name: "SW",
      enabled: true,
      save_dir: saveDir,
      default_captions: [],
      caption_options: {},
      tracking_sources: [],
      tiktok: {},
      youtube: {},
      facebook: {},
    },
    saving: false,
    message: "",
    messageError: false,
    createOpen: false,
    setCreateOpen: vi.fn(),
    createId: "",
    setCreateId: vi.fn(),
    createName: "",
    setCreateName: vi.fn(),
    deleteOpen: false,
    setDeleteOpen: vi.fn(),
    bulkSources: "",
    setBulkSources: vi.fn(),
    testingSource: "",
    sourceTestMessage: "",
    sourceTestError: false,
    sources: [],
    hasChanges: false,
    enabledPlatformCount: 0,
    update,
    updatePlatform: vi.fn(),
    save: vi.fn(),
    createProfile: vi.fn(),
    deleteProfile: vi.fn(),
    selectProfile: vi.fn(),
    updateSource: vi.fn(),
    updateTikTokUsername: vi.fn(),
    addSource: vi.fn(),
    removeSource: vi.fn(),
    addBulkSources: vi.fn(),
    testSource: vi.fn(),
  } as unknown as ReturnType<typeof useProfilesController>;
}

describe("ProfilesPage video folder picker", () => {
  beforeEach(() => {
    update.mockReset();
    controllerMock.mockReturnValue({
      ...controller("C:/Videos/Old"),
      sources: [{ platform: "tiktok", username: "kiyu" }],
    } as unknown as ReturnType<typeof useProfilesController>);
  });

  afterEach(() => {
    delete (window as { dyna?: unknown }).dyna;
  });

  it("puts the chosen folder into the profile", async () => {
    const selectFolder = vi.fn().mockResolvedValue("D:/Relay/Profile 3");
    (window as unknown as { dyna: object }).dyna = { selectFolder };
    render(<ProfilesPage />);

    fireEvent.click(screen.getByRole("button", { name: /Choose folder/ }));

    await waitFor(() => expect(update).toHaveBeenCalledWith({ save_dir: "D:/Relay/Profile 3" }));
    expect(selectFolder).toHaveBeenCalledWith("C:/Videos/Old");
  });

  it("keeps the current folder when the dialog is cancelled", async () => {
    const selectFolder = vi.fn().mockResolvedValue(null);
    (window as unknown as { dyna: object }).dyna = { selectFolder };
    render(<ProfilesPage />);

    fireEvent.click(screen.getByRole("button", { name: /Choose folder/ }));

    await waitFor(() => expect(selectFolder).toHaveBeenCalled());
    expect(update).not.toHaveBeenCalled();
  });

  it("disables the button outside the desktop app", () => {
    render(<ProfilesPage />);

    expect(screen.getByRole("button", { name: /Choose folder/ })).toBeDisabled();
  });
});

describe("ProfilesPage publishing platforms", () => {
  it("lists X and Instagram beside the first three, and lets the X video length be set once X is on", () => {
    const updatePlatform = vi.fn();
    const base = controller("C:/Videos/Old") as unknown as { profile: Record<string, unknown> };
    controllerMock.mockReturnValue({
      ...base,
      updatePlatform,
      sources: [{ platform: "tiktok", username: "kiyu" }],
      profile: { ...base.profile, x: { enabled: true, max_video_seconds: 140 }, instagram: { enabled: false } },
    } as unknown as ReturnType<typeof useProfilesController>);
    render(<ProfilesPage />);

    for (const name of ["TikTok", "YouTube Shorts", "Facebook Reels", "X", "Instagram Reels"]) {
      expect(screen.getAllByText(name, { exact: true }).length).toBeGreaterThan(0);
    }
    // The per-platform options are folded away until their "Options" button is pressed.
    expect(screen.queryByLabelText(/Longest video/)).toBeNull();
    const xRow = document.querySelector('[data-platform="x"]') as HTMLElement;
    fireEvent.click(within(xRow).getByRole("button", { name: /Options|Tùy chọn/ }));
    const length = screen.getByLabelText(/Longest video/) as HTMLInputElement;
    expect(length.value).toBe("140");
    fireEvent.change(length, { target: { value: "600" } });
    expect(updatePlatform).toHaveBeenCalledWith("x", "max_video_seconds", 600);
  });
});

describe("ProfilesPage profile list", () => {
  function withProfiles() {
    const base = controller("C:/Videos/Old") as unknown as { summaries: { data: unknown } };
    const item = (id: string, name: string) => ({
      id,
      name,
      enabled: true,
      platforms: { tiktok: true },
      source_count: 0,
      check_interval_minutes: 15,
    });
    controllerMock.mockReturnValue({
      ...base,
      summaries: { loading: false, error: "", data: { profiles: [item("1", "Kiyu"), item("2", "Jett")] } },
    } as unknown as ReturnType<typeof useProfilesController>);
  }

  beforeEach(withProfiles);

  it("filters the list by what is typed in the search box", () => {
    render(<ProfilesPage />);
    expect(screen.getAllByRole("button", { name: /Kiyu|Jett/ }).length).toBe(2);

    fireEvent.change(screen.getByLabelText("Search profiles"), { target: { value: "jet" } });

    expect(screen.queryByRole("button", { name: /Kiyu/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Jett/ })).toBeTruthy();
  });

  it("shows an empty note when nothing matches", () => {
    render(<ProfilesPage />);
    fireEvent.change(screen.getByLabelText("Search profiles"), { target: { value: "zzz" } });
    expect(screen.getByText("No matching profiles.")).toBeTruthy();
  });

  it("has one list with no Tracking / Regular split", () => {
    render(<ProfilesPage />);
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.queryByText(/Douyin tracking|Regular posting/)).toBeNull();
    expect(screen.getAllByText("No sources yet").length).toBe(2);
  });

  it("opens the more-options menu with delete only", () => {
    render(<ProfilesPage />);
    fireEvent.click(screen.getByRole("button", { name: "More options" }));
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Delete Profile"]);
  });

  it("shows the sources card for every profile, even when it is empty", () => {
    render(<ProfilesPage />);
    expect(screen.getByRole("heading", { name: /Tracking sources/ })).toBeTruthy();
  });
});
