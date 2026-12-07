import { act, fireEvent, render, screen } from "@testing-library/react";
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
      if (path === "/api/telegram/status") return { configured: true, linked: true, chat_name: "Q" };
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
    fireEvent.click(screen.getByText("System"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });

    const puts = requestMock.mock.calls.filter(([path, options]) => path === "/api/settings" && options?.method === "PUT");
    expect(puts).toHaveLength(1);
  });
});
