import type { Facets, Health, LibraryRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";

export type IndexStage = "discover" | "metadata" | "models" | "vectors" | "ucs" | "saving" | "completed" | "paused" | "cancelled" | "failed";

interface WrittenProgress {
  total: number;
  processed: number;
  written: number;
  reused: number;
  failed: number;
}

export interface IndexProgress {
  version: 1;
  runId: string;
  catalogRevision?: number;
  currentPath?: string;
  stage: IndexStage;
  discovered: number;
  discoveryComplete: boolean;
  indexPlanReady?: boolean;
  metadata: {
    total: number | null;
    processed: number;
    extracted: number;
    empty: number;
    unsupported: number;
    failed: number;
    reused: number;
    description: number;
    keywords: number;
  };
  vectors: WrittenProgress;
  ucs: WrittenProgress;
  recentErrors: { path: string; stage: string; message: string }[];
  updatedAt: string;
}

export interface IndexJob {
  id: string;
  state: string;
  total: number;
  completed: number;
  failed: number;
  current_path: string;
  error: string;
  library_name?: string;
  library_root?: string;
  progress?: IndexProgress;
}

export interface StatusRefresh {
  state: "idle" | "waiting" | "refreshing" | "ready" | "failed";
  jobIds: string[];
  error?: string;
}

export interface StatusPublisher {
  libraries: (libraries: LibraryRecord[]) => void;
  jobs: (jobs: IndexJob[]) => void;
  health: (health: Health) => void;
  facets: (facets: Facets) => void;
  error: (reason: unknown) => void;
  refresh?: (refresh: StatusRefresh) => void;
}

const terminalStates = new Set(["completed", "paused", "cancelled", "failed"]);

function jobRevision(job: IndexJob) {
  const progress = job.progress?.version === 1 ? job.progress : undefined;
  const terminal = terminalStates.has(job.state) ? job.state : terminalStates.has(progress?.stage ?? "") ? progress!.stage : "";
  const written = progress?.catalogRevision !== undefined ? [progress.catalogRevision] : progress ? [progress.metadata.extracted, progress.metadata.empty, progress.metadata.unsupported, progress.metadata.failed, progress.metadata.description, progress.metadata.keywords, progress.vectors.written, progress.ucs.written] : [job.completed];
  return { signature: JSON.stringify([progress?.runId, terminal, ...written]), changedData: Boolean(terminal) || written.some((count) => count > 0) };
}

export function createStatusController(api: DesktopApi, ownsApi: () => boolean, publish: StatusPublisher) {
  let active = true;
  let generation = 0;
  let facetsDirty = true;
  let observedJobs = new Map<string, ReturnType<typeof jobRevision>>();
  const dirtyJobs = new Set<string>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let pendingRefresh: Promise<void> | null = null;
  const ownsCycle = (revision: number) => active && ownsApi() && generation === revision;
  const publishRefresh = (revision: number, state: StatusRefresh["state"], reason?: unknown) => {
    if (ownsCycle(revision)) publish.refresh?.({ state, jobIds: [...dirtyJobs].sort(), ...(reason === undefined ? {} : { error: reason instanceof Error ? reason.message : String(reason) }) });
  };
  const readLibraries = async (revision: number) => {
    if (!ownsCycle(revision)) return;
    try {
      const libraries = await api.listLibraries();
      if (!ownsCycle(revision)) return;
      publish.libraries(libraries);
      return libraries;
    } catch (reason) {
      if (ownsCycle(revision)) throw reason;
    }
  };
  const report = (revision: number, reason: unknown) => { if (ownsCycle(revision)) publish.error(reason); };
  const cycle = async (revision: number, libraries?: Promise<LibraryRecord[] | undefined>) => {
    if (!ownsCycle(revision)) return;
    try {
      const readingLibraries = facetsDirty;
      if (readingLibraries) {
        publishRefresh(revision, "refreshing");
        await (libraries ?? readLibraries(revision));
      }
      if (!ownsCycle(revision)) return;
      if (!api.request) {
        facetsDirty = false;
        publishRefresh(revision, "idle");
        return;
      }
      const jobs = await api.request<IndexJob[]>("jobs");
      if (!ownsCycle(revision)) return;
      const nextJobs = new Map<string, ReturnType<typeof jobRevision>>();
      for (const job of jobs) {
        const next = jobRevision(job);
        nextJobs.set(job.id, next);
        if (next.changedData && observedJobs.get(job.id)?.signature !== next.signature) {
          facetsDirty = true;
          dirtyJobs.add(job.id);
        }
      }
      observedJobs = nextJobs;
      if (facetsDirty) publishRefresh(revision, "waiting");
      publish.jobs(jobs);
      const health = await api.request<Health>("health");
      if (!ownsCycle(revision)) return;
      publish.health(health);
      if (facetsDirty) {
        publishRefresh(revision, "refreshing");
        if (!readingLibraries) await readLibraries(revision);
        if (!ownsCycle(revision)) return;
        const facets = await api.request<Facets>("facets");
        if (!ownsCycle(revision)) return;
        publish.facets(facets);
        if (ownsCycle(revision)) {
          facetsDirty = false;
          for (const [id, job] of observedJobs) if (job.changedData) dirtyJobs.add(id);
          publishRefresh(revision, "ready");
          if (ownsCycle(revision)) dirtyJobs.clear();
        }
      }
    } catch (reason) {
      if (ownsCycle(revision)) {
        if (facetsDirty) publishRefresh(revision, "failed", reason);
        report(revision, reason);
        throw reason;
      }
    } finally {
      if (ownsCycle(revision) && api.request) timer = setTimeout(() => {
        tail = cycle(revision);
        void tail.catch(() => {});
      }, 3000);
    }
  };
  const initialLibraries = Promise.resolve().then(() => readLibraries(0));
  let tail = cycle(0, initialLibraries);
  void tail.catch(() => {});

  return {
    initialLibraries,
    refresh() {
      if (!active || !ownsApi()) return Promise.resolve();
      generation++;
      facetsDirty = true;
      for (const [id, job] of observedJobs) if (job.changedData) dirtyJobs.add(id);
      publishRefresh(generation, "waiting");
      clearTimeout(timer);
      if (!pendingRefresh) {
        pendingRefresh = tail.catch(() => {}).then(() => {
          pendingRefresh = null;
          return cycle(generation);
        });
        tail = pendingRefresh;
        void tail.catch(() => {});
      }
      return pendingRefresh;
    },
    dispose() {
      active = false;
      clearTimeout(timer);
    },
  };
}
