import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import type { CalendarOverview } from "../../shared/types/calendar";
import CalendarPage from "./CalendarPage";

vi.mock("../../shared/api/client", () => ({
  request: vi.fn(),
  formatDateTime: (value?: string) => value || "-",
}));
vi.mock("../../shared/i18n", () => ({
  useI18n: () => ({ l: (_vi: string, en: string) => en }),
}));
const refresh = vi.fn().mockResolvedValue(undefined);
let overview: CalendarOverview;
vi.mock("../../shared/hooks/usePolling", () => ({
  usePolling: () => ({ data: overview, error: "", loading: false, refresh, setData: vi.fn() }),
}));

const requestMock = vi.mocked(request);

function video(id: string, scheduledAt: string, extra: Record<string, unknown> = {}) {
  return {
    profile_id: "1",
    video_id: id,
    status: "scheduled",
    scheduled_at: scheduledAt,
    caption: `Caption ${id}`,
    batch_name: "Batch",
    enabled_platforms: ["tiktok"],
    platforms: {},
    active: false,
    media_available: false,
    ...extra,
  };
}

function dataTransfer() {
  return { setData: vi.fn(), getData: vi.fn(), effectAllowed: "", dropEffect: "" };
}

function cellOf(dayNumber: string) {
  const cell = [...document.querySelectorAll(".calendar-cell:not(.other-month)")].find(
    (element) => element.querySelector(".calendar-day-number")?.textContent === dayNumber,
  );
  if (!cell) throw new Error(`no cell for day ${dayNumber}`);
  return cell as HTMLElement;
}

describe("CalendarPage", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 9, 14, 20, 0));
    requestMock.mockReset();
    refresh.mockClear();
    overview = {
      items: [video("a", new Date(2026, 9, 16, 17, 0).toISOString())],
      unscheduled: [video("u", "", { status: "unscheduled" })],
      profiles: {
        "1": {
          name: "Creator",
          daily_limits: { tiktok: 1, facebook: 0, youtube: 0 },
          min_gaps: { tiktok: 0, facebook: 0, youtube: 0 },
          publish_hours: ["19:30"],
          enabled_platforms: ["tiktok"],
        },
      },
    } as unknown as CalendarOverview;
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows the video on its day, the unscheduled list and how long the calendar lasts", () => {
    render(<CalendarPage />);

    expect(within(cellOf("16")).getByText("17:00")).toBeTruthy();
    expect(within(cellOf("16")).getByText("1/1")).toBeTruthy();
    expect(screen.getByText(/Unscheduled · 1/)).toBeTruthy();
    expect(screen.getByText("Caption u")).toBeTruthy();
    expect(screen.getByText(/Scheduled for the next 3 days/)).toBeTruthy();
    expect(screen.getByText(/Creator is running out: only 3 days have videos/)).toBeTruthy();
  });

  it("moves a scheduled video to another day keeping its time", async () => {
    requestMock.mockResolvedValue({ applied: true, warnings: [], moved: [] });
    render(<CalendarPage />);
    const transfer = dataTransfer();

    fireEvent.dragStart(document.querySelector(".calendar-card") as HTMLElement, { dataTransfer: transfer });
    fireEvent.dragOver(cellOf("20"), { dataTransfer: transfer });
    fireEvent.drop(cellOf("20"), { dataTransfer: transfer });

    await waitFor(() => expect(requestMock).toHaveBeenCalled());
    const [path, options] = requestMock.mock.calls[0] as [string, { body: { moves: Array<Record<string, string>> } }];
    expect(path).toBe("/api/calendar/move");
    const move = options.body.moves[0];
    expect(move.video_id).toBe("a");
    expect(new Date(move.scheduled_at).getDate()).toBe(20);
    expect(new Date(move.scheduled_at).getHours()).toBe(17);
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("drops an unscheduled video onto a day with the profile's default hour", async () => {
    requestMock.mockResolvedValue({ applied: true, warnings: [], moved: [] });
    render(<CalendarPage />);
    const transfer = dataTransfer();

    fireEvent.dragStart(document.querySelector(".calendar-unscheduled-card") as HTMLElement, {
      dataTransfer: transfer,
    });
    fireEvent.drop(cellOf("22"), { dataTransfer: transfer });

    await waitFor(() => expect(requestMock).toHaveBeenCalled());
    const body = (requestMock.mock.calls[0][1] as { body: { moves: Array<Record<string, string>> } }).body;
    expect(new Date(body.moves[0].scheduled_at).getHours()).toBe(19);
    expect(new Date(body.moves[0].scheduled_at).getMinutes()).toBe(30);
  });

  it("does not move a video onto a day that is over", async () => {
    render(<CalendarPage />);
    const transfer = dataTransfer();

    fireEvent.dragStart(document.querySelector(".calendar-card") as HTMLElement, { dataTransfer: transfer });
    fireEvent.drop(cellOf("10"), { dataTransfer: transfer });

    expect(requestMock).not.toHaveBeenCalled();
    expect(await screen.findByRole("alert")).toBeTruthy();
  });

  it("asks before going over the daily limit and then sends the confirmed move", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    requestMock
      .mockResolvedValueOnce({ applied: false, warnings: [{ message: "P1 over limit" }], moved: [] })
      .mockResolvedValueOnce({ applied: true, warnings: [], moved: [] });
    render(<CalendarPage />);
    const transfer = dataTransfer();

    fireEvent.dragStart(document.querySelector(".calendar-unscheduled-card") as HTMLElement, {
      dataTransfer: transfer,
    });
    fireEvent.drop(cellOf("16"), { dataTransfer: transfer });

    await waitFor(() => expect(requestMock).toHaveBeenCalledTimes(2));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("P1 over limit"));
    expect((requestMock.mock.calls[1][1] as { body: { allow_over_limit: boolean } }).body.allow_over_limit).toBe(true);
    confirm.mockRestore();
  });

  it("takes a scheduled video off the calendar when dropped on the unscheduled list", async () => {
    requestMock.mockResolvedValue({ applied: true, warnings: [], moved: [] });
    render(<CalendarPage />);
    const transfer = dataTransfer();

    fireEvent.dragStart(document.querySelector(".calendar-card") as HTMLElement, { dataTransfer: transfer });
    const list = document.querySelector(".calendar-unscheduled-list") as HTMLElement;
    fireEvent.dragOver(list, { dataTransfer: transfer });
    fireEvent.drop(list, { dataTransfer: transfer });

    await waitFor(() => expect(requestMock).toHaveBeenCalled());
    const body = (requestMock.mock.calls[0][1] as { body: { moves: Array<Record<string, unknown>> } }).body;
    expect(body.moves[0]).toEqual({ profile_id: "1", video_id: "a", scheduled_at: null });
  });

  it("opens the day panel with the video's actions", () => {
    render(<CalendarPage />);

    fireEvent.click(within(cellOf("16")).getByText("17:00"));

    expect(within(document.querySelector(".calendar-day-panel") as HTMLElement).getByText("Publish now")).toBeTruthy();
    expect(screen.getByText("Take off the calendar")).toBeTruthy();
    expect(screen.getByText("Caption a")).toBeTruthy();
  });

  it("opens the auto-schedule dialog for the unscheduled videos", () => {
    render(<CalendarPage />);

    fireEvent.click(screen.getByText(/Auto-schedule \(1\)/));

    expect(screen.getByText("Auto-schedule 1 videos")).toBeTruthy();
    expect(screen.getByText("Preview")).toBeTruthy();
  });

  it("creates a publish-now job straight from the calendar", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    (window as unknown as { dyna: unknown }).dyna = { selectMedia: vi.fn().mockResolvedValue(["C:/videos/new.mp4"]) };
    requestMock.mockResolvedValue({ ok: true, job_count: 1 });
    render(<CalendarPage />);

    fireEvent.click(cellOf("22"));
    fireEvent.click(screen.getByLabelText("Publish now"));
    fireEvent.click(await screen.findByText("Choose videos..."));
    const caption = await screen.findByPlaceholderText("Caption");
    fireEvent.change(caption, { target: { value: "My caption #fyp" } });
    fireEvent.click(screen.getByLabelText("TikTok"));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Publish now" }));

    await waitFor(() => expect(requestMock).toHaveBeenCalled());
    const [path, options] = requestMock.mock.calls[0] as [string, { body: Record<string, unknown> }];
    expect(path).toBe("/api/publisher/jobs");
    expect(options.body.hold_unscheduled).toBe(false);
    expect(options.body.items).toEqual([
      { file_path: "C:/videos/new.mp4", caption: "My caption #fyp", scheduled_at: "" },
    ]);
    expect(options.body.targets).toEqual([{ profile_id: "1", platforms: ["tiktok"] }]);
    expect(confirm).toHaveBeenCalled();
    confirm.mockRestore();
    delete (window as unknown as { dyna?: unknown }).dyna;
  });

  it("clicking a day opens the new-job dialog for that day with the schedule option selected", () => {
    render(<CalendarPage />);

    fireEvent.click(cellOf("22"));

    expect((screen.getByLabelText("At a time") as HTMLInputElement).checked).toBe(true);
  });

  it("publishes an unscheduled video right away from its card", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    requestMock.mockResolvedValue({ ok: true });
    render(<CalendarPage />);

    fireEvent.click(
      within(document.querySelector(".calendar-unscheduled-card") as HTMLElement).getByText("Publish now"),
    );

    await waitFor(() => expect(requestMock).toHaveBeenCalled());
    expect(requestMock).toHaveBeenCalledWith("/api/publisher/jobs/schedule", {
      method: "POST",
      body: { profile_id: "1", video_id: "u", publish_now: true },
    });
    confirm.mockRestore();
  });
});
