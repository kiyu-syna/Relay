import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TranslatedVideos from "./TranslatedVideos";
import { request } from "../../shared/api/client";
import { usePolling } from "../../shared/hooks/usePolling";
import {
  DEFAULT_FILTERS,
  type DiscoverySnapshot,
  type DiscoveryVideo,
  filterVideos,
  loadFilters,
  nextSort,
  sortVideos,
} from "./discoveryModel";
import DiscoveryPage from "./DiscoveryPage";

const dynaCutState = { loaded: true, installed: true, enabled: true };
vi.mock("../../shared/integrations/dynaCut", () => ({ useDynaCut: () => dynaCutState }));
vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
vi.mock("../../shared/hooks/usePolling", () => ({ usePolling: vi.fn() }));
vi.mock("../../shared/i18n", () => ({ useI18n: () => ({ l: (_vi: string, en: string) => en }) }));

const requestMock = vi.mocked(request);
const pollingMock = vi.mocked(usePolling);

function video(id: string, over: Partial<DiscoveryVideo> = {}): DiscoveryVideo {
  return {
    aweme_id: id,
    desc: `video ${id}`,
    author: "author",
    cover_url: "",
    likes: 1000,
    comments: 0,
    shares: 100,
    collects: 0,
    followers: 500,
    duration_s: 20,
    width: 1080,
    height: 1920,
    create_time: 1_800_000_000,
    already_used: false,
    rate: 100,
    is_new: true,
    ...over,
  };
}

const snapshot: DiscoverySnapshot = {
  settings: {
    profile_id: "3",
    tab: "general",
    sort_type: 0,
    publish_time: 0,
    duration: 0,
    scope: 0,
    content: 0,
    keywords: ["无畏契约"],
    auto_enabled: false,
    search_hours: 2,
    skip_seen: true,
  },
  status: { busy: false, task: "", message: "", error: "", last_search_at: 0, next_run_at: 0 },
  videos: [video("many", { shares: 1500 }), video("few", { likes: 400, is_new: false })],
};

/** The profile list sits in a dialog: open it, make sure P3 is ticked, close it. */
function choosePublishProfile(scope: ReturnType<typeof within>) {
  fireEvent.click(scope.getByRole("button", { name: /(Choose|Change) profiles/ }));
  const profile = screen.getByRole<HTMLInputElement>("checkbox", { name: "P3 SW" });
  if (!profile.checked) fireEvent.click(profile);
  fireEvent.click(screen.getByRole("button", { name: /^Done/ }));
}

describe("filters and sorting", () => {
  it("combines the filters", () => {
    const videos = [
      video("a"),
      video("wide", { width: 1920, height: 1080 }),
      video("used", { already_used: true }),
      video("long", { duration_s: 200 }),
    ];
    const kept = filterVideos(videos, { ...DEFAULT_FILTERS, verticalOnly: true, maxSeconds: 60 });
    expect(kept.map((item) => item.aweme_id)).toEqual(["a"]);
  });

  it("sorts largest first, then smallest, then back to the ranked order", () => {
    const first = nextSort(null, "likes");
    const second = nextSort(first, "likes");
    expect([first, second, nextSort(second, "likes")]).toEqual([
      { key: "likes", descending: true },
      { key: "likes", descending: false },
      null,
    ]);
    const videos = [video("small", { likes: 1 }), video("big", { likes: 9 })];
    expect(sortVideos(videos, first).map((item) => item.aweme_id)).toEqual(["big", "small"]);
    expect(sortVideos(videos, null)).toBe(videos);
  });

  it("drops saved filters that no longer exist", () => {
    localStorage.setItem("dyna-discovery-filters", JSON.stringify({ share: "1/1", status: "rising" }));
    expect(loadFilters()).toEqual(DEFAULT_FILTERS);
  });
});

describe("DiscoveryPage", () => {
  beforeEach(() => {
    localStorage.clear();
    requestMock.mockReset();
    requestMock.mockResolvedValue({ ok: true } as never);
    pollingMock.mockImplementation(
      (path) =>
        ({
          data: path === "/api/discovery" ? snapshot : String(path).startsWith("/api/publisher/jobs") ? { jobs: [], total: 0 } : { profiles: [{ id: "3", name: "SW", available: true, platforms: { tiktok: true } }] },
          error: "",
          loading: false,
          refresh: vi.fn(),
          setData: vi.fn(),
        }) as never,
    );
  });

  it("translates a Vietnamese keyword before saving it and starting a search", async () => {
    requestMock.mockImplementation(async (path) =>
      (path === "/api/discovery/translate-keyword" ? { keyword: "足球" } : { ok: true }) as never,
    );
    render(<DiscoveryPage />);
    const input = screen.getByRole("textbox", { name: "Add keyword" });
    fireEvent.change(input, { target: { value: "bóng đá" } });
    fireEvent.keyDown(input, { key: "Enter" });

    await waitFor(() => expect(requestMock).toHaveBeenCalledWith("/api/discovery/run", { method: "POST", body: { action: "search" } }));
    const keywordCalls = requestMock.mock.calls.filter(([path]) => String(path).startsWith("/api/discovery/"));
    expect(keywordCalls.map(([path]) => path)).toEqual([
      "/api/discovery/translate-keyword",
      "/api/discovery/settings",
      "/api/discovery/run",
    ]);
    expect(keywordCalls[1]?.[1]?.body).toEqual({ keywords: ["无畏契约", "足球"] });
    expect(keywordCalls[2]?.[1]?.body).toEqual({ action: "search" });
  });

  it("has one scan button and one list: no re-checking, channels or momentum", () => {
    render(<DiscoveryPage />);
    const scanButton = screen.getByRole("button", { name: /Scan videos/ });
    expect(scanButton).toBeEnabled();
    expect(scanButton.closest(".disc-keywords")).toBeInTheDocument();
    expect(screen.queryByText(/Check again|watched channel|Momentum|Acceleration/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
  });

  describe("descriptions in Vietnamese", () => {
    function withTranslation() {
      const translated: DiscoverySnapshot = {
        ...snapshot,
        videos: [
          video("many", { desc: "今天的比赛太精彩了", desc_vi: "Trận đấu hôm nay hấp dẫn quá" }),
          video("few"),
        ],
      };
      pollingMock.mockImplementation(
        (path) =>
          ({
            data: path === "/api/discovery" ? translated : { profiles: [{ id: "3", name: "SW", available: true, platforms: { tiktok: true } }] },
            error: "",
            loading: false,
            refresh: vi.fn(),
            setData: vi.fn(),
          }) as never,
      );
    }

    it("shows the translation in the table and the original only on hover", () => {
      withTranslation();
      render(<DiscoveryPage />);
      const text = screen.getByText("Trận đấu hôm nay hấp dẫn quá");
      expect(text).toHaveAttribute("title", expect.stringContaining("今天的比赛太精彩了"));
      expect(screen.queryByText("今天的比赛太精彩了")).not.toBeInTheDocument();
    });

    it("keeps the original text for a video that is not translated yet", () => {
      withTranslation();
      render(<DiscoveryPage />);
      expect(screen.getByText("video few")).toBeInTheDocument();
    });

    it("shows both in the player, the original first", () => {
      withTranslation();
      vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => undefined);
      requestMock.mockImplementation((path) =>
        Promise.resolve((String(path).endsWith("/play-urls") ? { urls: [] } : { ok: true }) as never),
      );
      render(<DiscoveryPage />);
      fireEvent.click(screen.getAllByRole("button", { name: "Watch" })[1]);
      const side = within(screen.getByRole("dialog", { name: "Watch video" }));
      const original = side.getByText("今天的比赛太精彩了");
      const translated = side.getByText("Trận đấu hôm nay hấp dẫn quá");
      expect(original.compareDocumentPosition(translated) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(original.closest("section")).toHaveClass("original");
      expect(translated.closest("section")).toHaveClass("translated");
    });
  });

  it("starts a scan", async () => {
    render(<DiscoveryPage />);
    fireEvent.click(screen.getByRole("button", { name: /Scan videos/ }));
    await waitFor(() =>
      expect(requestMock).toHaveBeenCalledWith("/api/discovery/run", { method: "POST", body: { action: "search" } }),
    );
  });

  it("offers Douyin's filter panel and saves a choice", async () => {
    render(<DiscoveryPage />);
    for (const name of ["Sort", "Posted within", "Duration"]) {
      expect(screen.getByRole("combobox", { name })).toBeInTheDocument();
    }
    const duration = screen.getByRole("combobox", { name: "Duration" });
    expect(duration).toHaveDisplayValue("Any");
    fireEvent.change(duration, { target: { value: "2" } });
    await waitFor(() =>
      expect(requestMock).toHaveBeenCalledWith("/api/discovery/settings", { method: "PUT", body: { duration: 2 } }),
    );
  });

  it("filters by likes and sends only what is chosen", async () => {
    const openPublish = vi.fn();
    render(<DiscoveryPage onOpenPublish={openPublish} />);
    fireEvent.change(screen.getByLabelText("Min likes"), { target: { value: "500" } });
    expect(screen.queryByText("video few")).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Select video many"));
    fireEvent.click(screen.getByRole("button", { name: /Send to Publish/ }));

    await waitFor(() => expect(openPublish).toHaveBeenCalled());
    expect(requestMock).toHaveBeenCalledWith("/api/discovery/send-to-publish", {
      method: "POST",
      body: { video_ids: ["many"] },
    });
  });

  it("puts likes, shares and saves right after the video and sorts by a column", () => {
    render(<DiscoveryPage />);
    const names = screen.getAllByRole("columnheader").map((cell) => cell.textContent?.trim());
    expect(names.slice(1, 5)).toEqual(["Video", "Like", "Share", "Saves"]);

    const firstRow = () => screen.getAllByRole("row")[1].textContent;
    expect(firstRow()).toContain("video many");
    // "few" has fewer shares, so smallest-first brings it to the top.
    const shareSort = screen.getByRole("button", { name: "Share" });
    fireEvent.click(shareSort);
    fireEvent.click(shareSort);
    expect(firstRow()).toContain("video few");
  });

  // These walk through the whole watch dialog; on a busy machine they come close to the 5 s default.
  describe("watching inside the app", { timeout: 20_000 }, () => {
    const dialog = () => screen.queryByRole("dialog", { name: "Watch video" });

    it("shows the finished edit beside the original and publishes it from there", async () => {
      const before = pollingMock.getMockImplementation()!;
      pollingMock.mockImplementation((path, ...rest) =>
        path === "/api/edit-batches"
          ? ({
              data: { batches: [{ id: "b", status: "done", message: "", videos: [{ video_id: "many", state: "done", output_path: "C:/out/many.mp4", progress: 100 }] }] },
              error: "",
              loading: false,
              refresh: vi.fn(),
              setData: vi.fn(),
            } as never)
          : before(path, ...rest),
      );
      function Window() {
        const [open, setOpen] = useState(false);
        return (
          <>
            <DiscoveryPage />
            <TranslatedVideos open={open} onOpenChange={setOpen} onOpenPublish={vi.fn()} onSettings={vi.fn()} />
          </>
        );
      }
      render(<Window />);
      // The list of translated videos waits behind the button in the corner.
      expect(screen.queryByRole("complementary", { name: "Translated videos" })).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /Translated videos/ }));
      const tray = screen.getByRole("complementary", { name: "Translated videos" });
      expect(within(tray).getByRole("button", { name: "Publish" })).toBeInTheDocument();
      fireEvent.click(within(tray).getByTitle("Minimise"));

      fireEvent.click(screen.getAllByRole("button", { name: "Watch" })[1]);
      expect(within(dialog()!).getByText("Edited")).toBeInTheDocument();

      const window_ = within(dialog()!);
      const send = window_.getByRole("button", { name: "Publish now" });
      expect(send).toBeDisabled();
      const caption = window_.getByRole("textbox", { name: "Caption" });
      fireEvent.change(caption, { target: { value: "new words" } });
      // A space in the description is a space, not "select this video".
      expect(fireEvent.keyDown(caption, { key: " " })).toBe(true);
      choosePublishProfile(window_);
      requestMock.mockResolvedValue({ job_count: 1, file_count: 1 } as never);
      fireEvent.click(send);

      await waitFor(() => expect(window_.getByText("Queued for publishing (1 jobs).")).toBeInTheDocument());
      expect(requestMock).toHaveBeenCalledWith(
        "/api/publisher/jobs",
        expect.objectContaining({
          body: expect.objectContaining({
            items: [{ file_path: "C:/out/many.mp4", caption: "new words", scheduled_at: "" }],
            targets: [{ profile_id: "3", platforms: ["tiktok"] }],
          }),
        }),
      );
      // Not twice by a second press.
      expect(send).toBeDisabled();

      // A saved set of hashtags is added under typed words and taken out again.
      fireEvent.change(caption, { target: { value: "#valorant #fyp" } });
      fireEvent.click(window_.getByRole("button", { name: /Save as template/ }));
      fireEvent.change(window_.getByRole("textbox", { name: "Template name" }), { target: { value: "Game" } });
      fireEvent.click(window_.getByRole("button", { name: "Save" }));
      fireEvent.change(caption, { target: { value: "typed by hand" } });
      const chip = window_.getByRole("button", { name: "Game" });
      fireEvent.click(chip);
      expect(caption).toHaveValue("typed by hand\n#valorant #fyp");
      fireEvent.click(chip);
      expect(caption).toHaveValue("typed by hand");
    });
    const player = () => document.querySelector<HTMLVideoElement>(".disc-stage video");
    const embed = () => screen.queryByTitle("Douyin player");
    const links = ["https://cdn.example/a.mp4", "https://cdn.example/b.mp4"];

    beforeEach(() => {
      // jsdom has no media engine.
      vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => undefined);
      requestMock.mockImplementation((path) =>
        Promise.resolve((String(path).endsWith("/play-urls") ? { urls: links } : { ok: true }) as never),
      );
    });

    const open = () => fireEvent.click(screen.getAllByRole("button", { name: "Watch" })[1]);

    it("opens the video from anywhere on its row, not from the tick box", () => {
      render(<DiscoveryPage />);
      fireEvent.click(screen.getByLabelText("Select video many"));
      expect(dialog()).not.toBeInTheDocument();
      fireEvent.click(screen.getByText("video many"));
      expect(dialog()).toBeInTheDocument();
    });

    it("plays a video over the table without opening the browser", async () => {
      const openExternal = vi.fn().mockResolvedValue({ ok: true });
      window.dyna = { openExternal } as never;
      render(<DiscoveryPage />);
      expect(dialog()).not.toBeInTheDocument();
      open();
      expect(dialog()).toBeInTheDocument();
      await waitFor(() => expect(player()?.getAttribute("src")).toBe(links[0]));
      expect(requestMock).toHaveBeenCalledWith("/api/discovery/videos/many/play-urls");
      expect(embed()).not.toBeInTheDocument();
      expect(openExternal).not.toHaveBeenCalled();

      fireEvent.click(within(dialog()!).getByRole("button", { name: /Open on Douyin/ }));
      expect(openExternal).toHaveBeenCalledWith("https://www.douyin.com/video/many");
    });

    it("edits the watched video straight from the player", async () => {
      render(<DiscoveryPage />);
      open();
      fireEvent.click(within(dialog()!).getByRole("button", { name: "Auto translate" }));
      // The settings column is there at once, before anything has answered.
      expect(within(dialog()!).getByRole("status")).toHaveTextContent("Opening the settings");
      await waitFor(() =>
        expect(requestMock).toHaveBeenCalledWith("/api/edit-batches", {
          method: "POST",
          body: { video_ids: ["many"] },
        }),
      );
    });

    it("publishes a video that is not edited from its window", async () => {
      render(<DiscoveryPage />);
      open();
      const box = within(dialog()!);
      expect(box.queryByRole("textbox", { name: "Caption" })).not.toBeInTheDocument();
      fireEvent.click(box.getByRole("button", { name: "Publish now" }));
      fireEvent.change(box.getByRole("textbox", { name: "Caption" }), { target: { value: "as it is" } });
      // The targets of the last video stay chosen.
      choosePublishProfile(box);
      // The first is the button that opened the column, the last one sends.
      fireEvent.click(box.getAllByRole("button", { name: "Publish now" }).at(-1)!);
      await waitFor(() => expect(box.getByText("Downloading, then it is queued.")).toBeInTheDocument());
      expect(requestMock).toHaveBeenCalledWith(
        "/api/discovery/publish",
        expect.objectContaining({ body: expect.objectContaining({ items: [{ video_id: "many", caption: "as it is", scheduled_at: "" }] }) }),
      );
    });

    it("follows the download, then shows where the video stands on each platform", async () => {
      const before = pollingMock.getMockImplementation()!;
      let session = { status: "preparing", items: [{ video_id: "few", status: "downloading" }] } as object;
      let jobs: object[] = [];
      pollingMock.mockImplementation((path, ...rest) => {
        const data = String(path).startsWith("/api/publisher/douyin-selections/") ? { session } : path.startsWith("/api/publisher/jobs") ? { jobs } : null;
        return data ? ({ data, error: "", loading: false, refresh: vi.fn(), setData: vi.fn() } as never) : before(path, ...rest);
      });
      requestMock.mockImplementation((path) =>
        Promise.resolve((String(path).endsWith("/play-urls") ? { urls: links } : { ok: true, session_id: "s1" }) as never),
      );
      render(<DiscoveryPage />);
      fireEvent.click(screen.getAllByRole("button", { name: "Watch" })[0]);
      const box = within(dialog()!);
      fireEvent.click(box.getByRole("button", { name: "Publish now" }));
      const caption = box.getByRole("textbox", { name: "Caption" });
      fireEvent.change(caption, { target: { value: "follow me" } });
      choosePublishProfile(box);
      fireEvent.click(box.getAllByRole("button", { name: "Publish now" }).at(-1)!);
      await waitFor(() => expect(box.getByText("Downloading...")).toBeInTheDocument());

      session = { status: "published", items: [], publish_result: { jobs: [{ profile_id: "3", video_id: "many" }] } };
      jobs = [{ profile_id: "3", video_id: "many", status: "uploading", active: true, enabled_platforms: ["tiktok"], platforms: { tiktok: { status: "uploading" } } }];
      // The mocked polling does not tick by itself; typing renders the window again.
      fireEvent.change(caption, { target: { value: "follow me!" } });
      const list = box.getByRole("list", { name: "Publish status" });
      expect(list).toHaveTextContent("TikTok");
      expect(within(list).getByRole("button", { name: "Stop" })).toBeInTheDocument();

      // Once it is up, the platform is a link to the post.
      const openExternal = vi.fn().mockResolvedValue({ ok: true });
      window.dyna = { openExternal } as never;
      jobs = [{ profile_id: "3", video_id: "many", status: "completed", enabled_platforms: ["tiktok"], platforms: { tiktok: { status: "success", post_url: "https://tiktok.example/p/1" } } }];
      fireEvent.change(caption, { target: { value: "follow me!!" } });
      fireEvent.click(box.getByRole("link", { name: /TikTok/ }));
      expect(openExternal).toHaveBeenCalledWith("https://tiktok.example/p/1");
    });

    it("changes video, selects and closes from the keyboard", async () => {
      render(<DiscoveryPage />);
      open();
      expect(within(dialog()!).getByText("1 / 2")).toBeInTheDocument();
      fireEvent.keyDown(window, { key: "ArrowUp" });
      expect(within(dialog()!).getByText("1 / 2")).toBeInTheDocument();

      fireEvent.keyDown(window, { key: "ArrowDown" });
      expect(within(dialog()!).getByText("2 / 2")).toBeInTheDocument();
      await waitFor(() => expect(requestMock).toHaveBeenCalledWith("/api/discovery/videos/few/play-urls"));

      fireEvent.keyDown(window, { key: " " });
      expect(screen.getByLabelText("Select video few")).toBeChecked();
      expect(screen.getByLabelText("Select video many")).not.toBeChecked();
      // Holding the key down must not flip the choice over and over.
      fireEvent.keyDown(window, { key: " ", repeat: true });
      expect(screen.getByLabelText("Select video few")).toBeChecked();

      fireEvent.keyDown(window, { key: "Escape" });
      expect(dialog()).not.toBeInTheDocument();
      expect(screen.getByText("video few").closest("tr")).toHaveClass("picked");
      // The mark of the watched row goes with the window.
      expect(screen.getByText("video few").closest("tr")).not.toHaveClass("watched");
    });

    it("follows the order the table is sorted in", () => {
      render(<DiscoveryPage />);
      const shareSort = screen.getByRole("button", { name: "Share" });
      fireEvent.click(shareSort);
      fireEvent.click(shareSort);
      fireEvent.click(screen.getAllByRole("button", { name: "Watch" })[1]);
      expect(within(dialog()!).getByText("video few")).toBeInTheDocument();
    });

    it("tries the next link, then Douyin's player", async () => {
      render(<DiscoveryPage />);
      open();
      await waitFor(() => expect(player()?.getAttribute("src")).toBe(links[0]));
      fireEvent.error(player()!);
      await waitFor(() => expect(player()?.getAttribute("src")).toBe(links[1]));
      fireEvent.error(player()!);
      await waitFor(() => expect(embed()).toBeInTheDocument());
      expect(embed()).toHaveAttribute("src", "https://open.douyin.com/player/video?vid=many&autoplay=0");
      expect(embed()?.getAttribute("sandbox")).not.toMatch(/popups|top-navigation/);

      // The next video starts again with the direct link.
      fireEvent.keyDown(window, { key: "ArrowDown" });
      await waitFor(() => expect(player()?.getAttribute("src")).toBe(links[0]));
      expect(embed()).not.toBeInTheDocument();
    });

    it("uses Douyin's player when the links cannot be had", async () => {
      requestMock.mockRejectedValue(new Error("404"));
      render(<DiscoveryPage />);
      open();
      await waitFor(() => expect(embed()).toBeInTheDocument());
    });
  });

  it("adds a keyword on Enter", async () => {
    requestMock.mockImplementation(async (path) =>
      (path === "/api/discovery/translate-keyword" ? { keyword: "瓦" } : { ok: true }) as never,
    );
    render(<DiscoveryPage />);
    fireEvent.change(screen.getByLabelText("Add keyword"), { target: { value: "瓦" } });
    fireEvent.keyDown(screen.getByLabelText("Add keyword"), { key: "Enter" });
    await waitFor(() =>
      expect(requestMock).toHaveBeenCalledWith("/api/discovery/settings", { method: "PUT", body: { keywords: ["无畏契约", "瓦"] } }),
    );
  });
});

describe("without DynaCut", () => {
  beforeEach(() => {
    dynaCutState.enabled = false;
    return () => {
      dynaCutState.enabled = true;
    };
  });

  it("offers no translation and asks DynaCut for nothing", () => {
    requestMock.mockReset();
    pollingMock.mockImplementation(
      (path: string) =>
        ({ data: path === "/api/discovery" ? snapshot : undefined, error: "", loading: false, refresh: vi.fn() }) as never,
    );
    render(<DiscoveryPage />);
    expect(screen.queryByRole("button", { name: /Auto translate/ })).toBeNull();
    expect(requestMock).not.toHaveBeenCalledWith("/api/edit-batches", expect.anything());
  });
});
