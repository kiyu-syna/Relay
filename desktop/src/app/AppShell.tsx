import { useEffect, useState } from "react";
import ErrorHistoryPage from "../features/diagnostics/ErrorHistoryPage";
import DiscoveryPage from "../features/discovery/DiscoveryPage";
import DynaCutRunners from "../features/discovery/DynaCutRunners";
import type { EditBatch } from "../features/discovery/EditBatches";
import TranslatedVideos from "../features/discovery/TranslatedVideos";
import ProfilesPage from "../features/profiles/ProfilesPage";
import LivePublishWidget from "../features/publishing/LivePublishWidget";
import LiveWallPage from "../features/publishing/LiveWallPage";
import QueuePage from "../features/publishing/QueuePage";
import CommentsPage from "../features/comments/CommentsPage";
import PublishWorkspace from "../features/publishing/PublishWorkspace";
import SettingsPage from "../features/settings/SettingsPage";
import TrackingPage from "../features/tracking/TrackingPage";
import type { Language } from "../shared/i18n";
import { useDynaCut } from "../shared/integrations/dynaCut";
import LogDock from "./LogDock";
import TopBar from "./TopBar";
import type { PageKey, Theme } from "./types";
import WindowTitleBar from "./WindowTitleBar";

interface AppShellProps {
  theme: Theme;
  language: Language;
  onTheme(theme: Theme): void;
  onLanguage(language: Language): void;
}

const SHORTCUTS: Record<string, PageKey> = { "1": "tracking", "2": "publish", "3": "profiles", "4": "settings", "5": "errors", "6": "discovery", "7": "saved", "8": "queue", "9": "comments", "0": "screens" };

function logsWereOpen(): boolean {
  try {
    return localStorage.getItem("dyna-logs-open") === "1";
  } catch {
    return false;
  }
}

export default function AppShell({ theme, language, onTheme, onLanguage }: AppShellProps) {
  const [page, setPage] = useState<PageKey>("profiles");
  const [visitedPages, setVisitedPages] = useState<Set<PageKey>>(() => new Set(["profiles"]));
  const [logsOpen, setLogsOpen] = useState(logsWereOpen);
  const [focusRequest, setFocusRequest] = useState<{ id: string; seq: number }>();
  const dynaCut = useDynaCut();

  // The small list of translated videos in the corner, and the run picked in it to be started again.
  const [editListOpen, setEditListOpen] = useState(false);
  const [rerun, setRerun] = useState<EditBatch | null>(null);

  // A video the browser's Relay button asked to translate: the Saved tab opens its settings.
  const [translateId, setTranslateId] = useState("");
  useEffect(() => {
    return window.dyna?.onShowEdit?.((videoId) => {
      setTranslateId(videoId);
      navigate("saved");
    });
  }, []);

  function navigate(nextPage: PageKey) {
    setVisitedPages((current) => {
      if (current.has(nextPage)) return current;
      const next = new Set(current);
      next.add(nextPage);
      return next;
    });
    setPage(nextPage);
  }

  function setLogs(open: boolean) {
    setLogsOpen(open);
    try {
      localStorage.setItem("dyna-logs-open", open ? "1" : "0");
    } catch {
      // Remembering the dock is a convenience only.
    }
  }

  useEffect(() => {
    return window.dyna?.onNavigate?.((nextPage) => {
      // Pages that were merged into others keep working as navigation targets.
      if (nextPage === "browser") navigate("profiles");
      else if (nextPage === "overview") navigate("tracking");
      else if (nextPage === "calendar") navigate("publish");
      else if (nextPage === "logs") setLogs(true);
      else if (nextPage === "tracking" || nextPage === "discovery" || nextPage === "saved" || nextPage === "publish" || nextPage === "queue" || nextPage === "screens" || nextPage === "comments" || nextPage === "profiles" || nextPage === "settings" || nextPage === "errors")
        navigate(nextPage);
    });
  }, []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) return;
      const target = SHORTCUTS[event.key];
      if (target) {
        event.preventDefault();
        navigate(target);
      } else if (event.key.toLowerCase() === "j") {
        event.preventDefault();
        setLogs(!logsOpen);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [logsOpen]);

  // A video dropped outside the publish list would make the window open the file in place of the app.
  useEffect(() => {
    const guard = (event: DragEvent) => {
      if (event.defaultPrevented || !Array.from(event.dataTransfer?.types ?? []).includes("Files")) return;
      event.preventDefault();
      if (event.type === "dragover" && event.dataTransfer) event.dataTransfer.dropEffect = "none";
    };
    window.addEventListener("dragover", guard);
    window.addEventListener("drop", guard);
    return () => {
      window.removeEventListener("dragover", guard);
      window.removeEventListener("drop", guard);
    };
  }, []);

  return (
    <>
      <DynaCutRunners />
      <WindowTitleBar>
        <TopBar page={page} logsOpen={logsOpen} onPage={navigate} onToggleLogs={() => setLogs(!logsOpen)} onOpenProfile={(id) => {
          navigate("profiles");
          setFocusRequest((current) => ({ id, seq: (current?.seq ?? 0) + 1 }));
        }} />
      </WindowTitleBar>
      <div className="app-shell">
        <main className="main-area">
          <div className="content-scroll">
            {visitedPages.has("tracking") && (
              <div hidden={page !== "tracking"}>
                <TrackingPage />
              </div>
            )}
            {visitedPages.has("discovery") && (
              <div className="page-fill" hidden={page !== "discovery"}>
                <DiscoveryPage
                  onOpenPublish={() => navigate("publish")}
                  onEditStarted={() => setEditListOpen(true)}
                  rerun={rerun}
                  onRerunTaken={() => setRerun(null)}
                />
              </div>
            )}
            {visitedPages.has("saved") && (
              <div className="page-fill" hidden={page !== "saved"}>
                <DiscoveryPage
                  savedOnly
                  onOpenPublish={() => navigate("publish")}
                  onEditStarted={() => setEditListOpen(true)}
                  translateId={translateId}
                  onTranslateTaken={() => setTranslateId("")}
                />
              </div>
            )}
            {visitedPages.has("publish") && (
              <div hidden={page !== "publish"}>
                <PublishWorkspace onOpenQueue={() => navigate("queue")} onOpenProfiles={() => navigate("profiles")} />
              </div>
            )}
            {visitedPages.has("queue") && (
              <div hidden={page !== "queue"}>
                <QueuePage />
              </div>
            )}
            {/* Not kept mounted: being on screen is what makes Relay take pictures more often. */}
            {page === "screens" && <LiveWallPage onOpenPublish={() => navigate("publish")} />}
            {visitedPages.has("comments") && (
              <div hidden={page !== "comments"}>
                <CommentsPage />
              </div>
            )}
            {visitedPages.has("profiles") && (
              <div className="page-fill" hidden={page !== "profiles"}>
                <ProfilesPage focusRequest={focusRequest} />
              </div>
            )}
            {visitedPages.has("settings") && (
              <div hidden={page !== "settings"}>
                <SettingsPage theme={theme} language={language} onTheme={onTheme} onLanguage={onLanguage} />
              </div>
            )}
            {visitedPages.has("errors") && (
              <div hidden={page !== "errors"}>
                <ErrorHistoryPage />
              </div>
            )}
          </div>
          {dynaCut.enabled && (
            <TranslatedVideos
              open={editListOpen}
              onOpenChange={setEditListOpen}
              onOpenPublish={() => navigate("publish")}
              onSettings={(batch) => {
                setRerun(batch);
                navigate("discovery");
              }}
            />
          )}
        </main>
        {page !== "screens" && <LivePublishWidget onOpenAll={() => navigate("screens")} />}
        <LogDock open={logsOpen} onClose={() => setLogs(false)} />
      </div>
    </>
  );
}
