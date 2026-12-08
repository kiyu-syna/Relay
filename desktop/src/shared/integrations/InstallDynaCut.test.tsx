import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { request } from "../api/client";
import InstallDynaCut from "./InstallDynaCut";

vi.mock("../api/client", () => ({ request: vi.fn() }));
const state = { loaded: true, installed: false, enabled: false };
vi.mock("./dynaCut", () => ({ useDynaCut: () => state, refreshDynaCut: vi.fn() }));
const requestMock = vi.mocked(request);

afterEach(() => {
  cleanup();
  requestMock.mockReset();
  state.installed = false;
});

describe("InstallDynaCut", () => {
  it("starts the download and shows how far it is", async () => {
    requestMock.mockImplementation((async (_path: string, options?: { method?: string }) =>
      options?.method === "POST" ? { phase: "downloading", received: 35, total: 100, error: "" } : { phase: "idle" }) as typeof request);
    render(<InstallDynaCut />);
    fireEvent.click(screen.getByRole("button", { name: /Cài DynaCut/ }));
    expect(await screen.findByRole("button", { name: /Đang tải DynaCut 35%/ })).toBeDisabled();
  });

  it("is not there when DynaCut is installed", () => {
    state.installed = true;
    const { container } = render(<InstallDynaCut />);
    expect(container).toBeEmptyDOMElement();
    expect(requestMock).not.toHaveBeenCalled();
  });
});
