import type { SearchOptions } from "./organization-model";

export interface SavedSearchNode {
  id: string;
  options: SearchOptions;
  parentId: string | null;
  title: string;
  collapsed: boolean;
  offset: number;
  total: number;
  selectedId: number | null;
  scrollTop: number;
  createdAt: string;
  updatedAt: string;
}

export interface SearchTreeResponse {
  version: 1;
  nodes: SavedSearchNode[];
  activeId: string | null;
  limits: Record<string, number>;
}

export interface SearchTreeDeletion {
  deletedIds: string[];
  activeId: string | null;
}

export interface SearchNodeUpdate {
  title?: string;
  collapsed?: boolean;
  offset?: number;
  selected_id?: number | null;
  scroll_top?: number;
  active?: boolean;
}

export interface LibraryRecord {
  id: string;
  name: string;
  rootPath: string;
  status: string;
  fileCount: number;
  failedCount: number;
}

export interface ScanSummary {
  libraryId: string;
  libraryName: string;
  rootPath: string;
  discoveredFiles: number;
  indexedFiles: number;
  failedFiles: number;
}

export interface AudioFileRecord {
  id: number;
  libraryId: string;
  path: string;
  fileName: string;
  extension: string;
  parentPath: string;
  sizeBytes: number;
  score: number | null;
  durationMs?: number | null;
  sampleRate?: number | null;
  channels?: number | null;
  description?: string;
  ucsCatid?: string;
  ucsCategory?: string;
  ucsSubcategory?: string;
  ucsConfidence?: number | null;
  semanticScore?: number | null;
  keywordScore?: number | null;
  favorite?: boolean;
  collection?: string;
  available?: boolean;
  tags?: string[];
  favoriteNote?: string;
}

export interface SearchHistoryReceipt {
  receiptId: string;
  state: "pending" | "committed" | "failed" | "unknown";
  durable: boolean;
  usedAt: string | null;
  error: string | null;
}

export interface SearchHistorySummary {
  version: 1;
  pending: number;
  failed: number;
  committed: number;
  admissionClosed: boolean;
  projectorRunning: boolean;
  diagnostic: string | null;
}

export type RetrievalPolicy = { version: 1; mode: "all" | "auto" | "focused" | "fast" } | { version: 1; mode: "manual"; threshold: number };

export interface RetrievalDiagnostics {
  rankingAlgorithm?: "native-bm25-clap-v1";
  keywordExpression?: string;
  version: 1;
  algorithm: "clap-tail-v1" | "clap-fast-v1";
  scoreDomain: "clap_similarity";
  requestedMode: "all" | "auto" | "manual" | "focused" | "fast";
  resultLimit?: number;
  matchedBeforeLimit?: number;
  applied: boolean;
  reason: "all_candidates" | "keyword_only" | "browse" | "semantic_unavailable" | "no_semantic_candidates" | "auto_distribution" | "auto_small_sample" | "manual_threshold" | "fast_threshold";
  threshold: number | null;
  candidateCount: number;
  semanticCandidateCount: number;
  semanticAcceptedCount: number;
  keywordCandidateCount: number;
  acceptedCount: number;
  excludedCount: number;
  keywordRetainedBelowThreshold: number;
  distribution?: { count: number; median: number; mad: number };
}

export interface KeywordRefinementDiagnostics {
  version: 1;
  policy: "keyword-refinement-v1";
  projectionPolicy: "soundseeker-fields-native-fallback-v1";
  orderPolicy: "parent" | "name" | "duration" | "random";
  eligibleCount: number;
  matchedCount: number;
  scoreOrigin: {
    mode: string | null;
    query: string;
    translatedQuery: string | null;
    retrieval?: RetrievalDiagnostics | null;
    personalizationMode: string;
    personalizationPolicy?: string | null;
    referenceId?: number | null;
    externalReference?: Omit<ExternalReference, "embedding"> | null;
  };
}

export interface SearchResponse {
  approximate?: boolean;
  searchExecution?: { backend: "approximate" | "complete"; scopeCount: number; candidateLimit: number; qualityCertified: boolean; fallbackReason?: string | null; semanticCandidates?: number };
  refinement?: KeywordRefinementDiagnostics;
  retrieval?: RetrievalDiagnostics;
  historyReceipt?: SearchHistoryReceipt;
  externalReference?: Omit<ExternalReference, "embedding">;
  personalizationMode?: "neutral" | "boost" | "demote";
  personalizationPolicy?: string;
  sessionId?: string;
  withinResults?: boolean;
  scopeTotal?: number | null;
  translatedQuery?: string | null;
  results: AudioFileRecord[];
  total: number;
  hasMore: boolean;
  warning: string | null;
  elapsedMs: number;
  totalIsExact: boolean;
}

export interface ExternalReference {
  version: 1;
  fileName: string;
  sha256: string;
  modelSha256: string;
  embeddingSpaceId: "clap-lora-v3";
  preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1";
  durationSeconds: number;
  embedding: number[];
}

export interface ReferenceJob {
  id: string;
  state: string;
  phase?: string;
  completedWindows?: number;
  totalWindows?: number;
  cancelRequested?: boolean;
  error?: string;
  reference?: ExternalReference;
}

export interface ReferencePreview {
  version: 1;
  jobId: string;
  path: string;
  durationSeconds: number;
  sampleRate: 48000;
  channels: 2;
  frames: number;
  peaks: number[];
  sourceSha256: string;
  previewPolicy: "reference-first-stream-stereo-48000-pcm16-listening-ffmpeg-v1";
}

export interface Health {
  searchWarmup?: { state?: string; stage?: string | null };
  capabilities?: { progressiveSearch?: number };
  annPreview?: { state?: string };
  importedLibraries?: { sourceLibraryId: string; libraryId: string; files: number; vectors: number }[];
  searchHistory?: SearchHistorySummary;
  translationAvailable?: boolean;
  files: number;
  vectors: number;
  dataRoot: string;
  modelRoot: string;
  freeBytes: number;
}

export interface Facets {
  categories: { catid: string; category: string; subcategory: string; categoryZh?: string; subcategoryZh?: string; count: number }[];
  history: string[];
}

export interface ImportIndexResponse {
  files: number;
  vectors: number;
  reused?: boolean;
}

export type SoundSeekerImportState =
  | "waiting_for_vectors"
  | "ready"
  | "incompatible"
  | "invalid";

export interface SoundSeekerLibraryStatus {
  libraryId: string;
  displayName: string;
  sourcePath: string;
  discoveredCount: number;
  browsableCount: number;
  searchableCount: number;
  failures: number;
  embeddingSpaceId: string;
  encoderVersion: string;
  vectorsComplete: boolean;
  vectorArtifactsValid: boolean;
  importState: SoundSeekerImportState;
  statusMessage: string;
}

export interface SoundSeekerIndexStatus {
  detected: boolean;
  indexRoot: string | null;
  libraryCount: number;
  discoveredCount: number;
  browsableCount: number;
  searchableCount: number;
  readyForImport: boolean;
  libraries: SoundSeekerLibraryStatus[];
}
