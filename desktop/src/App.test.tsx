import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { request } from "./shared/api/client";

vi.mock("./shared/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("./shared/api/client")>();
  return { ...original, request: vi.fn() };
});

vi.mock("./app/AppShell", () => ({
  default: () => <main>Relay workspace</main>,
}));

const requestMock = vi.mocked(request);

describe("App startup", () => {
  beforeEach(() => {
    localStorage.setItem("dyna-language", "en");
    requestMock.mockReset();
    requestMock.mockResolvedValue({ settings: {} } as never);
  });

  it("opens the workspace", async () => {
    render(<App />);

    expect(await screen.findByText("Relay workspace")).toBeInTheDocument();
    await waitFor(() => expect(requestMock).toHaveBeenCalledWith("/api/settings"));
  });

  it("keeps the workspace open when optional settings fail", async () => {
    requestMock.mockImplementation((async (path: string) => {
      if (path === "/api/settings") throw new Error("Backend unavailable");
      return { required: false, can_publish: true };
    }) as typeof request);

    render(<App />);

    expect(await screen.findByText("Relay workspace")).toBeInTheDocument();
    await waitFor(() => expect(requestMock).toHaveBeenCalledWith("/api/settings"));
  });
});
