import { FormEvent, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { ComponentProps } from "react";
import type {
  AudioFileRecord,
  LibraryRecord,
  ScanSummary,
  SoundSeekerIndexStatus,
  SearchResponse,
  Health,
  Facets,
  ExternalReference,
  SearchHistorySummary,
  ImportIndexResponse,
} from "./contracts";
import { desktopApi, type DesktopApi } from "./lib/backend";
import { useAppearance } from "./appearance";
import { UpdateSettings } from "./UpdateSettings";
import { ThemeReveal } from "./components/effects/ThemeReveal";
import { JellyToggle } from "./components/effects/JellyToggle";
import { LiquidGlassButton } from "./components/effects/LiquidGlassButton";
import { requestStartupPreview } from "./startup-preview";
import { useProgressiveSearch } from "./progressive-search";
import ProgressiveSearchPreview from "./ProgressiveSearchPreview";
import { thumbnailQueue } from "./thumbnail-queue";
import { useWorkspaceFacets } from "./workspace-facets";
import { isRequestCancelled, type OwnedRequest, type RequestScope } from "./lib/request-scheduling";
import { createStatusController, type IndexJob, type StatusRefresh } from "./status-controller";
import IndexProgressPanel, { hasIndexSummary } from "./IndexProgressPanel";
import { useIndexActions } from "./index-actions";
import Studio from "./Studio";
import Organizer from "./Organizer";
import SelectionNotes from "./SelectionNotes";
import CandidateAudition from "./CandidateAudition";
import HistoryPersistenceStatus, { canRetrySearchHistory } from "./HistoryPersistenceStatus";
import MetadataEditor from "./MetadataEditor";
import WaveformPlayer, { type PreviewData } from "./WaveformPlayer";
import { usePreviewVolume } from "./use-preview-volume";
import LibraryNavigator from "./LibraryNavigator";
import PackageCover, { PackageGallery } from "./PackageCover";
import type { PackageArtwork } from "./package-artwork-queue";
import LibraryHealth from "./LibraryHealth";
import { categoryLabel, fileCategoryLabel, useCategoryLanguage } from "./category-language";
import PanelSplitter from "./PanelSplitter";
import ReferencePicker from "./ReferencePicker";
import RetrievalPolicyControls from "./RetrievalPolicyControls";
import RetrievalStatus from "./RetrievalStatus";
import WorkerDiagnostics from "./WorkerDiagnostics";
import KeywordRefinementStatus from "./KeywordRefinementStatus";
import SearchHistoryDrawer from "./SearchHistoryDrawer";
import SearchScopeBar from "./SearchScopeBar";
import ResultCategories from "./ResultCategories";
import WorkspaceManager from "./WorkspaceManager";
import { useLibraryWorkspaces } from "./library-workspaces";
import { workspaceFilters, matchesWorkspace, type LibraryScopeState } from "./library-scope";
import ResultPane from "./ResultPane";
import ResultColumnsLayout from "./ResultColumnsLayout";
import { indexedFolderKey, sourceBreadcrumb, type IndexedFolder } from "./source-breadcrumb";
import { cancelColumnRequests, columnField, createAppColumns, createResultView } from "./app-result-columns";
import type { ResultColumnHandle } from "./result-columns";
import { createResultScrollQueue, resultHistoryPosition } from "./result-scroll";
import { createSearchTreeController, type SearchTreeState } from "./search-tree-controller";
import { defaultLayout, fitPanels, layoutStorageKey, parseLayout, resizePanel } from "./layout-model";
import { acceptedTransferAction, transferOutcomeMessage } from "./transfer-model";
import { emptyOrganization, type Collection, type OrganizationSummary, type SearchOptions } from "./organization-model";
import { batchQueries, canonicalSearchOptions, executeBatch, isExpiredSearchSnapshot, isScopedSimilaritySort, mergeRestoredOptions, nodePageRequest, nodeParentRequest, nodeSnapshotRequest, retrievalDraftFromPolicy, retrievalPolicyFromDraft, searchKey, type BatchItem, type RetrievalPolicyDraft, type SearchNode } from "./search-model";
import "./styles/tokens.css";
import "./styles/app.css";
import "./styles/workbench.css";
import "./styles/visible-workbench.css";
import "./styles/blue-gray.css";
import "./styles/workspace-integration.css";
import "./styles/emil-workbench.css";

interface AppProps {
  api?: DesktopApi;
}

const emptyWaveformFile: AudioFileRecord = { id: 0, libraryId: "", path: "", fileName: "", parentPath: "", extension: "", sizeBytes: 0, score: null };
const emptyWaveform: PreviewData = { path: "", duration: 0, peaks: [] };

interface HistoryPersistenceError {
  source: "retry" | "status" | "organization";
  message: string;
}

function ownedRequest<Result>(api: DesktopApi, method: string, params: Record<string, unknown>, scope: RequestScope, owner?: string): OwnedRequest<Result> {
  const resume = scope === "search" ? thumbnailQueue(api).pause() : undefined;
  try {
    const operation = api.scheduledRequest ? owner === undefined ? api.scheduledRequest<Result>(method, params, scope) : api.scheduledRequest<Result>(method, params, scope, owner) : api.request!<Result>(method, params);
    if (resume) void operation.then(resume, resume);
    return operation;
  } catch (reason) { resume?.(); throw reason; }
}

function cancelOwnedRequest(operation: OwnedRequest<unknown> | null) {
  if (!operation?.cancel) return;
  try { void operation.cancel().catch((reason: unknown) => console.error("Owned request cancellation failed", reason)); }
  catch (reason) { console.error("Owned request cancellation failed", reason); }
}

function formatBytes(sizeBytes: number) {
  if (sizeBytes < 1024) return `${sizeBytes} B`;
  if (sizeBytes < 1024 * 1024) return `${(sizeBytes / 1024).toFixed(1)} KB`;
  return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function App({ api = desktopApi }: AppProps) {
  const appearance = useAppearance();
  const [previewVolume, setPreviewVolume] = usePreviewVolume();
  const [columns] = useState(() => {
    const store = createAppColumns();
    try { if (localStorage.getItem("sfx-desk-multicolumn-enabled") === "false") store.setEnabled(false); } catch {}
    return store;
  });
  const columnState = useSyncExternalStore(columns.subscribe, columns.getSnapshot);
  const [tabHost, setTabHost] = useState<HTMLDivElement | null>(null);
  const [tabPresentation, setTabPresentation] = useState<"legacy" | "tabs" | "split">("legacy");
  const searchField = useRef<HTMLInputElement>(null);
  useEffect(() => { try { localStorage.setItem("sfx-desk-multicolumn-enabled", String(columnState.enabled)); } catch {} }, [columnState.enabled]);
  const focusedColumn = columnState.columns.find((column) => column.id === columnState.focusedId)!;
  for (const column of columnState.columns) {
    if (!column.runtime.hydrated) {
      column.runtime.activeNode.current = column.view.nodeId;
      column.runtime.hydrated = true;
    }
  }
  const columnHandle = { id: focusedColumn.id, epoch: focusedColumn.epoch };
  const runtime = focusedColumn.runtime;
  const isFocusedColumn = () => columns.focused().epoch === columnHandle.epoch;
  const columnLayoutKey = JSON.stringify(columnState.columns.map(({ id, name, pinned, collapsed }) => ({ id, name, pinned, collapsed })));
  const columnLayoutDescriptors = useMemo(() => columnState.columns.map(({ id, name, pinned, collapsed }) => ({ id, name, pinned, collapsed })), [columnLayoutKey]);
  const apiLifetime = useMemo(() => ({ token: null as object | null }), [api]);
  const workspaces = useLibraryWorkspaces(api, apiLifetime);
  const latestWorkspaceState = useRef(workspaces.state);
  latestWorkspaceState.current = workspaces.state;
  const progressive = useProgressiveSearch(api, focusedColumn.epoch, JSON.stringify(workspaces.state));
  const indexActions = useIndexActions(apiLifetime);
  const captureApiLifetime = useCallback(() => {
    const token = apiLifetime.token;
    return () => token !== null && apiLifetime.token === token;
  }, [apiLifetime]);
  const [layout, setLayout] = useState(() => { try { return parseLayout(localStorage.getItem(layoutStorageKey)); } catch { return { ...defaultLayout }; } });
  const [viewportWidth, setViewportWidth] = useState(() => window.innerWidth);
  const [libraryManagementOpen, setLibraryManagementOpen] = useState(false);
  const [importManagementOpen, setImportManagementOpen] = useState(false);
  const [importCapability, setImportCapability] = useState<{ api: DesktopApi; supported: boolean } | null>(null);
  const supportsSoundSeekerImport = !api.productInfo || importCapability?.api === api && importCapability.supported;
  useEffect(() => {
    let active = true;
    if (api.productInfo) void api.productInfo().then((info) => {
      if (active) setImportCapability({ api, supported: info.supports_soundseeker_import === true });
    }).catch(() => { if (active) setImportCapability({ api, supported: false }); });
    return () => { active = false; };
  }, [api]);
  useEffect(() => { if (!supportsSoundSeekerImport) setImportManagementOpen(false); }, [supportsSoundSeekerImport]);
  const [batchOpen, setBatchOpen] = useState(false);
  const [refinementText, setRefinementText] = useState("");
  const [advancedFiltersOpen, setAdvancedFiltersOpen] = useState(false);
  useEffect(() => { try { localStorage.setItem(layoutStorageKey, JSON.stringify(layout)); } catch {} }, [layout]);
  useEffect(() => { const resized = () => setViewportWidth(window.innerWidth); window.addEventListener("resize", resized); return () => window.removeEventListener("resize", resized); }, []);
  const panelWidths = fitPanels(layout, viewportWidth);
  const [libraries, setLibraries] = useState<LibraryRecord[]>([]);
  const workspaceLibraries = workspaces.ready ? workspaces.activeGroup ? libraries.filter((library) => workspaces.activeGroup!.libraryIds.includes(library.id)) : libraries : [];
  const [results, setResults] = columnField(columns, columnHandle, "results");
  const [selected, setSelectedState] = columnField(columns, columnHandle, "selected");
  const [comparisonCandidates, setComparisonCandidates] = useState<AudioFileRecord[]>([]);
  const [matchComparisonLevel, setMatchComparisonLevel] = useState(false);
  const [playerSelection, setPlayerSelection] = useState<{ file: AudioFileRecord; owner: ResultColumnHandle; api: DesktopApi; autoPlaySignal: number; stopSignal: number } | null>(null);
  const autoPlaySequence = useRef(0);
  const playerOwner = playerSelection?.api === api ? columns.get(playerSelection.owner) : undefined;
  const playerFile = playerOwner?.view.selected?.id === playerSelection?.file.id && playerOwner?.view.selected?.path === playerSelection?.file.path ? playerSelection?.file ?? null : null;
  const playerLifetime = useMemo(() => ({}), [api, playerFile?.id, playerFile?.path, playerFile?.sizeBytes]);
  const selectPlayer = (owner: ResultColumnHandle, file: AudioFileRecord | null, audition = false) => {
    if (!columns.get(owner)) return;
    const autoPlaySignal = audition ? ++autoPlaySequence.current : 0;
    setPlayerSelection((previous) => file ? { file, owner, api, autoPlaySignal, stopSignal: sourceStopSignal } : previous?.owner.epoch === owner.epoch ? null : previous);
  };
  const setSelected = (file: AudioFileRecord | null) => {
    setSelectedState(file);
    if (isFocusedColumn()) selectPlayer(columnHandle, file);
  };
  const auditionComparison = (file: AudioFileRecord) => {
    if (!isFocusedColumn()) return;
    setSelectedState(file);
    selectPlayer(columnHandle, file, true);
  };
  const [query, setQuery] = columnField(columns, columnHandle, "query");
  const [scanSummary, setScanSummary] = useState<ScanSummary | null>(null);
  const [isScanning, setIsScanning] = useState(false);
  const [isSearching, setIsSearching] = columnField(columns, columnHandle, "isSearching");
  const [error, setError] = useState<string | null>(null);
  const [searchError, setSearchError] = columnField(columns, columnHandle, "error");
  const [pageRecovery, setPageRecovery] = columnField(columns, columnHandle, "pageRecovery");
  const [soundSeekerStatus, setSoundSeekerStatus] = useState<SoundSeekerIndexStatus | null>(null);
  const [soundSeekerError, setSoundSeekerError] = useState<string | null>(null);
  const [isRefreshingSoundSeeker, setIsRefreshingSoundSeeker] = useState(false);
  const [mode, setMode] = columnField(columns, columnHandle, "mode");
  const [searchReferenceId, setSearchReferenceId] = columnField(columns, columnHandle, "searchReferenceId");
  const [externalReference, setExternalReference] = columnField(columns, columnHandle, "externalReference");
  const [health, setHealth] = useState<Health | null>(null);
  const [historyStatusLifetime, setHistoryStatusLifetime] = useState<typeof apiLifetime | null>(null);
  const ownedHealth = historyStatusLifetime === apiLifetime ? health : null;
  const annPreviewState = ownedHealth?.annPreview?.state;
  const annPreviewLabel = annPreviewState === "building" ? "准备中" : annPreviewState === "ready" ? "已就绪" : annPreviewState === "unavailable" ? "不可用" : null;
  const importedLibraries = ownedHealth?.importedLibraries ?? [];
  const historySummary = historyStatusLifetime === apiLifetime ? health?.searchHistory : undefined;
  const historySettled = historySummary?.pending === 0 && historySummary.failed === 0 && historySummary.diagnostic === null;
  const [historyRetrying, setHistoryRetrying] = useState(false);
  const [historyRetryError, setHistoryRetryError] = useState<HistoryPersistenceError | null>(null);
  const historyRetryPending = useRef(false);
  const historyHealthRevision = useRef(0);
  const historyReconciliation = useRef({ requested: 0, completed: 0 });
  const [historyReconcileVersion, setHistoryReconcileVersion] = useState(0);
  const [catalogFacets, setFacets] = useState<Facets>({ categories: [], history: [] });
  const { facets, error: workspaceFacetError } = useWorkspaceFacets(api, catalogFacets, workspaces.activeGroup?.libraryIds, workspaces.ready);
  const [categoryLanguage, setCategoryLanguage] = useCategoryLanguage();
  const categoryNames = useMemo(() => new Map(catalogFacets.categories.flatMap((category): [string, string][] => [[category.catid, [categoryLabel(category.category, category.categoryZh, categoryLanguage), categoryLabel(category.subcategory, category.subcategoryZh, categoryLanguage)].filter(Boolean).join(" › ")], [`category:${category.category}`, categoryLabel(category.category, category.categoryZh, categoryLanguage)]])), [catalogFacets.categories, categoryLanguage]);
  const [libraryFilter, setLibraryFilter] = columnField(columns, columnHandle, "libraryFilter");
  const [ucsFilter, setUcsFilter] = columnField(columns, columnHandle, "ucsFilter");
  const [favoritesOnly, setFavoritesOnly] = columnField(columns, columnHandle, "favoritesOnly");
  const [searchInfo, setSearchInfo] = columnField(columns, columnHandle, "searchInfo");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [checked, setChecked] = columnField(columns, columnHandle, "checked");
  const [previewState, setPreviewState] = useState<{ lifetime: object; data: PreviewData } | null>(null);
  const preview = previewState?.lifetime === playerLifetime ? previewState.data : null;
  const [previewError, setPreviewError] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const audioRef = useRef<HTMLAudioElement>(null);
  const [sourceStopSignal, setSourceStopSignal] = useState(0);
  const playerAutoPlaySignal = playerSelection?.stopSignal === sourceStopSignal ? playerSelection.autoPlaySignal : 0;
  const [studioStopSignal, setStudioStopSignal] = useState(0);
  const [referenceStopSignal, setReferenceStopSignal] = useState(0);
  const { searchSequence } = runtime;
  const { searchOperation } = runtime;
  const { batchOperation } = runtime;
  const transferPending = useRef(false);
  const [pageOffset, setPageOffset] = columnField(columns, columnHandle, "pageOffset");
  const [, setResultScrollTop] = columnField(columns, columnHandle, "scrollTop");
  const [sort, setSort] = columnField(columns, columnHandle, "sort");
  const scopedSimilarity = isScopedSimilaritySort(sort) && Boolean(searchReferenceId);
  useEffect(() => {
    if (!scopedSimilarity || !api.request || focusedColumn.view.similarityReference || !searchReferenceId) return;
    let current = true;
    const referenceId = searchReferenceId;
    void api.request<AudioFileRecord>("detail", { file_id: referenceId }).then((file) => {
      if (!current || !file || file.id !== referenceId || file.libraryId !== libraryFilter || !file.fileName || !file.path) return;
      columns.setView(focusedColumn, (view) => view.searchReferenceId === referenceId ? { ...view, similarityReference: file } : view);
    }).catch(() => {});
    return () => { current = false; };
  }, [api, columns, focusedColumn.epoch, focusedColumn.view.similarityReference, libraryFilter, scopedSimilarity, searchReferenceId]);
  const [withinResults, setWithinResults] = columnField(columns, columnHandle, "withinResults");
  const [jobs, setJobs] = useState<IndexJob[]>([]);
  const [indexRefresh, setIndexRefresh] = useState<StatusRefresh>({ state: "idle", jobIds: [] });
  const [categoryRevision, setCategoryRevision] = useState(0);
  const [indexStatusError, setIndexStatusError] = useState<string | null>(null);
  const [indexStatusLifetime, setIndexStatusLifetime] = useState<typeof apiLifetime | null>(null);
  const statusController = useRef<ReturnType<typeof createStatusController> | null>(null);
  const [studioOpen, setStudioOpen] = useState(false);
  const [studioMounted, setStudioMounted] = useState(false);
  const studioBeforeRestart = useRef<(() => Promise<void>) | null>(null);
  const [updateNoticeHost, setUpdateNoticeHost] = useState<HTMLDivElement | null>(null);
  const [studioAddition, setStudioAddition] = useState<{ sequence: number; files: AudioFileRecord[] }>({ sequence: 0, files: [] });
  const [organizerOpen, setOrganizerOpen] = useState(false);
  useEffect(() => {
    if (!notice || libraryManagementOpen || batchOpen || organizerOpen) return;
    const timeout = setTimeout(() => setNotice((current) => current === notice ? "" : current), 9000);
    return () => clearTimeout(timeout);
  }, [notice, libraryManagementOpen, batchOpen, organizerOpen]);
  const organizerVisible = useRef(organizerOpen);
  organizerVisible.current = organizerOpen;
  const [organizerMounted, setOrganizerMounted] = useState(false);
  const [organization, setOrganization] = useState<OrganizationSummary>(emptyOrganization);
  const [organizationVersion, setOrganizationVersion] = useState(0);
  const organizationReadSequence = useRef(0);
  const historyReadSequence = useRef(0);
  const [extraFilters, setExtraFilters] = columnField(columns, columnHandle, "extraFilters");
  const [playlistTarget, setPlaylistTarget] = useState("");
  const [savedSearchName, setSavedSearchName] = useState("");
  const [lastSearch, setLastSearch] = columnField(columns, columnHandle, "lastSearch");
  const [personalizationMode, setPersonalizationMode] = columnField(columns, columnHandle, "personalizationMode");
  const [retrievalDraft, setRetrievalDraft] = columnField(columns, columnHandle, "retrievalDraft");
  const { retrievalRevision } = runtime;
  const { queryRevision } = runtime;
  const editRetrievalDraft = (value: RetrievalPolicyDraft) => { retrievalRevision.current++; setRetrievalDraft(value); };
  const keywordRefinementDraft = withinResults && mode === "keyword" && !searchReferenceId && !externalReference;
  const currentDraft: SearchOptions = { query, mode, sort, filters: { ...extraFilters, libraryId: libraryFilter, ucs: ucsFilter, favorite: favoritesOnly }, referenceId: searchReferenceId, externalReference, personalizationMode };
  const { draftState } = runtime;
  draftState.current = { options: currentDraft, withinResults, retrievalDraft, retrievalRevision: retrievalRevision.current };
  const draftRetrievalOptions = (searchMode: string, hasQuery: boolean): Pick<SearchOptions, "retrievalPolicy"> => {
    const retrievalPolicy = retrievalPolicyFromDraft(draftState.current.retrievalDraft, { mode: searchMode, hasQuery });
    return retrievalPolicy ? { retrievalPolicy } : {};
  };
  const [treeState, setTreeState] = useState<SearchTreeState>({ nodes: [], status: "loading", error: null });
  const treeStateRef = useRef(treeState);
  const treeController = useRef<ReturnType<typeof createSearchTreeController> | null>(null);
  const scrollPersistence = useMemo(() => createResultScrollQueue(columns, captureApiLifetime, (nodeId, position) => {
    const node = nodesRef.current.find((entry) => entry.id === nodeId);
    treeController.current?.update(nodeId, {
      scroll_top: position.scroll_top,
      ...(node?.offset === position.offset ? {} : { offset: position.offset }),
      ...(node?.selectedId === position.selected_id ? {} : { selected_id: position.selected_id }),
    });
  }), [columns, captureApiLifetime]);
  const { provisionalBrowse } = runtime;
  const { currentView } = runtime;
  currentView.current = { offset: pageOffset, selectedId: selected?.id ?? null };
  const { userRevision } = runtime;
  const { restoringNode } = runtime;
  const nodesRef = useRef<SearchNode[]>([]);
  const { activeNode } = runtime;
  const { resultTable } = runtime;
  const [batchText, setBatchText] = columnField(columns, columnHandle, "batchText");
  const [batchItems, setBatchItems] = columnField(columns, columnHandle, "batchItems");
  const [batchRunning, setBatchRunning] = columnField(columns, columnHandle, "batchRunning");
  const { batchControl } = runtime;
  const pendingColumnAction = useRef<{ handle: ResultColumnHandle; action: { type: "restore"; node: SearchNode } | { type: "page"; offset: number; append?: boolean } | { type: "search"; options: SearchOptions; parent?: Pick<SearchNode, "id" | "sessionId" | "durable">; progressive?: boolean } } | null>(null);
  const [columnActionRevision, setColumnActionRevision] = useState(0);
  useEffect(() => {
    apiLifetime.token = {};
    historyRetryPending.current = false;
    setHistoryRetrying(false); setHistoryRetryError(null);
    historyReconciliation.current = { requested: 0, completed: 0 };
    setHistoryReconcileVersion(0);
    setIsSearching(false); setBatchRunning(false); setBusy(false); setIsScanning(false);
    setPageRecovery(null);
    setBatchItems((items) => items.map((item) => item.status === "running" || item.status === "pending" ? { ...item, status: "cancelled" } : item));
    return () => {
      scrollPersistence.flush();
      apiLifetime.token = null;
      pendingColumnAction.current = null;
      for (const column of columns.getSnapshot().columns) cancelColumnRequests(column.runtime);
    };
  }, [apiLifetime]);
  const beginSearch = () => {
    progressive.clear();
    scrollPersistence.flush(columnHandle);
    const sequence = ++searchSequence.current;
    runtime.loadingMore.current = false;
    setPageRecovery(null);
    restoringNode.current = null;
    cancelOwnedRequest(searchOperation.current); searchOperation.current = null;
    return sequence;
  };
  const captureWorkspaceAction = () => {
    const ownsApi = captureApiLifetime();
    const sequence = searchSequence.current;
    const edits = userRevision.current;
    return () => ownsApi() && Boolean(columns.get(columnHandle)) && sequence === searchSequence.current && edits === userRevision.current;
  };
  const cancelTransfer = useRef<(() => void) | undefined>(undefined);
  useEffect(() => () => cancelTransfer.current?.(), [api, selected?.id]);
  const rememberNodeView = () => {
    scrollPersistence.flush();
    const view = columns.get(columnHandle)?.view;
    if (activeNode.current && view) treeController.current?.update(activeNode.current, resultHistoryPosition(view, resultTable.current?.scrollTop ?? view.scrollTop));
  };
  const addSearchNode = (configuration: SearchOptions, response: SearchResponse, parentId: string | null, parentSessionId?: string) => {
    if (!response.sessionId) return null;
    const category = configuration.filters.ucsCategory;
    const categoryName = category === "__uncategorized__" ? "未分类" : categoryNames.get(`category:${String(category)}`) || String(category);
    const title = configuration.externalReference ? `参考：${configuration.externalReference.fileName}` : configuration.referenceId ? `相似：#${configuration.referenceId}` : category && !configuration.query ? `分类：${categoryName}` : undefined;
    const node: SearchNode = { id: crypto.randomUUID(), key: searchKey(configuration, parentId), options: structuredClone(configuration), parentId, parentSessionId,
      sessionId: response.sessionId, offset: 0, total: response.total, selectedId: null, scrollTop: 0, ...(title ? { title } : {}) };
    if (!treeController.current?.add(node)) return null;
    if (title) treeController.current.update(node.id, { title });
    return node;
  };
  const materializeProvisionalBrowse = () => {
    const provisional = provisionalBrowse.current;
    if (!provisional) return;
    provisionalBrowse.current = null;
    if (provisional.sequence !== searchSequence.current) return;
    const node = addSearchNode(provisional.options, provisional.response, null);
    if (node) {
      activeNode.current = node.id;
      treeController.current?.update(node.id, { ...(isFocusedColumn() ? { active: true } : {}), offset: currentView.current.offset, selected_id: currentView.current.selectedId, scroll_top: resultTable.current?.scrollTop ?? 0 });
    }
  };
  const showWorkbench = () => { setStudioOpen(false); setOrganizerOpen(false); setLibraryManagementOpen(false); setBatchOpen(false); };
  const showIndexes = () => { showWorkbench(); setLibraryManagementOpen(true); };
  const openStudio = () => { showWorkbench(); setStudioMounted(true); setStudioOpen(true); };
  const addToStudio = (files: AudioFileRecord[]) => { setStudioAddition((value) => ({ sequence: value.sequence + 1, files })); openStudio(); };
  const loadOrganization = useCallback(async () => {
    const ownsApi = captureApiLifetime();
    if (!ownsApi() || !api.request) return;
    const sequence = ++organizationReadSequence.current;
    const historySequence = ++historyReadSequence.current;
    try {
      const value = await api.request<OrganizationSummary>("organization");
      if (!ownsApi() || sequence !== organizationReadSequence.current) return;
      setOrganization((current) => ({ ...value, searchHistory: historySequence === historyReadSequence.current ? value.searchHistory : current.searchHistory }));
      setOrganizationVersion((version) => version + 1);
      if (historySequence === historyReadSequence.current) setHistoryRetryError((current) => current?.source === "organization" ? null : current);
    } catch (reason) {
      if (ownsApi() && sequence === organizationReadSequence.current) throw reason;
    }
  }, [api, captureApiLifetime]);
  useEffect(() => { void loadOrganization().catch((reason) => setError(String(reason))); }, [loadOrganization]);

  const onSourcePlayed = useCallback(() => {
    setStudioStopSignal((value) => value + 1);
    setReferenceStopSignal((value) => value + 1);
    const ownsApi = captureApiLifetime();
    if (!api.request || !playerFile || !ownsApi()) return;
    void api.request("record_interaction", { file_ids: [playerFile.id], action: "play" })
      .then(() => { if (ownsApi() && organizerVisible.current) return loadOrganization(); })
      .catch((reason) => { if (ownsApi()) setError(String(reason)); });
  }, [api, playerFile?.id, captureApiLifetime, loadOrganization]);

  useEffect(() => {
    if (!api.request || !organizerOpen || !historySettled || historyReconcileVersion <= historyReconciliation.current.completed) return;
    const ownsApi = captureApiLifetime();
    if (!ownsApi()) return;
    let active = true;
    const sequence = ++historyReadSequence.current;
    const ownsHistory = () => active && ownsApi() && sequence === historyReadSequence.current;
    const refreshHistory = async () => {
      try {
        const value = await api.request!<OrganizationSummary>("organization");
        if (!ownsHistory()) return;
        setOrganization((current) => ({ ...current, searchHistory: value.searchHistory }));
        historyReconciliation.current.completed = historyReconcileVersion;
        setHistoryRetryError((current) => current?.source === "organization" ? null : current);
      } catch (reason) {
        if (ownsHistory()) setHistoryRetryError({ source: "organization", message: `素材管理历史刷新失败：${reason instanceof Error ? reason.message : String(reason)}（请使用“刷新记录”；未重新执行搜索）` });
      }
    };
    void refreshHistory();
    return () => { active = false; };
  }, [api, captureApiLifetime, organizerOpen, historySettled, historyReconcileVersion]);
  const refreshAnnotations = async () => {
    const ownsApi = captureApiLifetime();
    await loadOrganization();
    if (ownsApi() && selected && api.request) {
      const detail = await api.request<AudioFileRecord>("detail", { file_id: selected.id });
      if (ownsApi()) updateVisibleMetadata(detail);
    }
  };

  const refreshOwnedStatus = useCallback(() => {
    const ownsApi = captureApiLifetime();
    return ownsApi() ? statusController.current?.refresh() ?? Promise.resolve() : Promise.resolve();
  }, [captureApiLifetime]);

  const retrySearchHistory = async () => {
    const ownsApi = captureApiLifetime();
    if (!ownsApi() || !api.request || !canRetrySearchHistory(historySummary) || historyRetryPending.current) return;
    historyRetryPending.current = true;
    setHistoryRetrying(true); setHistoryRetryError(null);
    let refreshHealthRevision: number | null = null;
    try {
      await api.request<SearchHistorySummary>("retry_search_history", {});
      if (!ownsApi()) return;
      refreshHealthRevision = historyHealthRevision.current;
      setHistoryReconcileVersion(++historyReconciliation.current.requested);
      await refreshOwnedStatus();
    } catch (reason) {
      if (!ownsApi()) return;
      const message = reason instanceof Error ? reason.message : String(reason);
      if (refreshHealthRevision === null) setHistoryRetryError({ source: "retry", message: `搜索历史重试失败：${message}（未重新执行搜索）` });
      else if (refreshHealthRevision === historyHealthRevision.current) setHistoryRetryError({ source: "status", message: `搜索历史状态刷新失败：${message}（重试请求已完成，等待状态确认；未重新执行搜索）` });
      else setError(`筛选信息刷新失败：${message}（历史重试请求已完成）`);
    } finally {
      if (ownsApi()) { historyRetryPending.current = false; setHistoryRetrying(false); }
    }
  };

  useEffect(() => {
    let active = true;
    let operation: OwnedRequest<PreviewData> | null = null;
    setPreviewState(null);
    setPreviewError("");
    if (playerFile && api.request) {
      setPreviewLoading(true);
      operation = ownedRequest<PreviewData>(api, "preview", { file_id: playerFile.id, phase: "waveform" }, "preview");
      operation
        .then(async (wave) => {
          if (!active) return;
          if (wave.fileId !== undefined && wave.fileId !== playerFile.id
            || !wave.path && (!wave.sourceIdentity || wave.fileId !== playerFile.id || !Number.isFinite(wave.duration) || wave.duration <= 0)) {
            throw new Error("波形与当前素材不匹配，请重新选择素材");
          }
          setPreviewState({ lifetime: playerLifetime, data: wave });
          if (wave.path) return;
          operation = ownedRequest<PreviewData>(api, "preview", { file_id: playerFile.id, source_identity: wave.sourceIdentity }, "preview");
          const audio = await operation;
          if (!active) return;
          if (!audio.path || audio.sourceIdentity !== wave.sourceIdentity || audio.fileId !== wave.fileId || audio.duration !== wave.duration) {
            throw new Error("试听音频与波形源文件不匹配，请重新选择素材");
          }
          setPreviewState({ lifetime: playerLifetime, data: audio });
        })
        .catch((reason) => { if (active && !isRequestCancelled(reason)) setPreviewError(String(reason)); })
        .finally(() => { operation = null; if (active) setPreviewLoading(false); });
    } else setPreviewLoading(false);
    return () => { active = false; cancelOwnedRequest(operation); };
  }, [playerLifetime]);

  const restoreNode = async (node: SearchNode, preservePolicyDraft = false) => {
    if (!apiLifetime.token || node.deleting) return;
    provisionalBrowse.current = null;
    rememberNodeView();
    const target = nodesRef.current.find((entry) => entry.id === node.id) ?? node;
    const before = draftState.current;
    const beforeQueryRevision = queryRevision.current;
    const sequence = beginSearch();
    restoringNode.current = target.id;
    setIsSearching(true); setSearchError(null);
    let previewPending = true;
    const ownsPreviewApi = captureApiLifetime();
    if (!results.length && !searchInfo && target.parentId === null && target.offset === 0 && target.options.query === ""
      && target.options.mode === "hybrid" && target.options.sort === "relevance"
      && Object.entries(target.options.filters).every(([key, value]) => key === "libraryIds" || value === undefined)) {
      void workspaces.ensureReady().then((state) => {
        if (matchesWorkspace(state, target.options)) requestStartupPreview(api, state, () => previewPending && ownsPreviewApi() && sequence === searchSequence.current, setResults);
      }).catch(() => {});
    }
    try {
      const operation = ownedRequest<SearchResponse>(api, "search", nodeSnapshotRequest(target), "search", runtime.requestOwner);
      searchOperation.current = operation;
      const response = await operation;
      if (sequence !== searchSequence.current || !nodesRef.current.some((entry) => entry.id === target.id && !entry.deleting)) return;
      scrollPersistence.flush(columnHandle);
      activeNode.current = target.id;
      if (response.sessionId) treeController.current?.session(target.id, response.sessionId);
      if (isFocusedColumn()) treeController.current?.update(target.id, { active: true });
      const restoredOptions = mergeRestoredOptions(target.options, before.options, draftState.current.options);
      if (beforeQueryRevision !== queryRevision.current) {
        restoredOptions.query = draftState.current.options.query; restoredOptions.mode = draftState.current.options.mode;
        restoredOptions.referenceId = draftState.current.options.referenceId; restoredOptions.externalReference = draftState.current.options.externalReference;
      }
      applySearchOptions(restoredOptions, preservePolicyDraft || before.retrievalRevision !== draftState.current.retrievalRevision);
      setResults(response.results); setSearchInfo(response); setLastSearch(target.options); setPageOffset(target.offset);
      if (draftState.current.withinResults === before.withinResults) setWithinResults(Boolean(target.parentId));
      setChecked(new Set());
      setSelected(response.results.find((item) => item.id === target.selectedId) ?? null);
      setResultScrollTop(target.scrollTop);
      requestAnimationFrame(() => { if (sequence === searchSequence.current && resultTable.current) resultTable.current.scrollTop = target.scrollTop; });
    } catch (reason) {
      if (sequence === searchSequence.current && !isRequestCancelled(reason)) {
        const missingSnapshot = isExpiredSearchSnapshot(reason);
        for (const column of columns.getSnapshot().columns) {
          if (column.runtime.activeNode.current !== target.id && column.runtime.restoringNode.current !== target.id) continue;
          cancelColumnRequests(column.runtime);
          column.runtime.restoringNode.current = null;
          column.runtime.provisionalBrowse.current = null;
          const keepPage = missingSnapshot && column.runtime.activeNode.current === target.id && Boolean(column.view.searchInfo);
          columns.setView(column, (view) => ({
            ...view,
            ...(!keepPage ? { results: [], selected: null, checked: new Set(), searchInfo: null, lastSearch: null, scrollTop: 0 } : {}),
            error: String(reason),
            pageRecovery: target.durable || missingSnapshot ? { kind: "restore", nodeId: target.id } : null,
            isSearching: false,
            batchRunning: false,
            batchItems: view.batchItems.map((item) => item.status === "running" || item.status === "pending" ? { ...item, status: "cancelled" } : item),
          }));
        }
      }
    }
    finally { previewPending = false; if (sequence === searchSequence.current) { restoringNode.current = null; searchOperation.current = null; setIsSearching(false); } }
  };

  const runSearch = async (offset = 0, referenceId?: number, options?: SearchOptions, paging = false, preserveScope = false, force = false, forcedParent?: Pick<SearchNode, "id" | "sessionId" | "durable">, allowProgress = false, append = false) => {
    if (!apiLifetime.token) return;
    let workspaceState: LibraryScopeState;
    const ownsWorkspaceRequest = captureApiLifetime();
    const ownsAction = captureWorkspaceAction();
    try { workspaceState = paging || options || workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady(); }
    catch (reason) { if (ownsWorkspaceRequest()) setSearchError(String(reason)); return; }
    if (!ownsAction()) return;
    if (append && (isSearching || !searchInfo?.hasMore || offset !== pageOffset + results.length)) return;
    materializeProvisionalBrowse();
    const currentReference = referenceId ?? searchReferenceId;
    const currentExternal = referenceId === undefined ? externalReference : undefined;
    let configuration: SearchOptions;
    try {
      const draftFilters = { ...extraFilters, libraryId: libraryFilter, ucs: ucsFilter, favorite: favoritesOnly };
      configuration = canonicalSearchOptions((paging ? lastSearch : options) || { query: query.trim(), mode: currentReference || currentExternal ? "audio" : mode, filters: withinResults ? draftFilters : workspaceFilters(workspaceState, draftFilters), sort, ...draftRetrievalOptions(currentReference || currentExternal ? "audio" : mode, Boolean(query.trim() || currentReference || currentExternal)), ...(personalizationMode !== "neutral" ? { personalizationMode } : {}), ...(currentReference ? { referenceId: currentReference } : {}), ...(currentExternal ? { externalReference: currentExternal } : {}) });
    } catch (reason) { setSearchError(String(reason)); return; }
    if (referenceId !== undefined && !paging && !options) { setMode("audio"); setSearchReferenceId(referenceId); setExternalReference(undefined); }
    const refine = !paging && (Boolean(forcedParent) || (withinResults && (!options || preserveScope)));
    const parentId = refine ? forcedParent?.id ?? activeNode.current ?? searchInfo?.sessionId ?? null : null;
    const parentSessionId = refine ? forcedParent?.sessionId ?? searchInfo?.sessionId : undefined;
    const parent = forcedParent ?? nodesRef.current.find((node) => node.id === parentId) ?? { id: parentId ?? "", sessionId: parentSessionId ?? "" };
    const trackedParent = nodesRef.current.some((node) => node.id === parentId);
    const pageNode = nodesRef.current.find((node) => node.id === activeNode.current);
    if (refine) {
      try { nodeParentRequest(parent); }
      catch (reason) { setSearchError(String(reason)); return; }
    }
    if (!paging && !refine && columnState.enabled && configuration.mode !== "audio" && (focusedColumn.kind === "audio" || focusedColumn.kind === "similar")) {
      rememberNodeView();
      const { libraryId, ucs, favorite, ...extra } = configuration.filters;
      const view = { ...focusedColumn.view, results: [], selected: null, checked: new Set<number>(), searchInfo: null, lastSearch: null, nodeId: null, pageOffset: 0, scrollTop: 0, error: null, pageRecovery: null, withinResults: false, query: configuration.query, mode: configuration.mode, sort: configuration.sort, searchReferenceId: configuration.referenceId, externalReference: configuration.externalReference, libraryFilter: String(libraryId || ""), ucsFilter: String(ucs || ""), favoritesOnly: Boolean(favorite), extraFilters: extra };
      const opened = columns.open({ name: configuration.query || "全部素材", kind: "search", view });
      queueColumnAction(opened, { type: "search", options: configuration, progressive: allowProgress });
      return;
    }
    if (!paging && !force && api.request) {
      const existing = [...nodesRef.current].reverse().find((node) => node.key === searchKey(configuration, parentId));
      if (existing) { await restoreNode(existing, true); return; }
    }
    const reservation = !paging ? treeController.current?.reserve() : undefined;
    if (!paging && !reservation) return;
    if (!paging) rememberNodeView();
    const sequence = beginSearch();
    setSearchError(null);
    runtime.loadingMore.current = append;
    setIsSearching(true);
    const progressId = allowProgress && !paging && !refine && api.request && ownedHealth?.capabilities?.progressiveSearch === 1 ? crypto.randomUUID() : undefined;
    let stopProgress: (() => void) | undefined;
    try {
      if (paging && !pageNode?.durable && !searchInfo?.sessionId) throw new Error("搜索快照不可用，请重新搜索后翻页");
      const parentParams = refine ? nodeParentRequest(parent) : {};
      const useSavedPage = pageNode?.durable && pageRecovery?.kind === "page" && pageRecovery.nodeId === pageNode.id;
      const pageRequest = paging ? pageNode
        ? (useSavedPage ? nodeSnapshotRequest(pageNode, offset) : nodePageRequest(pageNode, offset))
        : { session_id: searchInfo!.sessionId, limit: 200, offset } : undefined;
      const operation = api.request
        ? ownedRequest<SearchResponse>(api, "search", pageRequest ?? { query: configuration.query, mode: configuration.mode,
                limit: 200, offset, filters: configuration.filters, reference_id: configuration.referenceId, sort: configuration.sort,
                ...(configuration.externalReference ? { external_reference: configuration.externalReference } : {}),
                ...(configuration.personalizationMode ? { personalization_mode: configuration.personalizationMode } : {}),
                ...(configuration.retrievalPolicy ? { retrieval_policy: configuration.retrievalPolicy } : {}),
                ...parentParams, ...(progressId ? { progress_id: progressId } : {}) }, "search", runtime.requestOwner)
        : api.searchAudio(query.trim(), 200).then((found): SearchResponse => ({ results: found, total: 0, hasMore: false, warning: null, elapsedMs: 0, totalIsExact: true }));
      searchOperation.current = operation;
      if (progressId) stopProgress = progressive.start(progressId, () => ownsWorkspaceRequest() && Boolean(columns.get(columnHandle)) && isFocusedColumn() && sequence === searchSequence.current);
      let response: SearchResponse;
      try { response = await operation; }
      catch (reason) {
        const saved = nodesRef.current.find((node) => node.id === pageNode?.id && node.durable && !node.deleting);
        if (!pageRequest || !("session_id" in pageRequest) || !pageRequest.session_id || !isExpiredSearchSnapshot(reason) || !saved || activeNode.current !== saved.id
            || !ownsWorkspaceRequest() || sequence !== searchSequence.current || !columns.get(columnHandle)) throw reason;
        const recovery = ownedRequest<SearchResponse>(api, "search", nodeSnapshotRequest(saved, offset), "search", runtime.requestOwner);
        searchOperation.current = recovery;
        response = await recovery;
      }
      if (sequence !== searchSequence.current) return;
      if (refine && trackedParent && !nodesRef.current.some((node) => node.id === parentId && !node.deleting)) return;
      scrollPersistence.flush(columnHandle);
      if (append) {
        if (response.total !== searchInfo?.total || !response.results.length) throw new Error("原结果已变化，无法继续加载；已保留当前结果。");
        if (activeNode.current && response.sessionId) treeController.current?.session(activeNode.current, response.sessionId);
        columns.setView(columnHandle, (current) => ({ ...current, results: [...current.results, ...response.results], searchInfo: response }));
        return;
      }
      if (!paging) {
        reservation?.consume();
        activeNode.current = addSearchNode(configuration, response, parentId, parentSessionId)?.id ?? null;
        if (activeNode.current && isFocusedColumn()) treeController.current?.update(activeNode.current, { active: true });
      }
      else if (activeNode.current) {
        if (response.sessionId) treeController.current?.session(activeNode.current, response.sessionId);
        if (isFocusedColumn()) treeController.current?.update(activeNode.current, { offset, selected_id: null, scroll_top: 0 });
      }
      setResults(response.results);
      setSearchInfo(response);
      setLastSearch(configuration);
      setPageOffset(offset);
      if (options && !preserveScope) setWithinResults(Boolean(forcedParent));
      setSelected(null);
      setChecked(new Set());
      setResultScrollTop(0);
      if (resultTable.current) resultTable.current.scrollTop = 0;
    } catch (reason) {
      if (sequence === searchSequence.current && !isRequestCancelled(reason)) {
        const missingPage = paging && isExpiredSearchSnapshot(reason);
        setSearchError(missingPage ? "原搜索快照已不可用，已保留当前结果。" : reason instanceof Error ? reason.message : String(reason));
        if (paging && (pageNode?.durable || missingPage)) {
          setPageRecovery({ kind: "page", nodeId: pageNode?.id ?? null, offset, append });
        }
      }
    } finally {
      stopProgress?.();
      reservation?.release();
      if (sequence === searchSequence.current) { searchOperation.current = null; runtime.loadingMore.current = false; setIsSearching(false); }
    }
  };

  const applySearchOptions = (options: SearchOptions, preserveRetrievalDraft = false) => {
    const nextRetrievalDraft = retrievalDraftFromPolicy(options.retrievalPolicy);
    if (!preserveRetrievalDraft) editRetrievalDraft(nextRetrievalDraft);
    const { libraryId, ucs, favorite, ...extra } = options.filters;
    setQuery(options.query); setMode(options.mode); setSearchReferenceId(options.referenceId); setExternalReference(options.externalReference);
    setSort(options.sort);
    setPersonalizationMode(options.personalizationMode ?? "neutral");
    setLibraryFilter(String(libraryId || "")); setUcsFilter(String(ucs || "")); setFavoritesOnly(Boolean(favorite)); setExtraFilters(extra);
  };
  const restoreSearch = (options: SearchOptions) => {
    if (!apiLifetime.token) return;
    try { options = canonicalSearchOptions(options); applySearchOptions(options); }
    catch (reason) { setError(String(reason)); return; }
    setWithinResults(false); showWorkbench();
    void runSearch(0, options.referenceId, options, false, false, true);
  };
  const browseResources = async (filters: SearchOptions["filters"], resetScope = false) => {
    if (!apiLifetime.token) return;
    const ownsApi = captureApiLifetime();
    const ownsAction = captureWorkspaceAction();
    let workspaceState: LibraryScopeState;
    try { workspaceState = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady(); }
    catch (reason) { if (ownsApi()) setError(String(reason)); return; }
    if (!ownsAction()) return;
    const merged = workspaceFilters(workspaceState, resetScope ? { ...filters } : { ...extraFilters, libraryId: libraryFilter, ucs: ucsFilter, favorite: favoritesOnly, ...filters });
    if (merged.pathPrefix === "") delete merged.pathPrefix;
    const resourceQuery = resetScope ? "" : query.trim();
    const resourceMode = resetScope && mode === "audio" ? "hybrid" : mode;
    let options: SearchOptions;
    try { options = { query: resourceQuery, mode: resourceMode, sort: resetScope && scopedSimilarity ? "relevance" : sort, filters: merged, ...draftRetrievalOptions(resourceMode, Boolean(resourceQuery || (!resetScope && (searchReferenceId || externalReference)))), ...(!resetScope && searchReferenceId ? { referenceId: searchReferenceId } : {}), ...(!resetScope && externalReference ? { externalReference } : {}), ...(personalizationMode !== "neutral" ? { personalizationMode } : {}) }; }
    catch (reason) { setError(String(reason)); return; }
    applySearchOptions(options, true);
    setOrganizerOpen(false);
    if (resetScope) setWithinResults(false);
    void runSearch(0, undefined, options, false, !resetScope, resetScope);
  };
  const startBatch = async () => {
    if (!apiLifetime.token || !api.request || batchControl.current.running) return;
    const ownsApi = captureApiLifetime();
    materializeProvisionalBrowse();
    const parentId = withinResults ? activeNode.current ?? searchInfo?.sessionId ?? null : null;
    const parentSessionId = withinResults ? searchInfo?.sessionId : undefined;
    const batchParent = nodesRef.current.find((node) => node.id === parentId) ?? { id: parentId ?? "", sessionId: parentSessionId ?? "" };
    const control = { running: true, stopped: false, parentId };
    batchControl.current = control;
    setBatchRunning(true);
    const releasePreparation = () => { control.running = false; if (batchControl.current === control) setBatchRunning(false); };
    setError(null);
    let queries: string[];
    let frozen: SearchOptions;
    try {
      const workspaceState = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady();
      if (!ownsApi() || batchControl.current !== control || control.stopped) { releasePreparation(); return; }
      if (mode === "audio") throw new Error("批量查询适用于文字搜索，请先选择混合、关键词或CLAP语义模式");
      queries = batchQueries(batchText);
      if (withinResults) nodeParentRequest(batchParent);
      const draftFilters = { ...extraFilters, libraryId: libraryFilter, ucs: ucsFilter, favorite: favoritesOnly };
      frozen = canonicalSearchOptions({ query: "", mode, sort, filters: withinResults ? draftFilters : workspaceFilters(workspaceState, draftFilters), ...draftRetrievalOptions(mode, true), ...(personalizationMode !== "neutral" ? { personalizationMode } : {}) });
    } catch (reason) { releasePreparation(); if (ownsApi()) setError(String(reason)); return; }
    const reservation = treeController.current?.reserve(queries.length);
    if (!reservation) { releasePreparation(); return; }
    setBatchRunning(true); setBatchItems(queries.map((value) => ({ query: value, status: "pending" })));
    try {
      await executeBatch(queries, async (value) => {
        const configuration = { ...frozen, query: value };
        const operation = ownedRequest<SearchResponse>(api, "search", { query: value, mode: configuration.mode, filters: configuration.filters, sort: configuration.sort, limit: 200, offset: 0,
          ...(configuration.personalizationMode ? { personalization_mode: configuration.personalizationMode } : {}), ...(configuration.retrievalPolicy ? { retrieval_policy: configuration.retrievalPolicy } : {}), ...(parentId ? nodeParentRequest(nodesRef.current.find((node) => node.id === parentId) ?? batchParent) : {}) }, "batch", runtime.requestOwner);
        batchOperation.current = operation;
        try {
          const response = await operation;
          if (!control.stopped && batchControl.current === control) { reservation.consume(); addSearchNode(configuration, response, parentId, parentSessionId); }
        } finally { if (batchOperation.current === operation) batchOperation.current = null; }
      }, () => control.stopped, (index, status, batchError) => {
        if (batchControl.current === control) setBatchItems((items) => items.map((item, position) => position === index ? { ...item, status, error: batchError } : item));
      });
    } finally { reservation.release(); control.running = false; if (batchControl.current === control) setBatchRunning(false); }
  };
  const rerunNode = (node: SearchNode) => {
    if (!apiLifetime.token) return;
    const parent = node.parentId ? nodesRef.current.find((entry) => entry.id === node.parentId) ?? { id: node.parentId, sessionId: node.parentSessionId ?? "", durable: node.durable } : undefined;
    if (parent && !parent.durable && !parent.sessionId) { setError("父搜索快照不可用，不能扩大搜索范围"); return; }
    applySearchOptions(node.options);
    void runSearch(0, node.options.referenceId, node.options, false, false, true, parent);
  };
  const removeNode = async (id: string, restoreFallback = true) => {
    const controller = treeController.current;
    const sequence = searchSequence.current;
    const edits = userRevision.current;
    const deleted = await controller?.remove(id);
    if (!deleted || controller !== treeController.current) return false;
    for (const column of [...columns.getSnapshot().columns]) {
      if (column.epoch === columnHandle.epoch) continue;
      const owner = column.runtime;
      if (owner.batchControl.current.parentId && deleted.deletedIds.includes(owner.batchControl.current.parentId)) { owner.batchControl.current.stopped = true; cancelOwnedRequest(owner.batchOperation.current); }
      const affected = [owner.activeNode.current, owner.restoringNode.current].some((nodeId) => nodeId && deleted.deletedIds.includes(nodeId));
      if (!affected) continue;
      cancelColumnRequests(owner);
      owner.activeNode.current = null;
      owner.restoringNode.current = null;
      columns.setView(column, () => createResultView());
      if (!column.pinned && column.id !== "main" && column.id !== columns.focused().id) columns.close(column);
    }
    if (batchControl.current.parentId && deleted.deletedIds.includes(batchControl.current.parentId)) {
      batchControl.current.stopped = true; cancelOwnedRequest(batchOperation.current);
    }
    const removesRestore = Boolean(restoringNode.current && deleted.deletedIds.includes(restoringNode.current));
    const removesActive = Boolean(activeNode.current && deleted.deletedIds.includes(activeNode.current));
    const ownsSearch = sequence === searchSequence.current;
    if (removesRestore || (removesActive && ownsSearch)) { beginSearch(); setIsSearching(false); }
    if (removesActive) {
      activeNode.current = null;
      setResults([]); setSelected(null); setChecked(new Set()); setSearchInfo(null); setLastSearch(null); setPageOffset(0);
      if (edits === userRevision.current) setWithinResults(false);
    }
    if (restoreFallback && (removesActive || (removesRestore && !activeNode.current)) && ownsSearch && isFocusedColumn() && edits === userRevision.current) {
      const fallback = nodesRef.current.find((node) => node.id === deleted.activeId);
      if (fallback) void restoreNode(fallback);
      else void homeColumn();
    }
    return true;
  };

  const removeNodes = async (ids: string[]) => {
    const controller = treeController.current;
    const edits = userRevision.current;
    const hadActive = Boolean(activeNode.current || restoringNode.current);
    let succeeded = true;
    for (const id of ids) {
      if (controller !== treeController.current) return false;
      if (!nodesRef.current.some((node) => node.id === id)) continue;
      if (!await removeNode(id, false)) { succeeded = false; break; }
    }
    if (hadActive && controller === treeController.current && !activeNode.current && !restoringNode.current && edits === userRevision.current && isFocusedColumn()) void homeColumn();
    return succeeded;
  };

  useEffect(() => {
    const sequence = searchSequence.current;
    const edits = userRevision.current;
    const controller = createSearchTreeController(api.request?.bind(api), (state) => { nodesRef.current = state.nodes; treeStateRef.current = state; setTreeState(state); });
    treeController.current = controller;
    nodesRef.current = []; activeNode.current = null; provisionalBrowse.current = null;
    for (const column of columns.getSnapshot().columns) {
      column.runtime.activeNode.current = null;
      column.runtime.provisionalBrowse.current = null;
      column.runtime.restoringNode.current = null;
      columns.setView(column, (view) => ({ ...view, results: [], selected: null, checked: new Set(), searchInfo: null, lastSearch: null, pageOffset: 0, nodeId: null, scrollTop: 0, error: null, pageRecovery: null, isSearching: false, batchRunning: false, batchItems: view.batchItems.map((item) => item.status === "running" || item.status === "pending" ? { ...item, status: "cancelled" } : item) }));
    }
    setResults([]); setSelected(null); setChecked(new Set()); setSearchInfo(null); setLastSearch(null); setPageOffset(0);
    void controller.load().then(async (tree) => {
      let workspaceState: LibraryScopeState;
      try { workspaceState = await workspaces.ensureReady(); }
      catch (reason) { if (treeController.current === controller) setError(String(reason)); return; }
      if (treeController.current !== controller || sequence !== searchSequence.current) return;
      const target = tree?.activeId && edits === userRevision.current ? nodesRef.current.find((node) => node.id === tree.activeId && matchesWorkspace(workspaceState, node.options)) : undefined;
      if (target) await restoreNode(target);
      else materializeProvisionalBrowse();
    });
    return () => { controller.dispose(); if (treeController.current === controller) treeController.current = null; };
  }, [api]);

  useEffect(() => {
    const id = activeNode.current;
    if (!id) return;
    const node = nodesRef.current.find((entry) => entry.id === id);
    const position = resultHistoryPosition(focusedColumn.view, resultTable.current?.scrollTop ?? focusedColumn.view.scrollTop);
    if (node && (node.offset !== position.offset || node.selectedId !== position.selected_id)) treeController.current?.update(id, position);
  }, [pageOffset, selected?.id, focusedColumn.epoch]);
  useEffect(() => {
    const id = activeNode.current;
    if (id && apiLifetime.token) treeController.current?.update(id, { active: true, ...resultHistoryPosition(focusedColumn.view, focusedColumn.view.scrollTop) });
  }, [focusedColumn.epoch, apiLifetime]);

  const focusColumn = (handle: ResultColumnHandle) => {
    if (!columns.get(handle) || columns.focused().epoch === handle.epoch) return;
    progressive.clear();
    rememberNodeView();
    columns.focus(handle);
    const target = columns.get(handle)!;
    const id = target.runtime.activeNode.current ?? target.view.nodeId;
    if (id) treeController.current?.update(id, { active: true });
  };
  const rehomePlayer = (donor: ResultColumnHandle | undefined) => {
    if (!donor) return;
    const main = columns.getSnapshot().columns.find((column) => column.id === "main");
    if (!main) return;
    setPlayerSelection((previous) => previous?.api === api && previous.owner.epoch === donor.epoch ? { ...previous, owner: { id: main.id, epoch: main.epoch } } : previous);
  };
  const closeColumn = (handle: ResultColumnHandle) => {
    if (!columns.get(handle)) return;
    if (tabPresentation !== "legacy") { closeSearchTab(handle.id); return; }
    rememberNodeView();
    const donor = handle.id === "main" ? columns.getSnapshot().columns.find((column) => column.id !== "main") : undefined;
    if (columns.close(handle)) rehomePlayer(donor);
  };
  const setColumnsEnabled = (enabled: boolean) => {
    if (tabPresentation !== "legacy") { setTabPresentation(enabled ? "split" : "tabs"); return; }
    rememberNodeView();
    const donor = !enabled && columns.focused().id !== "main" ? columns.focused() : undefined;
    columns.setEnabled(enabled);
    rehomePlayer(donor);
  };
  const queueColumnAction = (handle: ResultColumnHandle, action: NonNullable<typeof pendingColumnAction.current>["action"]) => {
    if (!columns.get(handle)) return;
    focusWorkbenchPane(handle);
    pendingColumnAction.current = { handle, action };
    setColumnActionRevision((revision) => revision + 1);
  };
  const switchTabPlayer = (handle: ResultColumnHandle) => {
    const next = columns.get(handle);
    if (!next) return;
    audioRef.current?.pause();
    setSourceStopSignal((value) => value + 1);
    selectPlayer(next, next.view.selected);
    if (!next.view.selected) setPlayerSelection(null);
  };
  const focusSearchTab = (id: string) => {
    const handle = columns.getSnapshot().columns.find((column) => column.id === id);
    if (!handle || handle.epoch === columns.focused().epoch) return;
    focusColumn(handle);
    switchTabPlayer(handle);
  };
  const focusWorkbenchPane = (handle: ResultColumnHandle) => {
    if (!columns.get(handle)) return;
    if (tabPresentation === "legacy") focusColumn(handle);
    else focusSearchTab(handle.id);
  };
  const closeSearchTab = (id: string) => {
    const handle = columns.getSnapshot().columns.find((column) => column.id === id);
    if (!handle) return;
    const wasFocused = columns.focused().epoch === handle.epoch;
    rememberNodeView();
    if (columns.close(handle, true) && wasFocused) { progressive.clear(); switchTabPlayer(columns.focused()); }
  };
  const newSearchTab = (text = "") => {
    rememberNodeView();
    progressive.clear();
    setTabPresentation("tabs");
    const opened = columns.open({ name: "新搜索", separate: true, view: { ...createResultView(), query: text } });
    switchTabPlayer(opened);
    searchField.current?.focus();
  };
  const openIndexedFolder = async (folder: IndexedFolder, kind = "folder") => {
    if (!apiLifetime.token) return;
    const ownsAction = captureWorkspaceAction();
    let options: SearchOptions;
    try {
      const state = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady();
      if (!ownsAction()) return;
      const filters = workspaceFilters(state, { libraryId: folder.libraryId, pathPrefix: folder.pathPrefix });
      if (Array.isArray(filters.libraryIds) && !filters.libraryIds.includes(folder.libraryId)) {
        setSearchError("该目录不在当前工作区内");
        return;
      }
      options = canonicalSearchOptions({ query: "", mode: "hybrid", sort: "relevance", filters });
    } catch (reason) { if (ownsAction()) setSearchError(String(reason)); return; }
    setTabPresentation("tabs");
    const originSeed = indexedFolderKey(folder);
    const existing = columns.getSnapshot().columns.find((column) => column.kind === kind && column.originSeed === originSeed &&
      (column.view.isSearching || column.view.lastSearch && searchKey(column.view.lastSearch, null) === searchKey(options, null) && !column.view.pageRecovery));
    if (existing) { focusSearchTab(existing.id); return; }
    rememberNodeView();
    progressive.clear();
    const view = { ...createResultView(), libraryFilter: folder.libraryId, extraFilters: { pathPrefix: folder.pathPrefix } };
    const opened = columns.open({ name: folder.name, kind, originSeed, view, separate: true });
    switchTabPlayer(opened);
    queueColumnAction(opened, { type: "search", options });
  };
  const openPackage = (art: PackageArtwork) => { void openIndexedFolder({ libraryId: art.libraryId, name: art.packageName, pathPrefix: art.pathPrefix }, "package"); };
  const findInLibrary = async (item: AudioFileRecord) => {
    if (!apiLifetime.token || !item.libraryId) return;
    const ownsAction = captureWorkspaceAction();
    const copy = columns.focused();
    const current = copy.view.lastSearch;
    const scopePath = current?.filters.libraryId === item.libraryId
      && typeof current.filters.pathPrefix === "string" ? current.filters.pathPrefix : undefined;
    let options: SearchOptions;
    try {
      const state = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady();
      if (!ownsAction()) return;
      const filters = workspaceFilters(state, { libraryId: item.libraryId, ...(scopePath ? { pathPrefix: scopePath } : {}) });
      if (Array.isArray(filters.libraryIds) && !filters.libraryIds.includes(item.libraryId)) {
        setSearchError("该素材不在当前工作区内");
        return;
      }
      options = canonicalSearchOptions({ query: "", mode: "audio", sort: "similarity-desc", filters, referenceId: item.id, retrievalPolicy: { version: 1, mode: "auto" } });
    } catch (reason) { if (ownsAction()) setSearchError(String(reason)); return; }
    const originSeed = JSON.stringify([item.libraryId, scopePath, item.id]);
    const requestedKey = searchKey(options, null);
    const cached = columns.getSnapshot().columns.find((column) => {
      const executed = column.view.lastSearch;
      return column.kind === "similar" && column.originSeed === originSeed && executed && isScopedSimilaritySort(executed.sort)
        && !column.view.pageRecovery && searchKey({ ...executed, sort: options.sort }, null) === requestedKey;
    });
    if (cached) { focusSearchTab(cached.id); return; }
    rememberNodeView();
    progressive.clear();
    setTabPresentation("tabs");
    const view: ReturnType<typeof createResultView> = { ...createResultView(), mode: options.mode, sort: options.sort, libraryFilter: item.libraryId, searchReferenceId: item.id,
      similarityReference: item, extraFilters: scopePath ? { pathPrefix: scopePath } : {}, retrievalDraft: retrievalDraftFromPolicy(options.retrievalPolicy) };
    const opened = columns.open({ name: `相似 · ${item.fileName}`, kind: "similar", originSeed, view, separate: true });
    switchTabPlayer(opened);
    queueColumnAction(opened, { type: "search", options });
  };
  const reorderSimilarity = (handle: ResultColumnHandle) => {
    const view = columns.get(handle)?.view;
    const current = view?.lastSearch;
    if (!current || !isScopedSimilaritySort(current.sort) || view?.isSearching) return;
    const sort = current.sort === "similarity-desc" ? "similarity-asc" : "similarity-desc";
    columns.setView(handle, (view) => ({ ...view, sort }));
    queueColumnAction(handle, { type: "search", options: { ...current, sort } });
  };
  useEffect(() => {
    const pending = pendingColumnAction.current;
    if (!pending) return;
    pendingColumnAction.current = null;
    if (!columns.get(pending.handle) || pending.handle.epoch !== focusedColumn.epoch) return;
    if (pending.action.type === "restore") void restoreNode(pending.action.node);
    else if (pending.action.type === "page") void runSearch(pending.action.offset, undefined, undefined, true, false, false, undefined, false, pending.action.append);
    else void runSearch(0, pending.action.options.referenceId, pending.action.options, false, false, true, pending.action.parent, pending.action.progressive);
  }, [columnActionRevision, focusedColumn.epoch]);
  const openNodeColumn = (node: SearchNode, seeded = false, validateSnapshot = false) => {
    if (node.deleting) return;
    rememberNodeView();
    const cached = validateSnapshot ? undefined : columns.getSnapshot().columns.find((column) => column.runtime.activeNode.current === node.id && column.view.searchInfo && !column.view.isSearching && !column.view.pageRecovery);
    const view = cached ? { ...cached.view, nodeId: node.id } : createResultView();
    const { libraryId, ucs, favorite, ...extra } = node.options.filters;
    Object.assign(view, { query: node.options.query, mode: node.options.mode, sort: node.options.sort, searchReferenceId: node.options.referenceId, externalReference: node.options.externalReference, libraryFilter: String(libraryId || ""), ucsFilter: String(ucs || ""), favoritesOnly: Boolean(favorite), extraFilters: extra, retrievalDraft: retrievalDraftFromPolicy(node.options.retrievalPolicy), personalizationMode: node.options.personalizationMode ?? "neutral", withinResults: Boolean(node.parentId) });
    const kind = node.options.externalReference ? "audio" : node.options.referenceId ? "similar" : "search";
    const originSeed = seeded ? node.options.externalReference?.fileName ?? (node.options.referenceId ? String(node.options.referenceId) : undefined) : undefined;
    const locked = isScopedSimilaritySort(node.options.sort);
    const opened = columns.open({ name: node.title || node.options.query || "全部素材", kind, originSeed, view, separate: locked });
    if (locked) { setTabPresentation("tabs"); switchTabPlayer(opened); }
    if (!cached) queueColumnAction(opened, { type: "restore", node });
    else {
      opened.runtime.activeNode.current = node.id;
      treeController.current?.update(node.id, { active: true });
    }
  };
  const activateTreeNode = (node: SearchNode) => {
    if (node.deleting || !apiLifetime.token) return;
    if (node.options.mode === "audio") { openNodeColumn(node, true); return; }
    scrollPersistence.flush();
    const cached = node.durable ? [columns.focused(), ...columns.getSnapshot().columns].find((column) => column.runtime.activeNode.current === node.id && column.view.searchInfo && !column.view.isSearching && !column.view.pageRecovery) : undefined;
    if (!cached) { void restoreNode(node); return; }
    rememberNodeView();
    const sequence = beginSearch();
    provisionalBrowse.current = null;
    activeNode.current = node.id;
    applySearchOptions(node.options);
    setWithinResults(Boolean(node.parentId)); setSearchError(null); setIsSearching(false);
    setResults([...cached.view.results]); setSearchInfo(cached.view.searchInfo); setLastSearch(cached.view.lastSearch);
    setPageOffset(cached.view.pageOffset); setSelected(cached.view.selected); setChecked(new Set()); setResultScrollTop(cached.view.scrollTop);
    treeController.current?.update(node.id, { active: true, ...resultHistoryPosition(cached.view, cached.view.scrollTop) });
    requestAnimationFrame(() => { if (sequence === searchSequence.current && resultTable.current) resultTable.current.scrollTop = cached.view.scrollTop; });
  };
  const updateVisibleMetadata = (detail: AudioFileRecord) => {
    const merge = (item: AudioFileRecord) => item.id === detail.id ? { ...item, ...detail, score: item.score, semanticScore: item.semanticScore, keywordScore: item.keywordScore } : item;
    for (const column of columns.getSnapshot().columns) columns.setView(column, (view) => ({ ...view, selected: view.selected ? merge(view.selected) : null, results: view.results.map(merge) }));
  };
  const openSimilarityColumn = async (item: AudioFileRecord) => {
    if (!apiLifetime.token) return;
    const ownsApi = captureApiLifetime();
    const ownsAction = captureWorkspaceAction();
    let options: SearchOptions;
    try {
      const state = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady();
      if (!ownsAction()) return;
      options = canonicalSearchOptions({ ...currentDraft, filters: withinResults ? currentDraft.filters : workspaceFilters(state, currentDraft.filters), query: "", mode: "audio", referenceId: item.id, externalReference: undefined, ...draftRetrievalOptions("audio", true) });
    }
    catch (reason) { if (ownsApi()) setSearchError(String(reason)); return; }
    materializeProvisionalBrowse();
    const parent = withinResults ? nodesRef.current.find((node) => node.id === activeNode.current) : undefined;
    if (withinResults && !parent) { setSearchError("结果内搜索需要有效快照，不能扩大搜索范围"); return; }
    rememberNodeView();
    const { libraryId, ucs, favorite, ...extra } = options.filters;
    const view = { ...focusedColumn.view, libraryFilter: String(libraryId || ""), ucsFilter: String(ucs || ""), favoritesOnly: Boolean(favorite), extraFilters: extra, results: [], selected: null, checked: new Set<number>(), searchInfo: null, lastSearch: null, query: "", mode: "audio", searchReferenceId: item.id, externalReference: undefined, pageOffset: 0, scrollTop: 0, nodeId: null, error: null, pageRecovery: null };
    const opened = columns.open({ name: `相似 · ${item.fileName}`, kind: "similar", originSeed: String(item.id), view });
    opened.runtime.activeNode.current = null;
    queueColumnAction(opened, { type: "search", options, parent });
  };
  const activateExternalReference = async (reference: ExternalReference) => {
    if (!apiLifetime.token) return;
    const ownsApi = captureApiLifetime();
    const ownsAction = captureWorkspaceAction();
    let options: SearchOptions;
    try {
      const state = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady();
      if (!ownsAction()) return;
      options = { query: "", mode: "audio", sort: scopedSimilarity ? "relevance" : sort, filters: withinResults ? currentDraft.filters : workspaceFilters(state, currentDraft.filters), externalReference: reference, ...draftRetrievalOptions("audio", true),
      ...(personalizationMode !== "neutral" ? { personalizationMode } : {}) }; }
    catch (reason) { if (ownsApi()) setError(String(reason)); return; }
    materializeProvisionalBrowse();
    const parent = withinResults ? nodesRef.current.find((node) => node.id === activeNode.current) : undefined;
    if (withinResults && !parent) { setSearchError("结果内搜索需要有效快照，不能扩大搜索范围"); return; }
    rememberNodeView();
    const { libraryId, ucs, favorite, ...extra } = options.filters;
    const view = { ...focusedColumn.view, libraryFilter: String(libraryId || ""), ucsFilter: String(ucs || ""), favoritesOnly: Boolean(favorite), extraFilters: extra, results: [], selected: null, checked: new Set<number>(), searchInfo: null, lastSearch: null, query: "", mode: "audio", sort: options.sort, searchReferenceId: undefined, similarityReference: undefined, externalReference: reference, pageOffset: 0, scrollTop: 0, nodeId: null, error: null, pageRecovery: null };
    const opened = columns.open({ name: `参考 · ${reference.fileName}`, kind: "audio", originSeed: reference.fileName, view, separate: tabPresentation !== "legacy" });
    if (tabPresentation !== "legacy") switchTabPlayer(opened);
    opened.runtime.activeNode.current = null;
    queueColumnAction(opened, { type: "search", options, parent });
  };
  const homeColumn = async () => {
    if (!apiLifetime.token) return;
    const ownsApi = captureApiLifetime();
    const ownsAction = captureWorkspaceAction();
    let workspaceState: LibraryScopeState;
    try { workspaceState = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady(); }
    catch (reason) { if (ownsApi()) setSearchError(String(reason)); return; }
    if (!ownsAction()) return;
    const options: SearchOptions = { query: "", mode: "keyword", sort: "name", filters: workspaceFilters(workspaceState) };
    rememberNodeView();
    if (scopedSimilarity || focusedColumn.kind === "package") {
      progressive.clear();
      const originSeed = searchKey(options, null);
      const cached = columns.getSnapshot().columns.find((column) => column.kind === "browse" && column.originSeed === originSeed &&
        column.view.lastSearch && !column.view.pageRecovery && searchKey(column.view.lastSearch, null) === originSeed);
      if (cached) { focusSearchTab(cached.id); return; }
      const opened = columns.open({ name: "全部素材", kind: "browse", originSeed, separate: true,
        view: { ...createResultView(), mode: options.mode, sort: options.sort, extraFilters: options.filters } });
      switchTabPlayer(opened);
      queueColumnAction(opened, { type: "search", options });
      return;
    }
    const sequence = beginSearch();
    activeNode.current = null;
    provisionalBrowse.current = null;
    columns.setView(columnHandle, () => ({ ...createResultView(), mode: "keyword", sort: "name", isSearching: true }));
    try {
      let response: SearchResponse;
      if (api.request) {
        const operation = ownedRequest<SearchResponse>(api, "search", { ...options, limit: 200, offset: 0 }, "search", runtime.requestOwner);
        searchOperation.current = operation;
        response = await operation;
      } else {
        const rows = await api.searchAudio("", 200);
        response = { results: rows, total: rows.length, hasMore: false, elapsedMs: 0, warning: null, totalIsExact: true };
      }
      if (sequence !== searchSequence.current) return;
      setResults(response.results); setSearchInfo(response); setLastSearch(options);
      provisionalBrowse.current = { response, options, sequence };
    } catch (reason) { if (sequence === searchSequence.current && !isRequestCancelled(reason)) setSearchError(String(reason)); }
    finally { if (sequence === searchSequence.current) { searchOperation.current = null; setIsSearching(false); } }
  };
  const addSelectionToPlaylist = async () => {
    const playlist = organization.collections.find((item) => item.id === playlistTarget);
    if (!playlist || !api.request) return;
    setBusy(true); setError(null);
    try {
      await api.request<Collection>("edit_playlist", { collection_id: playlist.id, expected_revision: playlist.revision, add_ids: checked.size ? [...checked] : selected ? [selected.id] : [] });
      await loadOrganization(); setNotice(`已加入播放列表“${playlist.name}”，未复制源音频`);
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  };

  const importLibrary = async (libraryId: string) => {
    const ownsApi = captureApiLifetime();
    if (!ownsApi() || !supportsSoundSeekerImport || !api.request || !soundSeekerStatus?.indexRoot) return;
    setBusy(true);
    setError(null);
    try {
      const value = await api.request<ImportIndexResponse>("import_index", {
        source: `${soundSeekerStatus.indexRoot}\\libraries\\${libraryId}`, source_models: "D:\\soundseeker\\models",
      });
      if (!ownsApi()) return;
      setNotice(value.reused ? `已是最新，无需重复导入 · ${value.files.toLocaleString()} 条素材、${value.vectors.toLocaleString()} 条向量` : `已导入 ${value.files.toLocaleString()} 条素材、${value.vectors.toLocaleString()} 条向量`);
      await refreshOwnedStatus();
      if (!ownsApi()) return;
      await runSearch(0, undefined, undefined, false, false, true);
    } catch (reason) { if (ownsApi()) setError(String(reason)); }
    finally { if (ownsApi()) setBusy(false); }
  };

  const exportSelection = async () => {
    if (!api.request || !api.chooseExport) return;
    setBusy(true);
    try {
      const destination = await api.chooseExport();
      if (!destination) return;
      const value = await api.request<{ count: number }>("export", { file_ids: checked.size ? [...checked] : selected ? [selected.id] : [], destination });
      setNotice(`已导出 ${value.count} 个文件；重名文件自动编号`);
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  };

  const transferSelection = async (fileIds: number[], clipboard: boolean) => {
    if (!api.transferFiles || !fileIds.length || transferPending.current) return;
    transferPending.current = true;
    if (clipboard) setBusy(true);
    setError(null);
    try {
      const operation = api.transferFiles(fileIds, clipboard);
      cancelTransfer.current = operation.cancelBeforeStart;
      const result = await operation;
      cancelTransfer.current = undefined;
      transferPending.current = false;
      if (clipboard) setBusy(false);
      setNotice(transferOutcomeMessage(result));
      const action = acceptedTransferAction(result, clipboard);
      if (action && api.request) void Promise.resolve().then(() => api.request!("record_interaction", { file_ids: fileIds, action }))
        .then(() => loadOrganization()).catch((reason) => setError(`传输已确认，但最近使用记录未更新：${String(reason)}`));
    } catch (reason) { setError(String(reason)); }
    finally { cancelTransfer.current = undefined; transferPending.current = false; if (clipboard) setBusy(false); }
  };
  const copySelection = () => transferSelection(checked.size ? [...checked] : selected ? [selected.id] : [], true);

  const refreshSoundSeekerStatus = useCallback(async () => {
    const ownsApi = captureApiLifetime();
    if (!ownsApi() || !supportsSoundSeekerImport) return;
    setIsRefreshingSoundSeeker(true);
    setSoundSeekerError(null);
    try {
      const status = await api.inspectSoundSeekerIndex();
      if (ownsApi()) setSoundSeekerStatus(status);
    } catch (reason) {
      if (ownsApi()) setSoundSeekerError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      if (ownsApi()) setIsRefreshingSoundSeeker(false);
    }
  }, [api, captureApiLifetime, supportsSoundSeekerImport]);

  useEffect(() => {
    if (libraryManagementOpen && importManagementOpen) void refreshSoundSeekerStatus();
  }, [refreshSoundSeekerStatus, libraryManagementOpen, importManagementOpen]);

  useEffect(() => {
    let active = true;
    const ownsApi = captureApiLifetime();
    const sequence = searchSequence.current;
    const edits = userRevision.current;
    let operation: OwnedRequest<SearchResponse> | null = null;
    let initialBrowsePending = true;
    let previewPending = true;
    requestStartupPreview(api, workspaces.ensureReady(), () => previewPending && active && ownsApi() && sequence === searchSequence.current && !activeNode.current, setResults);
    const browseInitialLibraries = async (items: LibraryRecord[]) => {
      if (!active || !ownsApi() || !initialBrowsePending || !items.length) return;
      initialBrowsePending = false;
      if (sequence !== searchSequence.current || activeNode.current) return;
      const reservation = treeController.current?.reserve();
      if (!reservation) return;
      setIsSearching(true);
      setSearchError(null);
      try {
        const workspaceState = await workspaces.ensureReady();
        if (!active || !ownsApi() || sequence !== searchSequence.current || activeNode.current) return;
        if (edits === userRevision.current && treeStateRef.current.loadedActiveId && nodesRef.current.some((node) => node.id === treeStateRef.current.loadedActiveId && matchesWorkspace(workspaceState, node.options))) return;
        const options: SearchOptions = { query: "", mode: "hybrid", filters: workspaceFilters(workspaceState), sort: "relevance" };
        if (api.request) {
          operation = ownedRequest<SearchResponse>(api, "search", { query: "", ...(options.filters.libraryIds !== undefined ? { filters: options.filters } : {}) }, "search", runtime.requestOwner);
          searchOperation.current = operation;
        }
        const response = operation ? await operation : null;
        previewPending = false;
        if (!active || !ownsApi() || sequence !== searchSequence.current || activeNode.current) return;
        const initialResults = response?.results || await api.searchAudio("", 200);
        if (active && ownsApi() && sequence === searchSequence.current && !activeNode.current) {
          setResults(initialResults);
          setSearchInfo(response);
          setLastSearch(options);
          if (edits === userRevision.current && options.filters.libraryIds !== undefined) setExtraFilters(options.filters);
          if (response) {
            reservation.consume();
            provisionalBrowse.current = { response, options, sequence };
            if (treeStateRef.current.status !== "loading") materializeProvisionalBrowse();
          }
        }
      } catch (reason: unknown) {
        initialBrowsePending = true;
        if (active && ownsApi() && sequence === searchSequence.current && !isRequestCancelled(reason)) setSearchError(reason instanceof Error ? reason.message : String(reason));
      } finally {
        previewPending = false;
        reservation.release();
        if (searchOperation.current === operation) searchOperation.current = null;
        if (active && ownsApi() && sequence === searchSequence.current) setIsSearching(false);
      }
    };
    setJobs([]);
    setIndexRefresh({ state: "waiting", jobIds: [] });
    setIndexStatusError(null);
    setIndexStatusLifetime(apiLifetime);
    const controller = createStatusController(api, ownsApi, {
      libraries: (items) => { setLibraries(items); void browseInitialLibraries(items); },
      jobs: setJobs, health: (value) => {
        setIndexStatusError(null);
        historyHealthRevision.current++;
        setHealth(value); setHistoryStatusLifetime(apiLifetime);
        const settled = value.searchHistory?.pending === 0 && value.searchHistory.failed === 0 && value.searchHistory.diagnostic === null;
        setHistoryRetryError((current) => current?.source === "status" || (current?.source === "retry" && settled) ? null : current);
      }, facets: (value) => { setFacets(value); setCategoryRevision((revision) => revision + 1); setIndexStatusError(null); },
      refresh: setIndexRefresh,
      error: (reason) => { if (api.request) setIndexStatusError(String(reason)); else setError(String(reason)); },
    });
    statusController.current = controller;
    return () => {
      active = false;
      controller.dispose();
      if (statusController.current === controller) statusController.current = null;
    };
  }, [api, apiLifetime, captureApiLifetime]);

  const indexedFileCount = useMemo(
    () =>
      libraries.reduce((total, library) => total + library.fileCount, 0),
    [libraries, scanSummary],
  );

  const handleAddLibrary = async () => {
    const ownsApi = captureApiLifetime();
    if (!ownsApi()) return;
    setError(null);
    setIsScanning(true);
    try {
      const workspaceId = (await workspaces.ensureReady()).activeId;
      if (!ownsApi()) return;
      const root = await api.chooseLibrary();
      if (!ownsApi() || !root) return;
      if (api.request) {
        const started = await api.request<{ libraryId?: string }>("start_scan", { root });
        if (!ownsApi()) return;
        setNotice("后台索引任务已启动，元数据先入库，CLAP 与 UCS 随后生成");
        if (workspaceId) {
          try {
            if (!started?.libraryId) throw new Error("扫描已启动，但未返回可加入工作区的库标识");
            const state = await workspaces.ensureReady();
            if (!ownsApi()) return;
            const group = state.workspaces.find((entry) => entry.id === workspaceId);
            if (!group) throw new Error("原工作区已删除，请在库与索引里重新分组");
            if (!group.libraryIds.includes(started.libraryId)) await workspaces.save({ id: group.id, name: group.name, library_ids: [...group.libraryIds, started.libraryId] });
            if (!ownsApi()) return;
            setNotice(`后台索引任务已启动 · 新库已加入工作区「${group.name}」；信息和向量完成后即可检索`);
          } catch (reason) { if (ownsApi()) setError(`索引任务已启动，但工作区分组未完成：${String(reason)}`); }
        }
        await refreshOwnedStatus().catch(() => {});
        return;
      }
      const summary = await api.scanLibrary(root);
      if (!ownsApi()) return;
      setScanSummary(summary);
      setLibraries((current) => {
        const next: LibraryRecord = {
          id: summary.libraryId,
          name: summary.libraryName,
          rootPath: summary.rootPath,
          status: "ready",
          fileCount: summary.indexedFiles,
          failedCount: summary.failedFiles,
        };
        return [...current.filter((library) => library.id !== next.id), next];
      });
      const nextResults = await api.searchAudio(query.trim(), 200);
      if (!ownsApi()) return;
      setResults(nextResults);
      setSelected(null);
    } catch (reason) {
      if (ownsApi()) setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      if (ownsApi()) setIsScanning(false);
    }
  };

  const runIndexAction = async (method: "start_scan" | "control_job", params: Record<string, unknown>) => {
    const ownsApi = captureApiLifetime();
    const controller = statusController.current;
    if (!ownsApi() || !api.request || !controller) return;
    await api.request(method, params);
    if (ownsApi() && statusController.current === controller) await controller.refresh();
  };

  const handleSearch = async (event: FormEvent) => {
    event.preventDefault();
    const ownsApi = captureApiLifetime();
    if (!ownsApi()) return;
    beginSearch();
    setIsSearching(false);
    const ownsAction = captureWorkspaceAction();
    const rootMode = mode === "audio" ? "hybrid" : mode;
    let options: SearchOptions;
    try {
      const workspaceState = workspaces.ready && !workspaces.pending ? workspaces.state : await workspaces.ensureReady();
      if (!ownsAction()) return;
      options = canonicalSearchOptions({ query: query.trim(), mode: rootMode, filters: workspaceFilters(workspaceState), sort: "relevance", ...draftRetrievalOptions(rootMode, Boolean(query.trim())), ...(personalizationMode !== "neutral" ? { personalizationMode } : {}) });
    } catch (reason) { if (ownsApi()) setSearchError(String(reason)); return; }
    applySearchOptions(options, true);
    setWithinResults(false);
    setRefinementText("");
    await runSearch(0, undefined, options, false, false, true, undefined, true);
  };

  const libraryNames = useMemo(() => new Map(libraries.map((library) => [library.id, library.name])), [libraries]);
  const showWorkspaceResult = async (state: LibraryScopeState) => {
    const options: SearchOptions = { query: "", mode: "keyword", sort: "name", filters: workspaceFilters(state) };
    applySearchOptions(options, true);
    setWithinResults(false); setRefinementText("");
    await runSearch(0, undefined, options, false, false, true);
  };
  const changeWorkspace = async (id: string | null) => {
    const ownsApi = captureApiLifetime();
    if (!ownsApi() || workspaces.pending) return workspaces.state;
    const sequence = beginSearch();
    const edits = userRevision.current;
    setIsSearching(false);
    const state = await workspaces.select(id);
    if (ownsApi() && sequence === searchSequence.current && edits === userRevision.current) await showWorkspaceResult(state);
    return state;
  };
  const saveWorkspace = async (input: Parameters<typeof workspaces.save>[0]) => {
    const ownsApi = captureApiLifetime();
    const sequence = searchSequence.current;
    const edits = userRevision.current;
    const state = await workspaces.save(input);
    if (ownsApi() && sequence === searchSequence.current && edits === userRevision.current && input.id === state.activeId) await showWorkspaceResult(state);
    return state;
  };
  const deleteWorkspace = async (id: string) => {
    const ownsApi = captureApiLifetime();
    const sequence = searchSequence.current;
    const edits = userRevision.current;
    const active = workspaces.state.activeId === id;
    const state = await workspaces.remove(id);
    if (ownsApi() && sequence === searchSequence.current && edits === userRevision.current && active) await showWorkspaceResult(state);
    return state;
  };
  const retryWorkspaces = async () => {
    const state = await workspaces.retry();
    await refreshOwnedStatus();
    return state;
  };
  const refineCategory = (category: string) => {
    if (!apiLifetime.token || isSearching || !lastSearch) return;
    materializeProvisionalBrowse();
    const parent = nodesRef.current.find((node) => node.id === activeNode.current) ?? (searchInfo?.sessionId ? { id: searchInfo.sessionId, sessionId: searchInfo.sessionId } : undefined);
    if (!parent) { setSearchError("结果分类需要有效快照，不能扩大搜索范围"); return; }
    const options: SearchOptions = { query: "", mode: "keyword", sort: "relevance", filters: { ...lastSearch.filters, ucsCategory: category } };
    applySearchOptions(options, true);
    void runSearch(0, undefined, options, false, false, true, parent);
  };
  useEffect(() => { setRefinementText(""); }, [columnHandle.epoch, api]);
  const refineCurrentResults = () => {
    if (!apiLifetime.token || isSearching || !refinementText.trim()) return;
    materializeProvisionalBrowse();
    const parent = nodesRef.current.find((node) => node.id === activeNode.current) ?? (searchInfo?.sessionId ? { id: searchInfo.sessionId, sessionId: searchInfo.sessionId } : undefined);
    if (!parent) { setSearchError("结果内搜索需要有效快照，不能扩大搜索范围"); return; }
    try {
      const searchMode = mode === "audio" ? "hybrid" : mode;
      const options = canonicalSearchOptions({ ...currentDraft, query: refinementText.trim(), mode: searchMode, referenceId: undefined, externalReference: undefined, ...draftRetrievalOptions(searchMode, true) });
      void runSearch(0, undefined, options, false, false, true, parent);
    } catch (reason) { setSearchError(String(reason)); }
  };
  const removeAppliedFilter = (key: string) => {
    if (!lastSearch || isSearching) return;
    const filters = { ...lastSearch.filters };
    delete filters[key];
    if (key === "libraryId") delete filters.pathPrefix;
    const node = nodesRef.current.find((entry) => entry.id === activeNode.current);
    const parent = node?.parentId ? nodesRef.current.find((entry) => entry.id === node.parentId) : undefined;
    if ((node?.parentId || searchInfo?.withinResults) && !parent) { setSearchError("父结果快照不可用；不能通过清除筛选扩大范围，请重新搜索"); return; }
    const options = { ...lastSearch, filters };
    applySearchOptions(options, true);
    void runSearch(0, options.referenceId, options, false, false, true, parent);
  };
  const indexPanelProps = {
    actions: indexActions,
    owner: apiLifetime,
    jobs: indexStatusLifetime === apiLifetime ? jobs : [],
    libraries: indexStatusLifetime === apiLifetime ? libraries : [],
    refresh: indexStatusLifetime === apiLifetime ? indexRefresh : undefined,
    statusError: indexStatusLifetime === apiLifetime ? indexStatusError : null,
    onControl: (jobId: string, action: "pause" | "resume" | "cancel") => runIndexAction("control_job", { job_id: jobId, action }),
    onRemove: async (library: LibraryRecord) => {
      const ownsApi = captureApiLifetime();
      if (!ownsApi() || !api.request) throw new Error("后台不可用，请刷新后重试");
      const result = await api.request<{ removed: boolean; cleanupWarnings: string[] }>("remove_library", { library_id: library.id });
      if (!ownsApi()) return;
      if (!result.removed) throw new Error("音效库尚未移除");
      for (const column of columns.getSnapshot().columns) {
        cancelColumnRequests(column.runtime);
        column.runtime.activeNode.current = null;
        column.runtime.restoringNode.current = null;
        column.runtime.provisionalBrowse.current = null;
        columns.setView(column, () => createResultView());
      }
      setPlayerSelection(null);
      beginSearch(); setIsSearching(false);
      const ownsRefresh = captureWorkspaceAction();
      try {
        const state = await workspaces.retry();
        if (!ownsApi()) return;
        await refreshOwnedStatus();
        await loadOrganization();
        if (!ownsApi()) return;
        if (ownsRefresh() && isFocusedColumn() && JSON.stringify(latestWorkspaceState.current) === JSON.stringify(state)) await showWorkspaceResult(state);
        if (result.cleanupWarnings.length) setError(result.cleanupWarnings.join("；"));
      } catch (reason) { if (ownsApi()) setError(`音效库已移除，但界面刷新失败，请刷新状态：${String(reason)}`); }
    },
    onScan: (library: LibraryRecord) => runIndexAction("start_scan", { root: library.rootPath }),
    onRefresh: refreshOwnedStatus,
  };

  const pageRecoveryNode = treeState.nodes.find((node) => node.id === pageRecovery?.nodeId && !node.deleting);
  const recoveryRootOptions = pageRecovery?.kind === "page" && pageRecovery.nodeId === null && searchInfo?.withinResults === false ? lastSearch : null;
  const expandResultLimit = (handle: ResultColumnHandle) => {
    const column = columns.get(handle);
    const options = column?.view.lastSearch;
    if (!column || !options || options.retrievalPolicy?.mode !== "focused" || column.view.isSearching) return;
    const node = nodesRef.current.find((entry) => entry.id === column.runtime.activeNode.current);
    const parent = node?.parentId ? nodesRef.current.find((entry) => entry.id === node.parentId && !entry.deleting) : undefined;
    if ((node?.parentId || column.view.searchInfo?.withinResults) && !parent) {
      focusColumn(handle);
      columnField(columns, handle, "error")[1]("父结果快照不可用，未扩大搜索范围。");
      return;
    }
    queueColumnAction(handle, { type: "search", options: { ...options, retrievalPolicy: { version: 1, mode: "auto" } }, parent });
  };
  const paneBridge = useRef({ focus: focusColumn, focusPane: focusWorkbenchPane, close: closeColumn, page: queueColumnAction, expandLimit: expandResultLimit, transfer: transferSelection, selectPlayer, scroll: scrollPersistence, reorderSimilarity });
  paneBridge.current = { focus: focusColumn, focusPane: focusWorkbenchPane, close: closeColumn, page: queueColumnAction, expandLimit: expandResultLimit, transfer: transferSelection, selectPlayer, scroll: scrollPersistence, reorderSimilarity };
  const paneCallbacks = useRef(new WeakMap<object, Pick<ComponentProps<typeof ResultPane>, "onFocus" | "onConfigure" | "onClose" | "onSelect" | "onCheck" | "onPage" | "onLoadMore" | "onExpandLimit" | "onScroll" | "onTransfer" | "onReorderSimilarity">>());
  const callbacksFor = (column: typeof focusedColumn) => {
    let callbacks = paneCallbacks.current.get(column.epoch);
    if (!callbacks) {
      callbacks = {
        onFocus: () => paneBridge.current.focusPane(column),
        onConfigure: (patch) => { paneBridge.current.scroll.flush(); columns.configure(column, patch); },
        onClose: () => paneBridge.current.close(column),
        onSelect: (item) => { if (!columns.get(column)) return; paneBridge.current.focus(column); columnField(columns, column, "selected")[1](item); paneBridge.current.selectPlayer(column, item, true); },
        onCheck: (id, range) => { if (!columns.get(column)) return; paneBridge.current.focusPane(column); columnField(columns, column, "checked")[1]((current) => { const next = new Set(current); if (range) range.forEach((entry) => next.add(entry)); else if (next.has(id)) next.delete(id); else next.add(id); return next; }); },
        onPage: (offset) => paneBridge.current.page(column, { type: "page", offset }),
        onLoadMore: (offset) => paneBridge.current.page(column, { type: "page", offset, append: true }),
        onExpandLimit: () => paneBridge.current.expandLimit(column),
        onReorderSimilarity: () => paneBridge.current.reorderSimilarity(column),
        onScroll: (scrollTop) => paneBridge.current.scroll.schedule(column, scrollTop),
        onTransfer: (ids) => { if (columns.get(column)) void paneBridge.current.transfer(ids, false); },
      };
      paneCallbacks.current.set(column.epoch, callbacks);
    }
    return callbacks;
  };
  const breadcrumbNodes: SearchNode[] = [];
  let breadcrumbId = activeNode.current;
  const breadcrumbVisited = new Set<string>();
  while (breadcrumbId && !breadcrumbVisited.has(breadcrumbId)) {
    breadcrumbVisited.add(breadcrumbId);
    const node = treeState.nodes.find((entry) => entry.id === breadcrumbId);
    if (!node) break;
    breadcrumbNodes.unshift(node);
    breadcrumbId = node.parentId;
  }
  const playerFolders = playerFile ? sourceBreadcrumb(playerFile, libraries.find((library) => library.id === playerFile.libraryId)) : [];
  const showArtwork = Boolean(api.request && !progressive.preview && !layout.rightHidden && !studioOpen && !organizerOpen && !libraryManagementOpen && !batchOpen);
  const chooseTextMode = (value: "hybrid" | "keyword" | "semantic") => {
    draftState.current = { ...draftState.current, options: { ...draftState.current.options, mode: value, referenceId: undefined, externalReference: undefined } };
    setMode(value);
    setSearchReferenceId(undefined);
    setExternalReference(undefined);
  };

  return (
    <div className={`app-frame workbench-frame${api.request ? " index-progress-layout" : ""}${studioOpen ? " workbench-frame--studio" : ""}`} onChangeCapture={() => { userRevision.current++; }} onClickCapture={(event) => { const target = event.target as HTMLElement; if (target.closest(".search-panel, .search-tabs, .source-breadcrumb, .refinement-panel, .search-workflow, .resource-column, .result-table") && !target.closest('.search-history__heading, .history-menu-trigger')) userRevision.current++; }}>
      <header className="workbench-topbar" aria-label="应用工具栏">
        <strong className="workbench-brand">SFX Desk <small>PERSONAL</small></strong>

        <nav className="primary-navigation" aria-label="功能导航">
          <button className={`nav-item ${!studioOpen && !organizerOpen && !libraryManagementOpen && !batchOpen ? "nav-item--active" : ""}`} aria-current={!studioOpen && !organizerOpen && !libraryManagementOpen && !batchOpen ? "page" : undefined} onClick={showWorkbench}>
            <span aria-hidden="true">⌕</span>
            搜索工作台
          </button>
          {api.request ? <button className={`nav-item ${studioOpen ? "nav-item--active" : ""}`} aria-current={studioOpen ? "page" : undefined} onClick={openStudio}><span aria-hidden="true">≋</span>效果与分层</button> : null}
          {api.request ? <button className={`nav-item ${organizerOpen ? "nav-item--active" : ""}`} aria-current={organizerOpen ? "page" : undefined} onClick={() => { showWorkbench(); setOrganizerMounted(true); setOrganizerOpen(true); void loadOrganization().catch((reason) => setError(String(reason))); }}><span aria-hidden="true">▤</span>素材管理</button> : null}
          <button type="button" className={libraryManagementOpen ? "nav-item nav-item--active" : "nav-item"} aria-current={libraryManagementOpen ? "page" : undefined} onClick={showIndexes}>库与索引</button>
          {api.request ? <button type="button" className={batchOpen ? "nav-item nav-item--active" : "nav-item"} aria-current={batchOpen ? "page" : undefined} onClick={() => { showWorkbench(); setBatchOpen(true); }}>批量搜索</button> : null}
        </nav>

        <HistoryPersistenceStatus summary={historySummary} retrying={historyRetrying} retryError={historyRetryError?.message ?? null} onRetry={api.request ? () => { void retrySearchHistory(); } : undefined} />
        <div className="workbench-topbar__actions">
          {api.openQuickSearch ? <button type="button" className="quiet-button" aria-label="打开快捷搜索浮窗" title="快捷搜索浮窗" onClick={() => { void api.openQuickSearch!().catch((reason) => { showWorkbench(); setError(String(reason)); }); }}>⌕</button> : null}
          {api.request ? <label className="workspace-selector"><span>工作区</span><select aria-label="搜索工作区" value={workspaces.state.activeId ?? ""} disabled={!workspaces.ready || workspaces.pending} onChange={(event) => { void changeWorkspace(event.target.value || null).catch((reason) => setError(String(reason))); }}><option value="">全部素材库</option>{workspaces.state.workspaces.map((group) => <option value={group.id} key={group.id}>{group.name} · {group.libraryIds.length} 个库</option>)}</select><button type="button" className="quiet-button" aria-label="管理工作区" onClick={() => { setImportManagementOpen(false); showIndexes(); }}>管理</button></label> : null}
          <ReferencePicker api={api} onActivate={(reference) => { showWorkbench(); activateExternalReference(reference); }} disabled={isSearching} stopSignal={referenceStopSignal} onPreviewPlay={() => { audioRef.current?.pause(); setSourceStopSignal((value) => value + 1); setStudioStopSignal((value) => value + 1); }} />

          <LiquidGlassButton
            size="toolbar"
            glyph="plus"
            aria-label="添加素材库"
            onClick={handleAddLibrary}
            disabled={isScanning}
            title={isScanning ? "正在扫描…" : "添加素材库"}
          />
          <button type="button" className="quiet-button" aria-label={layout.leftHidden ? "显示资源栏" : "隐藏资源栏"} onClick={() => setLayout((value) => ({ ...value, leftHidden: !value.leftHidden }))}>◧</button>
          <button type="button" className="quiet-button" aria-label={layout.rightHidden ? "显示详情" : "隐藏详情"} onClick={() => setLayout((value) => ({ ...value, rightHidden: !value.rightHidden }))}>◨</button>
          <ThemeReveal theme={appearance.theme} onThemeChange={appearance.chooseTheme} />
          {api.updates ? <UpdateSettings client={api.updates} noticeHost={updateNoticeHost} canRestart={!busy && !isScanning && !isSearching && !batchRunning &&
            !indexPanelProps.jobs.some((job) => ["queued", "running", "paused", "stopping", "cancelling"].includes(job.state))}
            beforeRestart={async () => {
              await studioBeforeRestart.current?.();
              audioRef.current?.pause();
              setSourceStopSignal((value) => value + 1);
              setStudioStopSignal((value) => value + 1);
              setReferenceStopSignal((value) => value + 1);
            }} /> : null}
        </div>
      </header>
      <main className="workspace" hidden={studioOpen || organizerOpen || libraryManagementOpen || batchOpen}>
        <form className="search-panel" aria-label="搜索控制" noValidate onSubmit={handleSearch}>
          {workspaces.error ? <p className="error-banner" role="alert">工作区读取失败：{workspaces.error} <button type="button" className="quiet-button" onClick={() => { void retryWorkspaces().catch((reason) => setError(String(reason))); }}>重试工作区</button></p> : null}
          <label className="search-field">
            <span className="search-field__icon" aria-hidden="true">⌕</span>
            <input
              ref={searchField}
              type="search"
              aria-label="搜索音效"
              placeholder="描述声音、输入文件名或 UCS 分类…"
              value={query}
              onChange={(event) => {
                queryRevision.current++;
                const value = event.currentTarget.value;
                if (scopedSimilarity) { newSearchTab(value); return; }
                draftState.current = { ...draftState.current, options: { ...draftState.current.options, query: value, ...((searchReferenceId || externalReference) ? { referenceId: undefined, externalReference: undefined, mode: "hybrid" } : {}) } };
                setQuery(value); if (searchReferenceId || externalReference) { setSearchReferenceId(undefined); setExternalReference(undefined); setMode("hybrid"); }
              }}
            />
            <button className="search-submit" type="submit" disabled={isScanning || (isSearching && !api.scheduledRequest)}>
              {isSearching ? "搜索中" : "搜索"}
            </button>
          </label>
          <div className="mode-switcher" aria-label="搜索模式">
            {api.request ? scopedSimilarity ? null :
              <JellyToggle compact checked={mode !== "keyword"} onChange={(enabled) => chooseTextMode(enabled ? "hybrid" : "keyword")}
                title={mode === "keyword" ? "开启 AI 搜索（混合）" : "关闭 AI 搜索（改用关键词）"} />
              : <span className="mode-button mode-button--active">关键词</span>}
            {searchReferenceId && !scopedSimilarity ? <span className="local-badge" title="修改筛选或排序保留参考；输入新文字或选择文字模式退出相似搜索">参考素材 #{searchReferenceId}</span> : null}
            {externalReference ? <span className="local-badge" title={`准备时的音频快照 · ${externalReference.sha256}`}>外部参考：{externalReference.fileName}</span> : null}
            {scopedSimilarity ? null : <select aria-label="个性化排序" value={personalizationMode} disabled={keywordRefinementDraft} onChange={(event) => setPersonalizationMode(event.target.value as typeof personalizationMode)} title={keywordRefinementDraft ? "结果内关键词筛选不应用个性化；草稿保留，切换模式或退出结果内搜索后可用" : "自研 usage-prior-v1；仅相关度排序生效，不改变召回范围"}><option value="neutral">中性</option><option value="boost">常用浮上</option><option value="demote">冷门浮上</option></select>}
            <button type="button" className="quiet-button" onClick={() => { void homeColumn(); }}>全部</button>
            {api.request ? <button type="button" className="find-similar" disabled={!selected || Boolean(progressive.preview)} onClick={() => { if (selected) void findInLibrary(selected); }}>查找相似</button> : null}
          </div>
          {withinResults && mode === "keyword" ? <details className="keyword-syntax">
            <summary>关键词语法</summary>
            <p role="note" aria-label="结果内关键词语法">空格表示同时满足，or / 逗号表示任选，-wood 排除 wood，双引号匹配短语，metal* 匹配前缀；保留父分数，不匹配文件夹路径。</p>
          </details> : null}
          {searchInfo?.warning ? <p className="warning-banner" role="status">{searchInfo.warning}</p> : null}
          {ownedHealth?.searchWarmup?.state === "running" || ownedHealth?.searchWarmup?.state === "waiting" ? <p className="translation-preview workbench-status" role="status" aria-label="搜索引擎准备状态" title="模型与索引尚未全部准备好，关键词搜索和素材浏览仍可用">语义搜索准备中</p> : null}
          {ownedHealth?.searchWarmup?.state === "partial" ? <p className="warning-banner" role="status" aria-label="搜索引擎准备状态">语义预热未完成；关键词和素材浏览可用。</p> : null}
          {api.request && searchInfo?.refinement ? <KeywordRefinementStatus refinement={searchInfo.refinement} pending={isSearching} /> : null}
          {searchInfo?.retrieval?.reason === "semantic_unavailable" || searchInfo?.retrieval?.reason === "no_semantic_candidates" ? <p className="warning-banner" role="status" title="在库与索引中查看检索说明">语义匹配不可用，当前结果未使用语义分数。</p> : null}
          {!libraryManagementOpen && !batchOpen && !organizerOpen && notice ? <p className="success-banner" role="status">{notice}</p> : null}
          {!libraryManagementOpen && !batchOpen && !organizerOpen && error ? <p className="error-banner" role="alert">{error}</p> : null}
          {!batchOpen && searchError ? <p className="error-banner" role="alert">{searchError}</p> : null}
          {pageRecovery && (pageRecoveryNode || recoveryRootOptions) ? <p className="warning-banner">原搜索暂不可翻页。
            {pageRecoveryNode?.durable ? <button type="button" className="quiet-button" onClick={() => {
              if (pageRecovery.kind === "page") void runSearch(pageRecovery.offset, undefined, undefined, true, false, false, undefined, false, pageRecovery.append);
              else void restoreNode(pageRecoveryNode);
            }}>恢复原搜索范围</button> : null}
            <button type="button" className="quiet-button" onClick={() => {
              if (pageRecoveryNode) rerunNode(pageRecoveryNode);
              else if (recoveryRootOptions) void runSearch(0, recoveryRootOptions.referenceId, recoveryRootOptions, false, false, true);
            }}>按原条件重搜</button>
          </p> : null}
        </form>
        <div className="search-tabs" ref={setTabHost} />

        <div className="content-grid" style={{ gridTemplateColumns: `${panelWidths.left}px ${panelWidths.left ? 6 : 0}px minmax(360px, 1fr) ${panelWidths.right ? 6 : 0}px ${panelWidths.right}px` }}>
          <div className="resource-column" hidden={layout.leftHidden}>
<LibraryNavigator libraries={workspaceLibraries} facets={facets} organization={organization} filters={{ ...extraFilters, libraryId: libraryFilter, ucs: ucsFilter, favorite: favoritesOnly }} tab={layout.tab} onTab={(tab) => setLayout((value) => ({ ...value, tab }))} onFilter={browseResources} request={api.request} categoryLanguage={categoryLanguage} onCategoryLanguage={setCategoryLanguage} navigation={api.request ? <SearchHistoryDrawer state={treeState} activeId={activeNode.current} searching={isSearching} onActivate={activateTreeNode} onRestore={(node) => { if (node.options.mode === "audio") openNodeColumn(node, true, true); else void restoreNode(node); }} onOpenColumn={openNodeColumn} columnCursors={columnState.columns.map((column) => ({ id: column.id, name: column.name, nodeId: column.runtime.activeNode.current, focused: column.id === columnState.focusedId }))} onRefresh={rerunNode} onUpdate={(id, patch) => treeController.current?.update(id, patch)} onRetry={(id) => treeController.current?.retry(id)} onReload={() => { void treeController.current?.load(); }} onDelete={removeNode} onDeleteMany={removeNodes} /> : undefined}>
            <div className="index-card"><span>{`${libraries.length} 个库 · ${indexedFileCount.toLocaleString()} 个素材`}</span></div>
            {workspaceFacetError ? <p role="status" className="error-banner">{workspaceFacetError}<button type="button" className="quiet-button" onClick={() => { void refreshOwnedStatus(); }}>刷新分类</button></p> : null}
          </LibraryNavigator>
          </div>
          <div className="splitter-column splitter-column--left" hidden={layout.leftHidden}><PanelSplitter side="left" width={panelWidths.left} onResize={(width) => setLayout((value) => resizePanel(value, "left", width))} /></div>
          <section className="results-panel" aria-label="搜索结果">
          {progressive.preview ? <ProgressiveSearchPreview progress={progressive.preview} categoryNames={categoryNames} onCancel={() => { beginSearch(); setIsSearching(false); }} /> : null}
          <fieldset disabled={Boolean(progressive.preview)} style={{ display: "contents" }}>
          {api.request && !scopedSimilarity ? <section className="refinement-panel" aria-label="结果筛选">
          <form className="refinement-query" aria-label="结果内搜索控制" onSubmit={(event) => { event.preventDefault(); refineCurrentResults(); }}>
            <label><span>结果内搜索</span><input type="search" aria-label="结果内搜索" placeholder="在当前全部结果中继续描述声音…" value={refinementText} onChange={(event) => setRefinementText(event.target.value)} /></label>
            <button type="submit" className="quiet-button" disabled={isSearching || !refinementText.trim() || !searchInfo?.sessionId && !nodesRef.current.some((node) => node.id === activeNode.current && node.durable)}>搜索当前结果</button>
          </form>
          <div className="filter-toolbar">
            <select aria-label="结果排序" value={sort} onChange={(event) => setSort(event.target.value)}><option value="relevance">相关度优先</option><option value="name">名称 A → Z</option><option value="duration">时长 短 → 长</option><option value="random">随机顺序</option></select>
            <select aria-label="素材库筛选" value={libraryFilter} onChange={(event) => { setLibraryFilter(event.target.value); setExtraFilters((value) => { const next = { ...value }; delete next.pathPrefix; return next; }); }}><option value="">全部素材库</option>{workspaceLibraries.map((library) => <option key={library.id} value={library.id}>{library.name}</option>)}</select>
            <select aria-label="UCS 分类筛选" value={ucsFilter} onChange={(event) => setUcsFilter(event.target.value)}><option value="">全部 UCS 分类</option>{facets.categories.map((category) => <option key={category.catid} value={category.catid}>{category.catid} · {categoryLabel(category.subcategory, category.subcategoryZh, categoryLanguage)} ({category.count})</option>)}</select>
            <label><input type="checkbox" checked={favoritesOnly} onChange={(event) => setFavoritesOnly(event.target.checked)} /> 仅收藏</label>
            <label title="限制在当前完整结果中应用筛选，不只是这一页"><input type="checkbox" aria-label="在当前全部结果内搜索" checked={withinResults} disabled={isSearching || (!searchInfo?.sessionId && !nodesRef.current.some((node) => node.id === activeNode.current && node.durable))} onChange={(event) => setWithinResults(event.target.checked)} /> 仅当前结果</label>
            <div className="filter-toolbar__actions">
              <button type="button" className="quiet-button workbench-advanced-toggle" aria-expanded={advancedFiltersOpen} aria-controls="workbench-advanced-filters" onClick={() => setAdvancedFiltersOpen((open) => !open)}>更多筛选<span aria-hidden="true">{advancedFiltersOpen ? "▴" : "▾"}</span></button>
              <button type="button" className="quiet-button apply-filters" aria-label="应用筛选 / 结果内搜索" title="应用这里的筛选与排序；上方主搜索重新搜索当前工作区的全部素材库" disabled={isScanning || (isSearching && !api.scheduledRequest)} onClick={() => { void runSearch(); }}>应用筛选</button>
            </div>
          </div>
          <section className="organization-search-options workbench-advanced" id="workbench-advanced-filters" aria-label="标签与技术筛选" hidden={!advancedFiltersOpen}>
            <div className="advanced-search-modes" role="group" aria-label="搜索模式" data-audition-controls="">
              <span aria-hidden="true">搜索模式</span>
              {([["hybrid","混合"],["keyword","关键词"],["semantic","CLAP 语义"]] as const).map(([value,label]) =>
                <button key={value} type="button" className="quiet-button" aria-pressed={mode === value} onClick={() => chooseTextMode(value)}>{label}</button>
              )}
            </div>
            <RetrievalPolicyControls draft={retrievalDraft} keywordOnly={mode === "keyword"} browsing={mode !== "audio" && !query.trim() && !searchReferenceId && !externalReference} onChange={editRetrievalDraft} />
            <div className="extra-search-controls">
            <select aria-label="标签筛选" value={String(extraFilters.tag || "")} onChange={(event) => setExtraFilters((filters) => ({ ...filters, tag: event.target.value }))}><option value="">全部标签</option>{organization.tags.map((item) => <option key={item.tag} value={item.tag}>{item.tag} ({item.count})</option>)}</select>
            <select aria-label="播放列表筛选" value={String(extraFilters.playlistId || "")} onChange={(event) => setExtraFilters((filters) => ({ ...filters, playlistId: event.target.value }))}><option value="">全部播放列表</option>{organization.collections.filter((item) => item.kind === "playlist").map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
            <select aria-label="格式筛选" value={String(extraFilters.extension || "")} onChange={(event) => setExtraFilters((filters) => ({ ...filters, extension: event.target.value }))}><option value="">全部格式</option>{["wav", "bwf", "aiff", "flac", "ogg", "mp3", "aac", "m4a", "opus", "wma"].map((extension) => <option key={extension}>{extension}</option>)}</select>
            <select aria-label="声道筛选" value={String(extraFilters.channels || "")} onChange={(event) => setExtraFilters((filters) => ({ ...filters, channels: event.target.value ? Number(event.target.value) : null }))}><option value="">全部声道</option>{[1, 2, 4, 6, 8].map((channels) => <option key={channels} value={channels}>{channels} ch</option>)}</select>
            <label>最短秒数 <input type="number" aria-label="最短时长" min={0} step={.1} value={extraFilters.minDuration == null ? "" : String(extraFilters.minDuration)} onChange={(event) => setExtraFilters((filters) => ({ ...filters, minDuration: event.target.value ? Number(event.target.value) : null }))} /></label>
            <label>最长秒数 <input type="number" aria-label="最长时长" min={0} step={.1} value={extraFilters.maxDuration == null ? "" : String(extraFilters.maxDuration)} onChange={(event) => setExtraFilters((filters) => ({ ...filters, maxDuration: event.target.value ? Number(event.target.value) : null }))} /></label>
          </div></section>


          </section> : null}

            <div className="search-context">
            <SearchScopeBar options={lastSearch ?? (scopedSimilarity ? currentDraft : null)} pending={isSearching} locked={scopedSimilarity} withinResults={Boolean(searchInfo?.withinResults)} scopeTotal={searchInfo?.scopeTotal} resultTotal={searchInfo?.total} libraryNames={libraryNames} categoryNames={categoryNames} onRemove={removeAppliedFilter} onReset={() => { void homeColumn(); }} />
            {lastSearch && workspaces.ready && !matchesWorkspace(workspaces.state, lastSearch) ? <p className="workspace-mismatch">当前显示历史搜索范围；新搜索使用「{workspaces.activeGroup?.name || "全部素材库"}」。</p> : null}
            {searchInfo && !scopedSimilarity ? <ResultCategories api={api} sessionId={searchInfo.sessionId} treeNodeId={nodesRef.current.find((node) => node.id === activeNode.current && node.durable)?.id} total={searchInfo.total} language={categoryLanguage === "en" ? "en" : "zh"} pending={isSearching && !runtime.loadingMore.current} revision={categoryRevision} onCategory={refineCategory} /> : null}
            </div>
            {api.request ? <div className="search-workflow"><nav className="result-breadcrumb" aria-label="当前搜索路径"><button type="button" className="quiet-button" aria-label="返回全部素材" onClick={() => { void homeColumn(); }}>全部素材</button>{breadcrumbNodes.map((node) => <button key={node.id} type="button" className="quiet-button" aria-label={`返回搜索路径 ${node.title || node.options.query}`} aria-current={node.id === activeNode.current ? "page" : undefined} disabled={node.deleting} onClick={() => activateTreeNode(node)}>› {node.title || node.options.query || "全部素材"}</button>)}</nav><div className="selection-toolbar" aria-label="所选素材操作">            <button type="button" className="quiet-button" disabled={busy || (!selected && !checked.size)} onClick={exportSelection}>导出 {checked.size || (selected ? 1 : "")}</button>
            <button type="button" className="quiet-button" disabled={!selected && !checked.size} onClick={() => addToStudio(checked.size ? results.filter((item) => checked.has(item.id)) : selected ? [selected] : [])}>加入分层</button>
            <button type="button" className="quiet-button" disabled={!selected && !checked.size} onClick={() => setLayout((value) => ({ ...value, rightHidden: false }))}>标签与收藏</button>
            {api.transferFiles ? <button type="button" className="quiet-button" disabled={busy || (!selected && !checked.size)} onClick={() => { void copySelection(); }}>复制文件</button> : null}          <div className="extra-search-controls"><select aria-label="加入的播放列表" value={playlistTarget} onChange={(event) => setPlaylistTarget(event.target.value)}><option value="">选择目标播放列表</option>{organization.collections.filter((item) => item.kind === "playlist").map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select><button type="button" className="quiet-button" disabled={!playlistTarget || busy || (!selected && !checked.size)} onClick={() => { void addSelectionToPlaylist(); }}>加入列表</button></div></div><div className="result-columns-controls"><label><input type="checkbox" aria-label="多栏结果" checked={tabPresentation === "legacy" ? columnState.enabled : tabPresentation === "split"} onChange={(event) => setColumnsEnabled(event.target.checked)} />多栏结果</label></div></div> : null}
            <ResultColumnsLayout columns={columnLayoutDescriptors} focusedId={columnState.focusedId} navigationHost={tabHost} tabsOnly={tabPresentation === "tabs"} onNewTab={() => newSearchTab()} onFocus={focusSearchTab} onCloseTab={closeSearchTab} onRenameTab={(id, name) => {
              const column = columns.getSnapshot().columns.find((entry) => entry.id === id);
              if (column) columns.configure(column, { name });
            }} onReorder={columns.reorder} renderColumn={(id) => {
              const column = columnState.columns.find((entry) => entry.id === id)!;
              return <ResultPane key={column.id} api={api} supportsSoundSeekerImport={supportsSoundSeekerImport} categoryNames={categoryNames} name={column.name} focused={column.id === columnState.focusedId} pinned={column.pinned} collapsed={column.collapsed} view={column.view} runtime={column.runtime} hasLibraries={libraries.length > 0} canCheck={Boolean(api.request)} canDrag={Boolean(api.transferFiles) && !progressive.preview} durable={nodesRef.current.some((node) => node.id === column.runtime.activeNode.current && node.durable)} {...callbacksFor(column)} />;
            }} />
          </fieldset>
          </section>

          <div className="splitter-column splitter-column--right" hidden={layout.rightHidden}><PanelSplitter side="right" width={panelWidths.right} onResize={(width) => setLayout((value) => resizePanel(value, "right", width))} /></div>
          <aside className="detail-panel" hidden={layout.rightHidden} aria-label="音效详情">
            <fieldset disabled={Boolean(progressive.preview)} style={{ display: "contents" }}>
            <div className="panel-heading">
              <div>
                <h2>音效详情</h2>
              </div>
            </div>
            {selected && showArtwork ? <PackageCover api={api} file={selected} onOpen={openPackage} /> : null}
            {showArtwork ? <PackageGallery api={api} files={results} onOpen={openPackage} /> : null}
            {selected ? (
              <>
              {api.request ? <div className="detail-actions">
                <button className="quiet-button" onClick={() => { const ownsApi = captureApiLifetime(); void api.request!<AudioFileRecord>("annotate", { file_id: selected.id, favorite: !selected.favorite }).then((value) => { if (ownsApi()) updateVisibleMetadata(value); }).catch((reason) => { if (ownsApi()) setError(String(reason)); }); }}>{selected.favorite ? "取消收藏" : "收藏"}</button>
                <button className="quiet-button" onClick={() => openSimilarityColumn(selected)}>相似音效</button>
                <button className="quiet-button" onClick={() => { void navigator.clipboard.writeText(selected.path).then(() => setNotice("已复制路径")).catch((reason) => setError(String(reason))); }}>复制路径</button>
                <button className="quiet-button" onClick={() => { void api.revealFile?.(selected.id).catch((reason) => setError(String(reason))); }}>打开所在目录</button>
              </div> : null}
              <h3 className="detail-section-title">文件信息</h3>
              <dl className="detail-list">
                <div><dt>文件名</dt><dd>{selected.fileName}</dd></div>
                <div><dt>UCS 分类</dt><dd>{fileCategoryLabel(selected, categoryNames)}<span className="detail-catid">{selected.ucsCatid || "未分配 CatID"}</span></dd></div>

                <div><dt>音频参数</dt><dd>{selected.extension.toUpperCase()} · {selected.durationMs != null ? (selected.durationMs / 1000).toFixed(2) + " s · " : ""}{selected.sampleRate || "—"} Hz · {selected.channels || "—"} ch · {formatBytes(selected.sizeBytes)}</dd></div>
                {selected.ucsConfidence != null ? <div><dt>分类置信度</dt><dd>{(selected.ucsConfidence * 100).toFixed(1)}%</dd></div> : null}
                {selected.semanticScore != null ? <div><dt>CLAP 余弦相似度</dt><dd>{selected.semanticScore.toFixed(4)}</dd></div> : null}
              </dl>
              {selected.description ? <section className="detail-description" aria-label="素材描述"><h3>素材描述</h3><p>{selected.description}</p></section> : null}
              <details className="detail-location"><summary>文件位置</summary><dl className="detail-list"><div><dt>音效库</dt><dd>{libraryNames.get(selected.libraryId) || "未命名素材库"}</dd></div><div><dt>完整路径</dt><dd>{selected.path}</dd></div></dl></details>
              </>
            ) : (
              <div className="detail-placeholder">
                <span>选择一个音效</span>
              </div>
            )}
            {api.request && (checked.size || selected) ? <MetadataEditor api={api} fileId={checked.size ? [...checked][0] : selected!.id} fileIds={checked.size ? [...checked] : [selected!.id]} refreshVersion={organizationVersion} onChanged={refreshAnnotations} /> : null}
            </fieldset>
          </aside>
        </div>
      </main>

      <section className="management-page library-management" aria-label="库与索引工作区" hidden={!libraryManagementOpen}>
        <div className="library-management__heading"><strong>库与索引</strong><button type="button" className="quiet-button" onClick={showWorkbench}>返回搜索</button></div>
        {libraryManagementOpen && notice ? <p className="success-banner" role="status">{notice}</p> : null}
        {libraryManagementOpen && error ? <p className="error-banner" role="alert">{error}</p> : null}
        <p className="library-management__data-root" aria-label="当前数据目录">当前数据目录：{ownedHealth?.dataRoot || "等待本地状态确认"}</p>
        {annPreviewLabel ? <p className="translation-preview" aria-label="近似预览加速索引状态">近似预览加速索引{annPreviewLabel}；此状态不代表完整搜索引擎就绪</p> : null}
        {health ? <p className="translation-preview">AI 向量 {health.vectors.toLocaleString()} / {health.files.toLocaleString()}</p> : null}
        <nav className="library-management__sections" aria-label="库管理页面"><button type="button" className="quiet-button" aria-pressed={!importManagementOpen} onClick={() => setImportManagementOpen(false)}>本地库与工作区</button>{supportsSoundSeekerImport ? <button type="button" className="quiet-button" aria-pressed={importManagementOpen} onClick={() => setImportManagementOpen(true)}>导入 SoundSeeker 索引</button> : null}</nav>
        {supportsSoundSeekerImport && importManagementOpen ? <div className="library-import-page">
        {soundSeekerStatus?.detected && soundSeekerStatus.libraries.length > 0 ? (
          <section className="migration-card" aria-label="SoundSeeker 索引迁移状态">
            <div className="migration-card__icon" aria-hidden="true">↳</div>
            <div className="migration-card__copy">
              <p>检测到 SoundSeeker 索引</p>
              <div className="migration-card__libraries">
                {soundSeekerStatus.libraries.map((library) => {
                  const imported = library.libraryId ? importedLibraries.find((entry) => entry.sourceLibraryId === library.libraryId) : undefined;
                  return (
                  <div className="migration-card__library" key={library.libraryId}>
                    <strong>
                      {library.displayName} · {library.discoveredCount.toLocaleString("zh-CN")} 个素材
                    </strong>
                    {imported ? <span>已导入 · {imported.files.toLocaleString()} 条素材 · {imported.vectors.toLocaleString()} 条向量</span> : null}
                    <span>
                      {library.importState === "ready"
                        ? "CLAP 向量已通过基础校验"
                        : library.importState === "waiting_for_vectors"
                          ? "CLAP 向量尚未完成"
                          : library.statusMessage}
                    </span>
                    <small>
                      {imported ? "个人版已有独立副本；原索引就绪后可检查更新，内容未变时无需重复导入。" : library.importState === "ready"
                        ? "校验后复制到个人版独立数据目录，支持再次导入。"
                        : "当前仅读取 meta.json 状态，不打开正在写入的 SoundSeeker 数据库。"}
                    </small>
                    {(imported || library.importState === "ready") && api.request ? <button className="quiet-button" type="button" disabled={busy || library.importState !== "ready"} onClick={() => importLibrary(library.libraryId)}>{busy ? "校验与导入中…" : `${imported ? "检查更新" : "导入"} ${library.displayName}`}</button> : null}
                  </div>
                ); })}
              </div>
            </div>
            <button
              className="migration-card__refresh"
              type="button"
              aria-label="刷新 SoundSeeker 状态"
              onClick={refreshSoundSeekerStatus}
              disabled={isRefreshingSoundSeeker}
            >
              {isRefreshingSoundSeeker ? "检测中…" : "刷新状态"}
            </button>
          </section>
        ) : soundSeekerError ? (
          <section className="migration-card migration-card--warning" aria-label="SoundSeeker 索引迁移状态">
            <div className="migration-card__copy">
              <p>SoundSeeker 索引状态暂不可用</p>
              <span>{soundSeekerError}</span>
            </div>
            <button
              className="migration-card__refresh"
              type="button"
              aria-label="刷新 SoundSeeker 状态"
              onClick={refreshSoundSeekerStatus}
              disabled={isRefreshingSoundSeeker}
            >
              重试
            </button>
          </section>
        ) : <p className="resource-hint">未检测到可迁移的 SoundSeeker 索引；可以直接添加目录独立建库。</p>}
        {importedLibraries.filter((entry) => !entry.sourceLibraryId || !soundSeekerStatus?.libraries.some((library) => library.libraryId === entry.sourceLibraryId)).map((entry) => <div className="migration-card__library" key={entry.libraryId}><strong>{entry.libraryId}</strong><span>已导入 · {entry.files.toLocaleString()} 条素材 · {entry.vectors.toLocaleString()} 条向量</span><small>原索引当前未匹配，暂不能检查更新；个人版独立副本保留。</small></div>)}
        </div> : null}
        {libraryManagementOpen && !importManagementOpen && api.request ? <><WorkspaceManager state={workspaces.state} libraries={libraries} busy={workspaces.pending} error={workspaces.error} onSave={saveWorkspace} onDelete={deleteWorkspace} onSelect={changeWorkspace} onRetry={retryWorkspaces} /><IndexProgressPanel {...indexPanelProps} presentation="page" /><LibraryHealth api={api} libraries={libraries} /></> : null}
        {libraryManagementOpen ? <section className="diagnostic-page" aria-label="本地诊断与检索说明"><h2>本地诊断与检索说明</h2><WorkerDiagnostics api={api} />{health ? <p>模型：{health.modelRoot} · 剩余空间：{formatBytes(health.freeBytes)}</p> : null}<RetrievalStatus retrieval={searchInfo?.retrieval} pending={isSearching} hasSnapshot={Boolean(searchInfo)} /></section> : null}
      </section>
      {api.request ? <section className="management-page batch-search" aria-label="批量搜索工作区" hidden={!batchOpen}>{batchOpen && searchError ? <p className="error-banner" role="alert">{searchError}</p> : null}{batchOpen && error ? <p className="error-banner" role="alert">{error}</p> : null}{batchOpen && notice ? <p className="success-banner" role="status">{notice}</p> : null}<header className="management-page__heading"><h2>批量搜索</h2><button type="button" className="quiet-button" onClick={showWorkbench}>返回搜索</button></header><p>每行输入一个描述，沿用当前搜索模式与筛选。任务运行时可以返回搜索工作台。</p><textarea aria-label="批量查询内容" placeholder="每行一个描述，最多 100 条" value={batchText} onChange={(event) => setBatchText(event.target.value)} disabled={batchRunning} /><button type="button" className="quiet-button" disabled={batchRunning || isSearching} onClick={() => { void startBatch(); }}>执行批量</button><button type="button" className="quiet-button" disabled={!batchRunning} onClick={() => { batchControl.current.stopped = true; cancelOwnedRequest(batchOperation.current); }}>停止后续查询</button><p>使用开始时的模式、筛选与范围。结果加入节点，不切换当前视图；{api.scheduledRequest ? "停止会请求取消当前任务，不保留其结果，也不提交后续查询；已发布的后端记录无法撤销。" : "当前接口不支持后端取消；停止会丢弃当前结果，不提交后续查询。"}{treeState.status === "unsupported" ? "旧接口仅保留本次最近32条条件，临时快照最多8个、15分钟。" : "完整搜索树为自研可靠性增强：最多保存32节点、合计200万行、128 MiB。保存失败可单独重试；未保存节点最多暂存100条，达到上限须先处理，不静默丢弃祖先。"}</p><ul>{batchItems.map((item, index) => <li key={index}>{item.query} · {{ pending: "等待", running: "执行中", completed: "完成", failed: "失败", cancelled: "已停止（结果不保留）" }[item.status]}{item.error ? `：${item.error}` : ""}</li>)}</ul></section> : null}
      {studioMounted && api.request ? <Studio api={api} visible={studioOpen} addition={studioAddition} stopSignal={studioStopSignal} beforeRestartRef={studioBeforeRestart} onPreviewPlay={() => { setSourceStopSignal((value) => value + 1); setReferenceStopSignal((value) => value + 1); }} /> : null}
      {api.request ? <section className="saved-search-page" hidden={!organizerOpen} aria-label="保存当前搜索">{organizerOpen && error ? <p className="error-banner" role="alert">{error}</p> : null}{organizerOpen && notice ? <p className="success-banner" role="status">{notice}</p> : null}<div className="saved-search-controls"><input aria-label="保存搜索名称" placeholder="为这次搜索命名" maxLength={120} value={savedSearchName} onChange={(event) => setSavedSearchName(event.target.value)} /><button type="button" className="quiet-button" disabled={busy || isSearching || !lastSearch || Boolean(searchInfo?.withinResults) || !savedSearchName.trim()} onClick={() => { setBusy(true); void api.request!("save_search", { name: savedSearchName, options: lastSearch }).then(async () => { await loadOrganization(); setNotice("已保存本次搜索条件，可在素材管理中恢复"); }).catch((reason) => setError(String(reason))).finally(() => setBusy(false)); }}>保存本次搜索</button></div></section> : null}
      {organizerMounted && api.request ? <Organizer api={api} visible={organizerOpen} data={organization} libraries={libraries} selected={selected} refreshVersion={organizationVersion} onChanged={refreshAnnotations} onSelect={setSelected} onSearch={restoreSearch} onStudio={addToStudio} /> : null}
      <section className="player-bar" aria-label="试听播放器">
        <div className="player-copy">
          {playerFile && api.request && !studioOpen && !organizerOpen && !libraryManagementOpen && !batchOpen ?
            <nav className="source-breadcrumb" aria-label="来源目录">
              {!playerFolders.length ? <span title="该素材的索引路径不在已知的库根目录内">目录不可用</span> : null}
              {playerFolders.map((folder) => <button key={folder.pathPrefix} type="button" title={folder.pathPrefix} onClick={() => { void openIndexedFolder(folder); }}>{folder.name}</button>)}
              <strong aria-current="page" title={playerFile.fileName}>{playerFile.fileName}</strong>
            </nav> :
            <strong>{playerFile?.fileName ?? "未选择音效"}</strong>}
        </div>
        {api.request ? (
          <div className="preview-workspace">
            <WaveformPlayer file={playerFile ?? emptyWaveformFile} preview={preview ?? emptyWaveform} api={api} audioRef={audioRef}
              active={Boolean(playerFile && preview)} placeholder={!playerFile || !preview}
              loadingMessage={previewLoading ? preview ? "正在准备试听音频…" : "正在生成波形…" : ""}
              previewError={previewError} volume={previewVolume} onVolumeChange={setPreviewVolume} autoPlaySignal={playerAutoPlaySignal}
              stopSignal={sourceStopSignal} onPlayed={onSourcePlayed}
              matchAuditionLevel={Boolean(playerFile && matchComparisonLevel && comparisonCandidates.length >= 2 && comparisonCandidates.some((item) => item.id === playerFile.id && item.path === playerFile.path))} />
          </div>
        ) : playerFile ? <audio ref={audioRef} className="audio-preview" aria-label="音频预览" controls src={api.toAssetUrl(playerFile.path)} /> : (
          <div className="waveform-placeholder" aria-hidden="true">
            {Array.from({ length: 42 }, (_, index) => (
              <i key={index} style={{ height: `${18 + ((index * 17) % 48)}%` }} />
            ))}
          </div>
        )}
        {api.request && !studioOpen && !organizerOpen && !libraryManagementOpen && !batchOpen ? (
          <details className="selection-notes-disclosure" data-audition-controls="" onKeyDown={(event) => {
            if (event.key === "Escape" && event.currentTarget.open) {
              event.stopPropagation();
              event.currentTarget.open = false;
              event.currentTarget.querySelector("summary")?.focus();
            }
          }}>
            <summary>A/B 试听与选材</summary>
            <div className="selection-notes-drawer">
              <CandidateAudition candidates={comparisonCandidates} candidateToAdd={selected} selectedCandidateId={playerFile?.id ?? null} levelMatch={matchComparisonLevel} onCandidatesChange={setComparisonCandidates} onAudition={auditionComparison} onLevelMatchChange={setMatchComparisonLevel} />
              <SelectionNotes selected={selected} candidates={results} query={lastSearch?.query ?? ""} onAudition={auditionComparison} />
            </div>
          </details>
        ) : null}
      </section>
      {api.request && hasIndexSummary(indexPanelProps) ? <footer className="index-status-footer" aria-label="索引状态栏"><IndexProgressPanel {...indexPanelProps} presentation="summary" compact onOpen={showIndexes} /></footer> : null}
      {api.updates ? <div className="update-notice-anchor" ref={setUpdateNoticeHost} /> : null}
    </div>
  );
}
