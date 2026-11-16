import { useEffect, useState } from "react";
import type { DesktopApi } from "./lib/backend";
import type { Facets } from "./contracts";

const empty: Facets = { categories: [], history: [] };

export function useWorkspaceFacets(api: DesktopApi, catalog: Facets, libraryIds: string[] | undefined, ready: boolean) {
  const key = libraryIds === undefined ? undefined : JSON.stringify([...libraryIds].sort());
  const [result, setResult] = useState<{ api: DesktopApi; catalog: Facets; key: string; facets?: Facets; error?: string } | null>(null);
  const current = result?.api === api && result.catalog === catalog && result.key === key ? result : null;
  useEffect(() => {
    if (!ready || key === undefined || !api.request) return;
    let active = true;
    void api.request<Facets>("facets", { filters: { libraryIds: JSON.parse(key) } }).then((facets) => {
      if (!facets || !Array.isArray(facets.categories) || !Array.isArray(facets.history)) throw new Error("分类统计响应无效");
      if (active) setResult({ api, catalog, key, facets });
    }).catch((reason) => { if (active) setResult({ api, catalog, key, error: `工作区分类读取失败：${String(reason)}` }); });
    return () => { active = false; };
  }, [api, catalog, key, ready]);
  return { facets: !ready ? empty : key === undefined ? catalog : current?.facets ?? empty, error: ready ? current?.error ?? null : null };
}
