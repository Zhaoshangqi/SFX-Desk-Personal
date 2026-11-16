import { useEffect, useMemo, useState, type ReactNode } from "react";
import type { Facets, LibraryRecord } from "./contracts";
import { categoryLabel, useCategoryLanguage, type CategoryLanguage } from "./category-language";
import type { DesktopApi } from "./lib/backend";
import type { NavigationTab } from "./layout-model";
import { collectionTree, type OrganizationSummary, type SearchOptions } from "./organization-model";

interface DirectoryNode { path: string; name: string; count: number; hasChildren: boolean }
interface Props {
  libraries: LibraryRecord[];
  facets: Facets;
  organization: OrganizationSummary;
  filters: SearchOptions["filters"];
  tab: NavigationTab;
  onTab: (tab: NavigationTab) => void;
  onFilter: (filters: SearchOptions["filters"], resetScope?: boolean) => void;
  request?: DesktopApi["request"];
  children?: ReactNode;
  navigation?: ReactNode;
  categoryLanguage?: CategoryLanguage;
  onCategoryLanguage?: (language: CategoryLanguage) => void;
}

function PathBranch({ node, libraryId, request, onFilter, selected, depth = 0 }: {
  node: DirectoryNode; libraryId: string; request: DesktopApi["request"]; onFilter: Props["onFilter"]; selected: string; depth?: number;
}) {
  const [expanded, setExpanded] = useState(false);
  const [nodes, setNodes] = useState<DirectoryNode[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!expanded || !request) return;
    let active = true;
    setNodes(null); setError("");
    void request<{ nodes: DirectoryNode[] }>("browse_paths", { library_id: libraryId, parent_path: node.path })
      .then((response) => { if (active) setNodes(response.nodes); })
      .catch((reason) => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [expanded, request, libraryId, node.path, attempt]);
  return <div className="directory-branch">
    <div className="resource-row" style={{ paddingLeft: depth * 12 }}>
      {node.hasChildren ? <button className="tree-toggle" aria-label={`${expanded ? "收起" : "展开"} ${node.name}`} aria-expanded={expanded} disabled={!request} onClick={() => setExpanded(!expanded)}>{expanded ? "▾" : "▸"}</button> : <span className="tree-toggle" />}
      <button className="resource-choice" aria-label={`选择目录 ${node.name}`} aria-pressed={selected === node.path} title={node.path} onClick={() => onFilter({ libraryId, pathPrefix: node.path }, true)}><span>{node.name}</span><small>{node.count.toLocaleString()}</small></button>
    </div>
    {expanded ? <div className="directory-children">
      {error ? <div role="alert">{error}<button onClick={() => setAttempt((value) => value + 1)} aria-label={`重试读取目录 ${node.name}`}>重试</button></div> : nodes === null ? <small role="status">读取索引目录…</small> : nodes.map((child) => <PathBranch key={child.path} node={child} libraryId={libraryId} request={request} selected={selected} onFilter={onFilter} depth={depth + 1} />)}
    </div> : null}
  </div>;
}

export default function LibraryNavigator({ libraries, facets, organization, filters, tab, onTab, onFilter, request, children, navigation, categoryLanguage, onCategoryLanguage }: Props) {
  const [query, setQuery] = useState("");
  const [localLanguage, setLocalLanguage] = useCategoryLanguage();
  const language = categoryLanguage ?? localLanguage;
  const changeLanguage = onCategoryLanguage ?? setLocalLanguage;
  const categoryGroups = useMemo(() => {
    const groups = new Map<string, Facets["categories"]>();
    const term = query.trim().toLocaleLowerCase();
    for (const category of facets.categories) {
      if (term && !`${category.catid} ${category.category} ${category.subcategory} ${category.categoryZh ?? ""} ${category.subcategoryZh ?? ""}`.toLocaleLowerCase().includes(term)) continue;
      const group = groups.get(category.category) || [];
      group.push(category); groups.set(category.category, group);
    }
    return [...groups].sort(([first], [second]) => first.localeCompare(second));
  }, [facets.categories, query]);
  return <aside className="resource-navigator" aria-label="素材导航">
    <div className="resource-shortcuts">
      <button aria-pressed={Boolean(filters.favorite)} onClick={() => onFilter({ favorite: !filters.favorite })}>☆ 收藏</button>
      <button onClick={() => onFilter({ libraryId: "", ucs: "", pathPrefix: "", playlistId: "", favorite: false, tag: "" }, true)}>全部资源</button>
    </div>
    {navigation ? <div className="resource-history">{navigation}</div> : null}
    <div className="resource-tabs" role="tablist" aria-label="资源浏览方式">
      {([["categories", "分类"], ["paths", "路径"], ["libraries", "音效库"], ["lists", "列表"]] as const).map(([value, label]) => <button key={value} role="tab" id={`resource-tab-${value}`} aria-selected={tab === value} aria-controls="resource-panel" onClick={() => onTab(value)}>{label}</button>)}
    </div>
    <div className="resource-content" id="resource-panel" role="tabpanel" aria-labelledby={`resource-tab-${tab}`}>
      {tab === "categories" ? <>
        <div className="category-language" role="group" aria-label="分类显示语言"><button type="button" aria-pressed={language === "zh-CN"} onClick={() => changeLanguage("zh-CN")}>简中</button><button type="button" aria-pressed={language === "en"} onClick={() => changeLanguage("en")}>English</button></div>
        <input type="search" aria-label="查找分类" placeholder="查找分类 / CatID" value={query} onChange={(event) => setQuery(event.target.value)} />
        {categoryGroups.map(([name, categories]) => <details key={`${name}:${Boolean(query.trim())}`} open={query.trim() ? true : undefined} className="category-group"><summary><span>{categoryLabel(name, categories.find((category) => category.categoryZh?.trim())?.categoryZh, language) || "未分类"}</span><small>{categories.reduce((count, item) => count + item.count, 0).toLocaleString()}</small></summary>{categories.map((category) => <button className="resource-choice" aria-pressed={filters.ucs === category.catid} key={category.catid} onClick={() => onFilter({ ucs: category.catid })}><span>{category.catid} · {categoryLabel(category.subcategory, category.subcategoryZh, language)}</span><small>{category.count.toLocaleString()}</small></button>)}</details>)}
        {!categoryGroups.length ? <p className="resource-hint">{query ? "没有匹配的分类" : "尚无分类，索引完成后显示"}</p> : null}
      </> : null}
      {tab === "paths" ? <>{libraries.map((library) => <PathBranch key={`${library.id}:${library.fileCount}`} node={{ path: library.rootPath, name: library.name, count: library.fileCount, hasChildren: true }} libraryId={library.id} request={request} onFilter={onFilter} selected={String(filters.pathPrefix || "")} />)}{!libraries.length ? <p className="resource-hint">添加素材库后显示索引目录</p> : null}</> : null}
      {tab === "libraries" ? <>{libraries.map((library) => <button className="resource-choice" key={library.id} aria-pressed={filters.libraryId === library.id} title={library.rootPath} onClick={() => onFilter({ libraryId: library.id, pathPrefix: "" }, true)}><span>{organization.favoriteLibraries.includes(library.id) ? "★ " : ""}{library.name}</span><small>{library.fileCount.toLocaleString()}</small></button>)}{!libraries.length ? <p className="resource-hint">使用顶栏“添加素材库”开始本地建库</p> : null}</> : null}
      {tab === "lists" ? <>{collectionTree(organization.collections).map(({ item, depth }) => item.kind === "folder" ? <div className="resource-folder" key={item.id} style={{ paddingLeft: depth * 12 }}>▾ {item.name}</div> : <button className="resource-choice" key={item.id} style={{ paddingLeft: 12 + depth * 12 }} aria-pressed={filters.playlistId === item.id} onClick={() => onFilter({ playlistId: item.id })}><span>{item.name}</span><small>{item.itemCount ?? ""}</small></button>)}{!organization.collections.length ? <p className="resource-hint">在“素材管理”创建列表后显示</p> : null}</> : null}
    </div>
    {organization.tags.length ? <details className="resource-tags"><summary>标签 ({organization.tags.length})</summary>{organization.tags.map((item) => <button className="resource-choice" key={item.tag} aria-pressed={filters.tag === item.tag} onClick={() => onFilter({ tag: item.tag })}><span>{item.tag}</span><small>{item.count}</small></button>)}</details> : null}
    <div className="resource-status">{children}</div>
  </aside>;
}
