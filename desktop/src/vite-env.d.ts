/// <reference types="vite/client" />

/** The version in package.json, filled in by Vite. */
declare const __APP_VERSION__: string;

declare module "opencc-js/cn2t" {
  export function Converter(options: { from: "cn"; to: "tw" | "twp" | "hk" | "t" }): (value: string) => string;
}

type DynaRequest = {
  path: string;
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  timeoutMs?: number;
};

interface Window {
  dyna?: {
    request<T>(request: DynaRequest): Promise<T>;
    backendInfo(): Promise<Record<string, unknown>>;
    jobMediaUrl?(profileId: string, videoId: string, kind: "thumbnail" | "video"): Promise<string>;
    /** Where a video dropped on the page is sent; it gives back the file's path in the app's own folder. */
    localUploadUrl?(): Promise<string>;
    selectMedia(): Promise<string[]>;
    selectImage?(): Promise<string | null>;
    selectBrowser?(): Promise<string | null>;
    selectFolder?(defaultPath?: string): Promise<string | null>;
    revealFile(filePath: string): Promise<{ ok: boolean }>;
    openExternal(url: string): Promise<{ ok: boolean }>;
    openLogWindow(): Promise<{ ok: boolean }>;
    windowControl(action: "minimize" | "maximize" | "close" | "focus"): Promise<void>;
    isWindowMaximized?(): Promise<boolean>;
    checkUpdate?(): Promise<{ version: string; notes?: string } | null>;
    /** Downloads and installs; the app closes itself, so it only comes back on failure. */
    installUpdate?(): Promise<void>;
    /** Null where this build cannot start with Windows. */
    getAutostart?(): Promise<boolean | null>;
    setAutostart?(enabled: boolean): Promise<void>;
    onBackendStatus(callback: (status: Record<string, unknown>) => void): () => void;
    onBackendLog(callback: (line: string) => void): () => void;
    onNavigate(callback: (page: string) => void): () => void;
    onShowEdit?(callback: (videoId: string) => void): () => void;
  };
}
