import type { AudioFileRecord, ExternalReference, RetrievalPolicy } from "./contracts";

export interface Collection {
  id: string; name: string; kind: "folder" | "playlist"; parent_id: string | null;
  description: string; position: number; revision: number; itemCount?: number;
}
export interface SearchOptions {
  query: string; mode: string; filters: Record<string, string | string[] | number | boolean | null>;
  sort: string; referenceId?: number; personalizationMode?: "neutral" | "boost" | "demote";
  externalReference?: ExternalReference;
  retrievalPolicy?: RetrievalPolicy;
}
export interface OrganizationSummary {
  collections: Collection[]; tags: { tag: string; count: number }[];
  savedSearches: { name: string; options: SearchOptions }[];
  searchHistory: { options: SearchOptions; usedAt: string; historyState?: "pending" | "committed" | "failed"; receiptId?: string }[];
  recent: { fileId: number; fileName: string; action: string; usedAt: string }[];
  favoriteLibraries: string[];
}
export interface PlaylistPage { collection: Collection; items: AudioFileRecord[]; total: number; hasMore: boolean }
export const emptyOrganization: OrganizationSummary = { collections: [], tags: [], savedSearches: [], searchHistory: [], recent: [], favoriteLibraries: [] };

export function collectionTree(collections: Collection[], parent: string | null = null, depth = 0): { item: Collection; depth: number }[] {
  if (depth > 32) return [];
  return collections.filter((item) => (item.parent_id || null) === parent).sort((first, second) => first.position - second.position)
    .flatMap((item) => [{ item, depth }, ...collectionTree(collections, item.id, depth + 1)]);
}
