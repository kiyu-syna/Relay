import { usePolling } from "../../shared/hooks/usePolling";
import { sendFilesToPublish } from "../publishing/incomingFiles";
import type { DiscoverySnapshot } from "./discoveryModel";
import EditBatches, { type EditBatch } from "./EditBatches";
import "./discovery.css";

/** The corner list of translated videos. It belongs to the window, so it is there on every tab. */
export default function TranslatedVideos({ open, onOpenChange, onOpenPublish, onSettings }: {
  open: boolean;
  onOpenChange(open: boolean): void;
  onOpenPublish(): void;
  onSettings(batch: EditBatch): void;
}) {
  const data = usePolling<DiscoverySnapshot>("/api/discovery", 10_000).data;
  return (
    <div className="disc-global">
      <EditBatches
        open={open}
        onOpenChange={onOpenChange}
        onPublish={(paths) => {
          sendFilesToPublish(paths);
          onOpenPublish();
        }}
        onSettings={onSettings}
        lookup={(id) => data?.saved?.find((video) => video.aweme_id === id) || data?.videos?.find((video) => video.aweme_id === id)}
      />
    </div>
  );
}
