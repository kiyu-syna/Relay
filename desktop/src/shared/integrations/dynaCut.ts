import { useEffect, useSyncExternalStore } from "react";
import { request } from "../api/client";

export interface DynaCutState {
  /** False until Relay has answered, so nothing is refused before it is known. */
  loaded: boolean;
  installed: boolean;
  enabled: boolean;
}

const PATH = "/api/integrations/dynacut";
let state: DynaCutState = { loaded: false, installed: false, enabled: false };
const listeners = new Set<() => void>();

function accept(reply: Partial<DynaCutState> | undefined) {
  state = { loaded: true, installed: Boolean(reply?.installed), enabled: Boolean(reply?.enabled) };
  listeners.forEach((listener) => listener());
}

export async function refreshDynaCut(): Promise<void> {
  accept(await request<DynaCutState>(PATH));
}

export async function setDynaCutEnabled(enabled: boolean): Promise<void> {
  accept(await request<DynaCutState>(PATH, { method: "PUT", body: { enabled } }));
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** One shared answer for the whole window, so a switch in Settings shows everywhere at once. */
export function useDynaCut(): DynaCutState {
  const current = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    if (!state.loaded) void Promise.resolve(refreshDynaCut()).catch(() => undefined);
  }, []);
  return current;
}
