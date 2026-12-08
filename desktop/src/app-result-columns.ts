import type { Dispatch, SetStateAction } from "react";
import type { AudioFileRecord, ExternalReference, SearchResponse } from "./contracts";
import type { SearchOptions } from "./organization-model";
import type { BatchItem, RetrievalPolicyDraft } from "./search-model";
import type { OwnedRequest } from "./lib/request-scheduling";
import { createResultColumns, type ResultColumnHandle } from "./result-columns";

export interface ResultView {
  results: AudioFileRecord[];
  selected: AudioFileRecord | null;
  query: string;
  isSearching: boolean;
  error: string | null;
  pageRecovery: { kind: "page"; nodeId: string | null; offset: number; append: boolean }
    | { kind: "restore"; nodeId: string } | null;
  mode: string;
  searchReferenceId: number | undefined;
  similarityReference?: AudioFileRecord;
  externalReference: ExternalReference | undefined;
  libraryFilter: string;
  ucsFilter: string;
  favoritesOnly: boolean;
  searchInfo: SearchResponse | null;
  checked: Set<number>;
  pageOffset: number;
  sort: string;
  withinResults: boolean;
  extraFilters: SearchOptions["filters"];
  lastSearch: SearchOptions | null;
  personalizationMode: NonNullable<SearchOptions["personalizationMode"]>;
  retrievalDraft: RetrievalPolicyDraft;
  batchText: string;
  batchItems: BatchItem[];
  batchRunning: boolean;
  nodeId: string | null;
  scrollTop: number;
}

const ref = <Value,>(current: Value) => ({ current });
export function createResultView(): ResultView {
  return { results: [], selected: null, query: "", isSearching: false, error: null, pageRecovery: null, mode: "hybrid", searchReferenceId: undefined, externalReference: undefined, libraryFilter: "", ucsFilter: "", favoritesOnly: false, searchInfo: null, checked: new Set(), pageOffset: 0, sort: "relevance", withinResults: false, extraFilters: {}, lastSearch: null, personalizationMode: "neutral", retrievalDraft: { mode: "focused", threshold: "" }, batchText: "", batchItems: [], batchRunning: false, nodeId: null, scrollTop: 0 };
}

function createRuntime() {
  return {
    requestOwner: crypto.randomUUID(),
    hydrated: false, loadingMore: ref(false),
    searchSequence: ref(0), searchOperation: ref<OwnedRequest<SearchResponse> | null>(null), batchOperation: ref<OwnedRequest<SearchResponse> | null>(null),
    retrievalRevision: ref(0), queryRevision: ref(0), userRevision: ref(0),
    provisionalBrowse: ref<{ response: SearchResponse; options: SearchOptions; sequence: number } | null>(null),
    currentView: ref<{ offset: number; selectedId: number | null }>({ offset: 0, selectedId: null }),
    restoringNode: ref<string | null>(null), activeNode: ref<string | null>(null), resultTable: ref<HTMLDivElement | null>(null),
    draftState: ref<{ options: SearchOptions; withinResults: boolean; retrievalDraft: RetrievalPolicyDraft; retrievalRevision: number }>({ options: { query: "", mode: "hybrid", sort: "relevance", filters: {} }, withinResults: false, retrievalDraft: { mode: "focused", threshold: "" }, retrievalRevision: 0 }),
    batchControl: ref<{ running: boolean; stopped: boolean; parentId?: string | null }>({ running: false, stopped: false }),
  };
}
export type ResultRuntime = ReturnType<typeof createRuntime>;

export function cancelColumnRequests(runtime: ResultRuntime) {
  runtime.searchSequence.current++;
  runtime.loadingMore.current = false;
  runtime.batchControl.current.stopped = true;
  for (const operation of [runtime.searchOperation.current, runtime.batchOperation.current]) {
    try { void operation?.cancel?.().catch((reason: unknown) => console.error("Column request cancellation failed", reason)); }
    catch (reason) { console.error("Column request cancellation failed", reason); }
  }
  runtime.searchOperation.current = null;
  runtime.batchOperation.current = null;
  runtime.batchControl.current = { running: false, stopped: true };
}

export function createAppColumns() {
  return createResultColumns<ResultView, ResultRuntime>({
    createView: createResultView,
    createRuntime,
    disposeRuntime: cancelColumnRequests,
    cloneView: (view) => ({ ...view, results: [...view.results], checked: new Set(view.checked), extraFilters: structuredClone(view.extraFilters), retrievalDraft: { ...view.retrievalDraft }, lastSearch: view.lastSearch ? structuredClone(view.lastSearch) : null, isSearching: false, batchRunning: false, batchItems: view.batchItems.map((item) => item.status === "pending" || item.status === "running" ? { ...item, status: "cancelled" } : { ...item }) }),
  });
}
export type AppColumns = ReturnType<typeof createAppColumns>;

export function columnField<Key extends keyof ResultView>(store: AppColumns, handle: ResultColumnHandle, key: Key): [ResultView[Key], Dispatch<SetStateAction<ResultView[Key]>>] {
  const column = store.get(handle)!;
  return [column.view[key], (value) => store.setView(handle, (current) => ({ ...current, nodeId: column.runtime.activeNode.current, [key]: typeof value === "function" ? (value as (previous: ResultView[Key]) => ResultView[Key])(current[key]) : value }))];
}
