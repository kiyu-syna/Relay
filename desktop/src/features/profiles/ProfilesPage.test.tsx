import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProfilesPage from "./ProfilesPage";
import { useProfilesController } from "./hooks/useProfilesController";
import { useBrowserAutomation } from "../browser/hooks/useBrowserAutomation";

vi.mock("./hooks/useProfilesController", () => ({ useProfilesController: vi.fn() }));
vi.mock("../browser/hooks/useBrowserAutomation", () => ({
  useBrowserAutomation: vi.fn(() => ({ profiles: {}, busyIds: [] })),
}));
vi.mock("../browser/components/ProfileSignIn", () => ({
  BrowserMessage: () => null,
  PlatformSignInStatus: () => null,
  ProfileSignInActions: () => null,
}));

const controllerMock = vi.mocked(useProfilesController);
const browserMock = vi.mocked(useBrowserAutomation);
const update = vi.fn();
afterEach(() => { browserMock.mockReturnValue({ profiles: {}, busyIds: [] } as unknown as ReturnType<typeof useBrowserAutomation>); });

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
    bulkPlatform: "auto",
    setBulkPlatform: vi.fn(),
    bulkPreview: [],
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
    updateSourceAccount: vi.fn(),
    removeSource: vi.fn(),
    addBulkSources: vi.fn(),
    testSource: vi.fn(),
  } as unknown as ReturnType<typeof useProfilesController>;
}

describe("ProfilesPage sign-in alert navigation", () => {
  it("clears search, filters to affected profiles, selects one and names its platform", async () => {
    const selectProfile = vi.fn();
    const base = controller("C:/Videos");
    const checks = [{ profile_id: "8", platform: "youtube", status: "login_required", ready: false, message: "Session expired" }];
    browserMock.mockReturnValue({ profiles: {}, busyIds: [], readinessByKey: new Map(checks.map((check) => [`${check.profile_id}:${check.platform}`, check])) } as unknown as ReturnType<typeof useBrowserAutomation>);
    const profiles = [{ id: "3", name: "Healthy account", source_count: 0, platforms: {} }, { id: "8", name: "Needs attention", source_count: 0, platforms: {} }];
    controllerMock.mockReturnValue({ ...base, selectProfile, summaries: { data: { profiles } } } as unknown as ReturnType<typeof useProfilesController>);
    const { rerender } = render(<ProfilesPage />);
    fireEvent.change(screen.getByRole("textbox", { name: "Search profiles" }), { target: { value: "Healthy" } });
    rerender(<ProfilesPage signInRequest={1} />);
    await waitFor(() => expect(selectProfile).toHaveBeenCalledWith("8"));
    expect(screen.getByRole("textbox", { name: "Search profiles" })).toHaveValue("");
    expect(screen.queryByText("Healthy account")).toBeNull();
    expect(screen.getByText("Needs attention")).toBeInTheDocument();
    expect(screen.getByText("Sign-in needed: YouTube")).toBeInTheDocument();
    controllerMock.mockReturnValue({ ...base, selectProfile, selectedId: "8", profile: { ...base.profile!, id: "8" }, summaries: { data: { profiles } } } as unknown as ReturnType<typeof useProfilesController>);
    rerender(<ProfilesPage signInRequest={1} />);
    expect(screen.getByText("Sign in again: YouTube")).toBeInTheDocument();
    expect(screen.getByText("YouTube: Session expired")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all" }));
    expect(screen.getByText("Healthy account")).toBeInTheDocument();
  });
});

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
  it("shows the redesigned delete confirmation and keeps cancellation separate from deletion", () => {
    const base = controller("C:/Videos");
    const setDeleteOpen = vi.fn();
    const deleteProfile = vi.fn();
    controllerMock.mockReturnValue({ ...base, deleteOpen: true, setDeleteOpen, deleteProfile } as unknown as ReturnType<typeof useProfilesController>);
    render(<ProfilesPage />);
    const dialog = screen.getByRole("dialog", { name: "Delete profile" });
    expect(dialog).toHaveClass("rp-delete-dialog");
    expect(within(dialog).getByText("Profile ID: 3")).toBeInTheDocument();
    expect(within(dialog).getByText("Queue history will be kept.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(setDeleteOpen).toHaveBeenCalledWith(false);
    expect(deleteProfile).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete Profile" }));
    expect(deleteProfile).toHaveBeenCalledOnce();
  });

  it("shows the TikTok copyright-wait option even when there are no tracking sources", () => {
    const updatePlatform = vi.fn();
    const base = controller("C:/Videos/Old");
    controllerMock.mockReturnValue({
      ...base,
      sources: [],
      updatePlatform,
      profile: { ...base.profile!, tiktok: { enabled: true, skip_checks: true } },
    } as unknown as ReturnType<typeof useProfilesController>);
    render(<ProfilesPage />);
    const tiktokRow = document.querySelector('[data-platform="tiktok"]') as HTMLElement;
    fireEvent.click(within(tiktokRow).getByRole("button", { name: "Options" }));
    const option = within(tiktokRow).getByRole("checkbox", { name: /Skip copyright checks/ });
    expect(option).toBeChecked();
    expect(within(tiktokRow).queryByLabelText(/Max per day/)).toBeNull();
    expect(within(tiktokRow).queryByLabelText(/Gap \(minutes\)/)).toBeNull();
    fireEvent.click(option);
    expect(updatePlatform).toHaveBeenCalledWith("tiktok", "skip_checks", false);
  });

  it("keeps posting limits available for profiles that track channels", () => {
    const base = controller("C:/Videos");
    controllerMock.mockReturnValue({
      ...base,
      sources: [{ platform: "tiktok", username: "creator" }],
      profile: { ...base.profile!, tiktok: { enabled: true } },
    } as unknown as ReturnType<typeof useProfilesController>);
    render(<ProfilesPage />);
    const row = document.querySelector('[data-platform="tiktok"]') as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "Options" }));
    expect(within(row).getByLabelText(/Max per day/)).toBeInTheDocument();
    expect(within(row).getByLabelText(/Gap \(minutes\)/)).toBeInTheDocument();
  });

  it("offers regular YouTube uploads without the Shorts conversion controls", () => {
    const updatePlatform = vi.fn();
    const base = controller("C:/Videos/Old") as unknown as { profile: Record<string, unknown> };
    controllerMock.mockReturnValue({
      ...base,
      updatePlatform,
      profile: { ...base.profile, youtube: { enabled: true, video_type: "regular" } },
    } as unknown as ReturnType<typeof useProfilesController>);
    render(<ProfilesPage />);

    const youtubeRow = document.querySelector('[data-platform="youtube"]') as HTMLElement;
    fireEvent.click(within(youtubeRow).getByRole("button", { name: /Options/ }));
    const videoType = within(youtubeRow).getByLabelText(/Landscape videos on YouTube/);
    expect(videoType).toHaveValue("regular");
    expect(within(youtubeRow).queryByLabelText("Encoding speed")).toBeNull();
    fireEvent.change(videoType, { target: { value: "shorts" } });
    expect(updatePlatform).toHaveBeenCalledWith("youtube", "video_type", "shorts");
  });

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

    for (const name of ["TikTok", "YouTube", "Facebook Reels", "X", "Instagram Reels"]) {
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
    expect(screen.queryByText("No sources yet")).toBeNull();
    expect(screen.getByText("ID: 1")).toBeInTheDocument();
    expect(screen.getByText("ID: 2")).toBeInTheDocument();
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
