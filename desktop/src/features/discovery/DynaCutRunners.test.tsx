import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EditBatch } from "./EditBatches";
import DynaCutRunners from "./DynaCutRunners";

const state = vi.hoisted(() => ({ batches: [] as EditBatch[] }));
vi.mock("../../shared/hooks/usePolling", () => ({ usePolling: () => ({ data: { batches: state.batches } }) }));

const batch = (id: string, status: EditBatch["status"], url = "http://127.0.0.1:12345/index.html?runner=1"): EditBatch => ({ id, status, runner_url: url, message: "", videos: [] });

describe("embedded DynaCut workers", () => {
  beforeEach(() => { state.batches = []; });

  it("loads only active local workers and keeps them when the settings are closed", () => {
    state.batches = [batch("idle", "setup"), batch("run", "downloading"), batch("done", "done"), batch("foreign", "running", "https://example.com/runner")];
    const { rerender, container } = render(<DynaCutRunners />);
    const worker = screen.getByTitle("DynaCut processing");
    expect(container.querySelectorAll("iframe")).toHaveLength(1);
    expect(worker.getAttribute("sandbox")).toBe("allow-scripts allow-same-origin");
    state.batches = [batch("run", "running")];
    rerender(<DynaCutRunners />);
    expect(screen.getByTitle("DynaCut processing")).toBe(worker);
    state.batches = [batch("run", "done")];
    rerender(<DynaCutRunners />);
    expect(container.querySelectorAll("iframe")).toHaveLength(0);
  });
});
