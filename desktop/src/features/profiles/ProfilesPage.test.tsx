import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProfilesPage from "./ProfilesPage";
import { useProfilesController } from "./hooks/useProfilesController";

vi.mock("./hooks/useProfilesController", () => ({ useProfilesController: vi.fn() }));
vi.mock("../browser/hooks/useBrowserAutomation", () => ({ useBrowserAutomation: () => ({ profiles: {}, busyIds: [] }) }));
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
    controllerMock.mockReturnValue(controller("C:/Videos/Old"));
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
