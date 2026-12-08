import type { SearchOptions } from "./organization-model";

export const isScopedSimilaritySort = (sort: string) => sort === "similarity-desc" || sort === "similarity-asc";
import type { RetrievalPolicy } from "./contracts";
import { isRequestCancelled } from "./lib/request-scheduling";

export interface RetrievalPolicyDraft { mode: "all" | "auto" | "manual" | "focused" | "fast"; threshold: string }

export function normalizeRetrievalPolicy(value: unknown): RetrievalPolicy | undefined {
  if (value === undefined) return undefined;
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("检索策略格式无效");
  const policy = value as Record<string, unknown>;
  if (policy.version !== 1 || !["all", "auto", "manual", "focused", "fast"].includes(String(policy.mode))) throw new Error("检索策略版本或模式无效");
  const fields = policy.mode === "manual" ? ["version", "mode", "threshold"] : ["version", "mode"];
  if (Object.keys(policy).some((field) => !fields.includes(field))) throw new Error("检索策略含未知字段");
  if (policy.mode === "all") return undefined;
  if (policy.mode === "auto" || policy.mode === "focused" || policy.mode === "fast") return { version: 1, mode: policy.mode };
  if (typeof policy.threshold !== "number" || !Number.isFinite(policy.threshold) || policy.threshold < -1 || policy.threshold > 1) throw new Error("请输入 -1 到 1 之间的有限 CLAP 相似度下限");
  return { version: 1, mode: "manual", threshold: policy.threshold };
}

export function retrievalPolicyFromDraft(draft: RetrievalPolicyDraft, context?: { mode: string; hasQuery: boolean }): RetrievalPolicy | undefined {
  if (draft.mode === "fast") return { version: 1, mode: "focused" };
  if (draft.mode !== "manual") return normalizeRetrievalPolicy({ version: 1, mode: draft.mode });
  try {
    const value = draft.threshold.trim();
    if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value)) throw new Error("请输入 -1 到 1 之间的有限 CLAP 相似度下限");
    return normalizeRetrievalPolicy({ version: 1, mode: "manual", threshold: Number(value) });
  } catch (reason) {
    if (context && (context.mode === "keyword" || (!context.hasQuery && context.mode !== "audio"))) return undefined;
    throw reason;
  }
}

export function retrievalDraftFromPolicy(value: unknown): RetrievalPolicyDraft {
  const policy = normalizeRetrievalPolicy(value);
  return { mode: policy?.mode === "fast" ? "focused" : policy?.mode ?? "all", threshold: policy?.mode === "manual" ? String(policy.threshold) : "" };
}

export function canonicalSearchOptions(options: SearchOptions): SearchOptions {
  const { retrievalPolicy: value, ...rest } = structuredClone(options);
  const retrievalPolicy = normalizeRetrievalPolicy(value);
  return { ...rest, ...(retrievalPolicy ? { retrievalPolicy } : {}) };
}

export function retrievalPolicyLabel(value: unknown): string {
  try {
    const policy = normalizeRetrievalPolicy(value);
    if (policy?.mode === "focused") return "智能精选（最多2000条）";
    if (policy?.mode === "fast") return "快速搜索（近似）";
    return policy?.mode === "manual" ? `指定相似度 ≥ ${policy.threshold}` : policy?.mode === "auto" ? "智能筛选（自研）" : "全部候选";
  } catch { return "检索策略无效（需修复）"; }
}

export interface SearchNode {
  id: string;
  key: string;
  options: SearchOptions;
  parentId: string | null;
  parentSessionId?: string;
  sessionId: string;
  offset: number;
  total: number;
  selectedId: number | null;
  scrollTop: number;
  title?: string;
  collapsed?: boolean;
  createdAt?: string;
  updatedAt?: string;
  durable?: boolean;
  persistence?: "temporary" | "saving" | "failed" | "retryable" | "saved";
  persistenceError?: string;
  deleting?: boolean;
}

export type BatchStatus = "pending" | "running" | "completed" | "failed" | "cancelled";
export interface BatchItem { query: string; status: BatchStatus; error?: string }

export function mergeRestoredOptions(target: SearchOptions, before: SearchOptions, current: SearchOptions): SearchOptions {
  const merged = canonicalSearchOptions(target);
  const beforePolicy = normalizeRetrievalPolicy(before.retrievalPolicy);
  const currentPolicy = normalizeRetrievalPolicy(current.retrievalPolicy);
  if (JSON.stringify(currentPolicy) !== JSON.stringify(beforePolicy)) {
    if (currentPolicy) merged.retrievalPolicy = currentPolicy;
    else delete merged.retrievalPolicy;
  }
  if (current.query !== before.query || current.mode !== before.mode || current.referenceId !== before.referenceId || current.externalReference !== before.externalReference) {
    merged.query = current.query; merged.mode = current.mode;
    merged.referenceId = current.referenceId; merged.externalReference = current.externalReference;
  }
  if (current.sort !== before.sort) merged.sort = current.sort;
  if (current.personalizationMode !== before.personalizationMode) merged.personalizationMode = current.personalizationMode;
  const fields = new Set([...Object.keys(target.filters), ...Object.keys(before.filters), ...Object.keys(current.filters)]);
  for (const field of fields) {
    const libraryChanged = field === "pathPrefix" && current.filters.libraryId !== before.filters.libraryId;
    const durationChanged = ["minDuration", "maxDuration"].includes(field) && ["minDuration", "maxDuration"].some((bound) => current.filters[bound] !== before.filters[bound]);
    if (current.filters[field] !== before.filters[field] || libraryChanged || durationChanged) {
      if (field in current.filters) merged.filters[field] = current.filters[field];
      else delete merged.filters[field];
    }
  }
  return merged;
}

export function searchKey(options: SearchOptions, parentId: string | null): string {
  const filters = Object.entries(options.filters).filter(([, value]) => value !== "" && value !== false && value != null).sort(([first], [second]) => first.localeCompare(second));
  const policy = normalizeRetrievalPolicy(options.retrievalPolicy);
  return JSON.stringify([options.query.trim(), options.mode, options.sort, options.referenceId ?? null, options.externalReference ?? null, options.personalizationMode ?? "neutral", filters, parentId, ...(policy ? [policy] : [])]);
}

export function snapshotRequest(sessionId: string, offset: number) {
  if (!sessionId) throw new Error("搜索快照不可用，请重新搜索");
  return { session_id: sessionId, offset, limit: 200 };
}

export function nodeSnapshotRequest(node: SearchNode, offset = node.offset) {
  return node.durable ? { tree_node_id: node.id, offset, limit: 200 } : snapshotRequest(node.sessionId, offset);
}

export function nodePageRequest(node: SearchNode, offset = node.offset) {
  return node.sessionId ? snapshotRequest(node.sessionId, offset) : nodeSnapshotRequest(node, offset);
}

export function isExpiredSearchSnapshot(reason: unknown): boolean {
  if (typeof reason !== "object" || reason === null) return false;
  if ("code" in reason && reason.code === "search_snapshot_unavailable") return true;
  // Accept the exact legacy worker message during a paired-app upgrade.
  return "message" in reason && reason.message === "搜索结果快照已过期或服务已重启，请取消结果内搜索后重新搜索；未扩大搜索范围";
}

export function nodeParentRequest(node: Pick<SearchNode, "id" | "sessionId" | "durable">) {
  if (node.durable) return { within_tree_node_id: node.id };
  if (!node.sessionId) throw new Error("父搜索快照不可用，不能扩大搜索范围");
  return { within_session: node.sessionId };
}

export function searchNodeLabel(node: SearchNode) {
  return node.title || (node.options.externalReference ? `参考：${node.options.externalReference.fileName}` : node.options.query || "全部素材");
}

export function batchQueries(value: string): string[] {
  const queries = value.split(/\r?\n/).map((query) => query.trim()).filter(Boolean);
  if (!queries.length) throw new Error("请输入至少一条查询，每行一条");
  if (queries.length > 100) throw new Error("单批最多 100 条查询，请分批执行");
  if (queries.some((query) => [...query].length > 1024)) throw new Error("每条查询最多 1024 个字符");
  return queries;
}

export async function executeBatch(queries: string[], execute: (query: string) => Promise<void>, stopped: () => boolean, report: (index: number, status: BatchStatus, error?: string) => void): Promise<void> {
  let cancelled = false;
  for (const [index, query] of queries.entries()) {
    if (cancelled || stopped()) { report(index, "cancelled"); continue; }
    report(index, "running");
    try { await execute(query); report(index, stopped() ? "cancelled" : "completed"); }
    catch (reason) {
      if (isRequestCancelled(reason) || stopped()) { cancelled = true; report(index, "cancelled"); }
      else report(index, "failed", reason instanceof Error ? reason.message : String(reason));
    }
  }
}
