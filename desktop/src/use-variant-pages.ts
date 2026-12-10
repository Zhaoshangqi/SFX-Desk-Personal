import { useEffect, useMemo, useState } from "react";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { RESULT_BATCH_SIZE } from "./result-scroll";

interface Entry { file: AudioFileRecord; variantCount: number }
interface Page { offset: number; total: number; sourceTotal: number; results: Entry[] }
const EMPTY: Entry[] = [];

// A page cursor belongs to one snapshot and (for children) one representative.
// Changing either invalidates outstanding replies without changing the raw list.
export function useVariantPages(api: DesktopApi | undefined, token: string | undefined, durable: boolean, sourceTotal: number, groupId?: number) {
  const scope = useMemo(() => ({ api, token, durable, sourceTotal, groupId }), [api, token, durable, sourceTotal, groupId]);
  const [cursor, setCursor] = useState<{ scope: typeof scope; offset: number; attempt: number } | null>(null);
  const offset = cursor?.scope === scope ? cursor.offset : 0;
  const attempt = cursor?.scope === scope ? cursor.attempt : 0;
  const [record, setRecord] = useState<{ scope: typeof scope; offset: number; attempt: number; entries: Entry[]; total: number; error?: string } | null>(null);
  useEffect(() => {
    if (!scope.api?.request || !scope.token) return;
    let active = true;
    void (async () => {
      try {
        const page = await scope.api!.request!<Page>("similarity_variants", {
          [scope.durable ? "tree_node_id" : "session_id"]: scope.token, offset, limit: RESULT_BATCH_SIZE,
          ...(scope.groupId === undefined ? {} : { group_id: scope.groupId }),
        });
        if (!active) return;
        if (!page || page.offset !== offset || page.sourceTotal !== scope.sourceTotal || !Number.isSafeInteger(page.total)
          || page.total < 0 || page.total > scope.sourceTotal || !Array.isArray(page.results)
          || page.results.length !== Math.min(RESULT_BATCH_SIZE, page.total - offset)
          || page.results.some(row => !Number.isSafeInteger(row.file?.id) || !Number.isSafeInteger(row.variantCount) || row.variantCount < 1)) {
          throw new Error("分组页与当前相似结果不一致");
        }
        setRecord(previous => ({ scope, offset, attempt, total: page.total,
          entries: offset && previous?.scope === scope ? [...previous.entries, ...page.results] : page.results }));
      } catch (reason) {
        if (active) setRecord(previous => ({ scope, offset, attempt, error: String(reason),
          entries: previous?.scope === scope ? previous.entries : EMPTY, total: previous?.scope === scope ? previous.total : 0 }));
      }
    })();
    return () => { active = false; };
  }, [scope, offset, attempt]);
  const current = record?.scope === scope ? record : null;
  const entries = current?.entries ?? EMPTY;
  const pending = Boolean(token && (!current || current.offset !== offset || current.attempt !== attempt));
  return { entries, total: current?.total, pending, error: current?.error, more: !!current && entries.length < current.total,
    next: () => { if (!pending && current && !current.error && entries.length < current.total) setCursor({ scope, offset: entries.length, attempt: 0 }); },
    retry: () => setCursor({ scope, offset, attempt: attempt + 1 }) };
}
