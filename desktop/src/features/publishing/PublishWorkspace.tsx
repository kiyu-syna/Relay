import PublishCenterPage from "./PublishCenterPage";

/** The Publish tab: the video list and the publish queue. */
export default function PublishWorkspace({ onOpenQueue, onOpenProfiles }: { onOpenQueue?(): void; onOpenProfiles?(): void }) {
  return (
    <div className="publish-workspace">
      <PublishCenterPage onOpenQueue={onOpenQueue} onOpenProfiles={onOpenProfiles} />
    </div>
  );
}
