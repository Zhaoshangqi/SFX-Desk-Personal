import { useEffect, useMemo, useRef, useState } from "react";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";

export interface SearchProgress {
  version: 1;
  state: "pending" | "running" | "provisional" | "complete" | "cancelled" | "failed" | "missing";
  revision: number;
  stage: string;
  results: AudioFileRecord[];
  approximate: boolean;
  total: null;
}

function isProgress(value: unknown): value is SearchProgress {
  if (!value || typeof value !== "object") return false;
  const progress = value as SearchProgress;
  return progress.version === 1 && ["pending", "running", "provisional", "complete", "cancelled", "failed", "missing"].includes(progress.state)
    && Number.isSafeInteger(progress.revision) && progress.revision >= 0 && typeof progress.stage === "string"
    && typeof progress.approximate === "boolean" && progress.total === null && Array.isArray(progress.results) && progress.results.length <= 200
    && progress.results.every((row) => row && Number.isSafeInteger(row.id) && typeof row.fileName === "string" && typeof row.path === "string");
}

export function pollSearchProgress(request: (method: string, params: Record<string, unknown>) => Promise<unknown>, progressId: string, owns: () => boolean, publish: (value: SearchProgress | null) => void) {
  let stopped = false;
  let revision = -1;
  let seen = false;
  let timer: ReturnType<typeof setTimeout>;
  const stop = () => { stopped = true; clearTimeout(timer); };
  const current = () => !stopped && owns();
  const poll = async () => {
    if (!current()) return;
    try {
      const value = await request("search_progress", { progress_id: progressId });
      if (!current()) return;
      if (!isProgress(value)) throw new Error("Invalid search progress");
      if (value.state === "cancelled" || value.state === "failed" || value.state === "missing" && seen) { publish(null); stop(); return; }
      if (value.state === "complete") { stop(); return; }
      if (value.state !== "missing") {
        seen = true;
        if (value.revision > revision) {
          revision = value.revision;
          if (value.state === "provisional") publish(value);
        }
      }
      timer = setTimeout(() => { void poll(); }, 250);
    } catch {
      if (current()) publish(null);
      stop();
    }
  };
  timer = setTimeout(() => { void poll(); }, 250);
  return stop;
}

export function useProgressiveSearch(api: DesktopApi, owner: object, workspace: string) {
  const lifetime = useMemo(() => ({}), [api, owner, workspace]);
  const active = useRef<{ lifetime: object; stop: () => void; owns: () => boolean } | null>(null);
  const [state, setState] = useState<{ lifetime: object; value: SearchProgress } | null>(null);
  const clear = () => { active.current?.stop(); active.current = null; setState(null); };
  useEffect(() => () => {
    if (active.current?.lifetime === lifetime) { active.current.stop(); active.current = null; }
  }, [lifetime]);
  const start = (progressId: string, owns: () => boolean) => {
    clear();
    const session = { lifetime, owns, stop: () => {} };
    active.current = session;
    session.stop = pollSearchProgress(api.request!.bind(api), progressId, () => active.current === session && owns(), (value) => setState(value ? { lifetime, value } : null));
    return () => { if (active.current === session) clear(); };
  };
  return { start, clear, preview: state?.lifetime === lifetime && active.current?.lifetime === lifetime && active.current.owns() ? state.value : null };
}
