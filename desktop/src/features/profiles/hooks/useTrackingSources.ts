import { useMemo, useState } from "react";
import { request } from "../../../shared/api/client";
import type { ProfileConfig } from "../../../shared/types";
import {
  SOURCE_PLATFORMS,
  sourceFromInput,
  sourceIdentity,
  type SourcePlatform,
  type TrackingSource,
} from "../utils";

export type BulkLine = { line: string; source: TrackingSource | null; duplicate: boolean };

type TrackingSourcesOptions = {
  profile: ProfileConfig | null;
  update(next: Partial<ProfileConfig>): void;
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function useTrackingSources({ profile, update }: TrackingSourcesOptions) {
  const [bulkSources, setBulkSources] = useState("");
  const [bulkPlatform, setBulkPlatform] = useState<SourcePlatform | "auto">("auto");
  const [testingSource, setTestingSource] = useState(-1);
  const [sourceTestMessage, setSourceTestMessage] = useState("");
  const [sourceTestError, setSourceTestError] = useState(false);
  const sources: NonNullable<ProfileConfig["tracking_sources"]> = useMemo(
    () => profile?.tracking_sources || [],
    [profile],
  );

  function updateSource(index: number, field: string, value: unknown) {
    if (!profile) return;
    const next = sources.map((source, sourceIndex) => (sourceIndex === index ? { ...source, [field]: value } : source));
    update({ tracking_sources: next });
  }

  /** Set the account a row points at: a link or name, normalised by the backend when saved. */
  function updateSourceAccount(index: number, value: string) {
    if (!profile) return;
    const next = sources.map((source, sourceIndex) => {
      if (sourceIndex !== index) return source;
      if (source.platform === "douyin") return { ...source, sec_uid: value };
      return { ...source, unique_id: value, profile_url: "", sec_uid: "" };
    });
    update({ tracking_sources: next });
  }

  function addSource(platform: SourcePlatform) {
    if (!profile) return;
    update({
      tracking_sources: [
        ...sources,
        {
          platform,
          display_name: "",
          profile_url: "",
          sec_uid: "",
          unique_id: "",
          enabled: true,
          check_interval_minutes: profile.check_interval_minutes || 15,
        },
      ],
    });
  }

  function removeSource(index: number) {
    if (!profile) return;
    update({ tracking_sources: sources.filter((_, sourceIndex) => sourceIndex !== index) });
  }

  /**
   * What each pasted line becomes. A line is a channel link or name, optionally after
   * "Name |" or "platform | Name |"; a bare name goes to the platform picked beside the box.
   */
  const bulkPreview: BulkLine[] = useMemo(() => {
    const existing = new Set(sources.map(sourceIdentity).filter(Boolean));
    const lines: BulkLine[] = [];
    for (const rawLine of bulkSources.split(/[\r\n]+/)) {
      const parts = rawLine
        .split("|")
        .map((part) => part.trim())
        .filter(Boolean);
      if (!parts.length) continue;
      const named = SOURCE_PLATFORMS.find((platform) => platform === parts[0].toLocaleLowerCase());
      const identifier = parts.at(-1) || "";
      const displayName = (named ? parts.slice(1, -1) : parts.slice(0, -1)).join(" | ");
      const fallback: SourcePlatform = named || (bulkPlatform === "auto" ? "tiktok" : bulkPlatform);
      const found = sourceFromInput(identifier, named || fallback);
      if (!found) {
        lines.push({ line: rawLine.trim(), source: null, duplicate: false });
        continue;
      }
      const source: TrackingSource = {
        ...found,
        display_name: displayName,
        enabled: true,
        check_interval_minutes: profile?.check_interval_minutes || 15,
      };
      const identity = sourceIdentity(source);
      const duplicate = existing.has(identity);
      existing.add(identity);
      lines.push({ line: rawLine.trim(), source, duplicate });
    }
    return lines;
  }, [bulkSources, bulkPlatform, sources, profile?.check_interval_minutes]);

  function addBulkSources() {
    if (!profile) return;
    const additions = bulkPreview
      .filter((item) => item.source && !item.duplicate)
      .map((item) => item.source as TrackingSource);
    if (!additions.length) return;
    update({ tracking_sources: [...sources, ...additions] });
    setBulkSources("");
  }

  async function testSource(index: number) {
    if (!profile || !sources[index]) return;
    setTestingSource(index);
    setSourceTestMessage("");
    setSourceTestError(false);
    try {
      const result = await request<{
        ok: boolean;
        message: string;
        videos: Array<{ video_id: string }>;
      }>(`/api/profiles/${encodeURIComponent(profile.id)}/sources/test`, {
        method: "POST",
        body: { source: sources[index] },
        timeoutMs: 120_000,
      });
      const ids = result.videos.map((video) => video.video_id).join(", ");
      setSourceTestMessage(`${result.message}${ids ? ` ${ids}` : ""}`);
      setSourceTestError(!result.ok);
    } catch (error) {
      setSourceTestMessage(errorText(error));
      setSourceTestError(true);
    } finally {
      setTestingSource(-1);
    }
  }

  return {
    bulkSources,
    setBulkSources,
    bulkPlatform,
    setBulkPlatform,
    bulkPreview,
    testingSource,
    sourceTestMessage,
    sourceTestError,
    sources,
    updateSource,
    updateSourceAccount,
    addSource,
    removeSource,
    addBulkSources,
    testSource,
  };
}
