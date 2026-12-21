import { usePolling } from "../../shared/hooks/usePolling";
import type { EditBatch } from "./EditBatches";

/** A batch runs in Relay's WebView2, independently of the settings dialog and current tab. */
export default function DynaCutRunners() {
  const batches = usePolling<{ batches: EditBatch[] }>("/api/edit-batches", 1000);
  return <div hidden aria-hidden="true">
    {(batches.data?.batches ?? []).filter((batch) => batch.runner_url && ["downloading", "running", "paused"].includes(batch.status)).map((batch) => {
      let url: URL;
      try { url = new URL(batch.runner_url!); } catch { return null; }
      if (url.protocol !== "http:" || url.hostname !== "127.0.0.1") return null;
      return <iframe key={batch.id} src={url.toString()} title="DynaCut processing" sandbox="allow-scripts allow-same-origin" />;
    })}
  </div>;
}
