import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import SettingsPage from "./SettingsPage";

vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
vi.mock("../../shared/i18n", () => ({
  useI18n: () => ({ l: (_vi: string, en: string) => en }),
}));
vi.mock("./IntegrationsSection", () => ({ default: () => null }));
vi.mock("./TranslationApiSection", () => ({ default: () => <div data-testid="translation-api" /> }));

const requestMock = vi.mocked(request);
const storedSettings = {
  UI_THEME: "dark",
  UI_LANGUAGE: "vi",
};

function renderPage(props: Partial<Parameters<typeof SettingsPage>[0]> = {}) {
  return render(
    <SettingsPage theme="dark" language="vi" onTheme={vi.fn()} onLanguage={vi.fn()} {...props} />,
  );
}

describe("SettingsPage autosave", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    requestMock.mockReset();
    requestMock.mockImplementation(async (path: string, options?: { method?: string; body?: unknown }) => {
      if (path === "/api/settings" && options?.method === "PUT") {
        return { settings: (options.body as { settings: object }).settings };
      }
      if (path === "/api/settings") return { settings: storedSettings };
      return {};
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  async function flush() {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
  }

  it("has no Save button", async () => {
    renderPage();
    await flush();

    expect(screen.queryByText("Save changes")).toBeNull();
  });

  it("defaults to hidden browser windows and saves one common visibility setting", async () => {
    renderPage();
    await flush();
    const mode = screen.getByRole("group", { name: "Browser windows" });
    expect(within(mode).getByRole("button", { name: "Hide windows" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(within(mode).getByRole("button", { name: "Show windows" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    expect(requestMock).toHaveBeenCalledWith("/api/settings", expect.objectContaining({ method: "PUT", body: expect.objectContaining({ settings: expect.objectContaining({ BROWSER_HEADLESS: false }) }) }));
  });

  it("autosaves the login scan interval and lets the user disable periodic checks", async () => {
    renderPage();
    await flush();
    fireEvent.click(screen.getByRole("tab", { name: "Sign-in" }));
    const interval = screen.getByRole("combobox", { name: "Sign-in check interval" });
    expect(interval).toHaveValue("30");
    fireEvent.change(interval, { target: { value: "120" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    expect(requestMock).toHaveBeenCalledWith("/api/settings", expect.objectContaining({ method: "PUT", body: expect.objectContaining({ settings: expect.objectContaining({ LOGIN_CHECK_INTERVAL_MINUTES: 120 }) }) }));
    const toggle = screen.getByRole("group", { name: "Automatic sign-in checks" });
    fireEvent.click(within(toggle).getByRole("button", { name: "Off" }));
    expect(interval).toBeDisabled();
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    expect(requestMock).toHaveBeenLastCalledWith("/api/settings", expect.objectContaining({ method: "PUT", body: expect.objectContaining({ settings: expect.objectContaining({ LOGIN_CHECK_ENABLED: false, LOGIN_CHECK_INTERVAL_MINUTES: 120 }) }) }));
  });

  it("switches settings categories without losing the chosen scan interval", async () => {
    renderPage();
    await flush();
    expect(screen.getByRole("tab", { name: "General" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "Sign-in" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Sign-in check interval" }), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("tab", { name: "AI API" }));
    expect(screen.queryByRole("combobox", { name: "Sign-in check interval" })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Sign-in" }));
    expect(screen.getByRole("combobox", { name: "Sign-in check interval" })).toHaveValue("60");
  });

  it("saves a language change automatically after a short pause", async () => {
    const onLanguage = vi.fn();
    renderPage({ onLanguage });
    await flush();
    expect(requestMock).not.toHaveBeenCalledWith("/api/settings", expect.objectContaining({ method: "PUT" }));

    fireEvent.click(screen.getByText("English"));
    expect(onLanguage).toHaveBeenCalledWith("en");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });

    const put = requestMock.mock.calls.find(([path, options]) => path === "/api/settings" && options?.method === "PUT");
    expect(put).toBeDefined();
  });

  it("saves the chosen theme without a button", async () => {
    const onTheme = vi.fn();
    renderPage({ onTheme });
    await flush();

    fireEvent.click(screen.getByText("Light"));
    expect(onTheme).toHaveBeenCalledWith("light");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });

    expect(requestMock).toHaveBeenCalledWith("/api/settings", expect.objectContaining({ method: "PUT" }));
  });

  it("batches rapid edits into one save", async () => {
    renderPage();
    await flush();

    fireEvent.click(screen.getByText("Light"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200);
    });
    fireEvent.click(screen.getByRole("button", { name: "System" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });

    const puts = requestMock.mock.calls.filter(([path, options]) => path === "/api/settings" && options?.method === "PUT");
    expect(puts).toHaveLength(1);
  });
});
