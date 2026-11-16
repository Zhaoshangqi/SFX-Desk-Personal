import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LibraryNavigator from "./LibraryNavigator";
import { emptyOrganization } from "./organization-model";
import type { DesktopApi } from "./lib/backend";

const libraries = [{ id: "boom", name: "Boom", rootPath: "E:\\SFX", fileCount: 15, failedCount: 0, status: "ready" }];
const facets = { history: [], categories: [{ catid: "DOORWood", category: "DOORS", subcategory: "Wood", count: 4 }] };
const organization = { ...emptyOrganization, collections: [{ id: "folder", name: "项目", kind: "folder" as const, parent_id: null, description: "", position: 0, revision: 1 }, { id: "list", name: "木门备选", kind: "playlist" as const, parent_id: "folder", description: "", position: 0, revision: 1, itemCount: 2 }] };

describe("SoundSeeker-style resource navigator", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => { vi.restoreAllMocks(); localStorage.clear(); });
  const bilingual = { history: [], categories: [
    { catid: "DOORWood", category: "DOORS", subcategory: "Wood", categoryZh: "门", subcategoryZh: "木门", count: 4 },
    { catid: "DOORMetl", category: "DOORS", subcategory: "Metal", categoryZh: "门", subcategoryZh: "金属门", count: 7 },
    { catid: "CUSTOM", category: "Unknown", subcategory: "My custom sound", count: 2 },
  ] };
  const renderCategories = () => {
    const onFilter = vi.fn();
    return { ...render(<LibraryNavigator libraries={libraries} facets={bilingual} organization={organization} filters={{ ucs: "DOORWood" }} onFilter={onFilter} onTab={vi.fn()} tab="categories" />), onFilter };
  };
  it("defaults to Chinese labels without changing CatIDs, counts or selected filters", () => {
    const { onFilter } = renderCategories();
    const group = screen.getByText("门").closest("summary")!;
    expect(group).toHaveTextContent("11");
    fireEvent.click(group);
    const choice = screen.getByRole("button", { name: /DOORWood · 木门\s*4/ });
    expect(choice).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(choice);
    expect(onFilter).toHaveBeenCalledExactlyOnceWith({ ucs: "DOORWood" });
    fireEvent.click(screen.getByText("Unknown"));
    expect(screen.getByRole("button", { name: /CUSTOM · My custom sound\s*2/ })).toBeVisible();
  });
  it("switches both label levels and persists English across remounts", () => {
    const view = renderCategories();
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByText("DOORS")).toBeVisible();
    fireEvent.click(screen.getByText("DOORS"));
    expect(screen.getByRole("button", { name: /DOORWood · Wood\s*4/ })).toBeVisible();
    expect(view.onFilter).not.toHaveBeenCalled();
    view.unmount();
    renderCategories();
    expect(screen.getByRole("button", { name: "English" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "简中" }));
    expect(screen.getByText("门")).toBeVisible();
  });
  it.each(["门", "木门", "doors", "wood", "doorwood"])("matches bilingual labels and CatID for %s in either display language", (query) => {
    renderCategories();
    for (const language of ["简中", "English"]) {
      fireEvent.click(screen.getByRole("button", { name: language }));
      fireEvent.change(screen.getByRole("searchbox", { name: "查找分类" }), { target: { value: query } });
      expect(screen.getByRole("button", { name: /DOORWood/ })).toBeVisible();
    }
  });
  it("survives blocked storage reads and writes while keeping the language switch usable", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("storage denied"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("quota exceeded"); });
    renderCategories();
    expect(screen.getByText("门")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByText("DOORS")).toBeVisible();
  });
  it("ignores invalid language preferences", () => {
    localStorage.setItem("sfx-desk-category-language", "invalid");
    renderCategories();
    expect(screen.getByRole("button", { name: "简中" })).toHaveAttribute("aria-pressed", "true");
  });
  it("exposes four working resource tabs and applies category and playlist filters", () => {
    const onFilter = vi.fn();
    const onTab = vi.fn();
    const props = { libraries, facets, organization, filters: {}, onFilter, onTab };
    const { rerender } = render(<LibraryNavigator {...props} tab="categories" />);
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["分类", "路径", "音效库", "列表"]);
    fireEvent.click(screen.getByText("DOORS"));
    fireEvent.click(screen.getByRole("button", { name: /DOORWood/ }));
    expect(onFilter).toHaveBeenLastCalledWith({ ucs: "DOORWood" });
    fireEvent.click(screen.getByRole("tab", { name: "列表" }));
    expect(onTab).toHaveBeenCalledWith("lists");
    rerender(<LibraryNavigator {...props} tab="lists" />);
    fireEvent.click(screen.getByRole("button", { name: /木门备选/ }));
    expect(onFilter).toHaveBeenLastCalledWith({ playlistId: "list" });
  });
  it("searches categories without needing to expand every group", () => {
    render(<LibraryNavigator libraries={libraries} facets={facets} organization={organization} filters={{}} onFilter={vi.fn()} onTab={vi.fn()} tab="categories" />);
    fireEvent.change(screen.getByRole("searchbox", { name: "查找分类" }), { target: { value: "wood" } });
    expect(screen.getByRole("button", { name: /DOORWood/ })).toBeVisible();
    fireEvent.change(screen.getByRole("searchbox", { name: "查找分类" }), { target: { value: "no-match" } });
    expect(screen.queryByRole("button", { name: /DOORWood/ })).not.toBeInTheDocument();
  });
  it("expands indexed folders lazily and submits the exact recursive path", async () => {
    const request = vi.fn().mockResolvedValue({ parentPath: "E:\\SFX", nodes: [{ path: "E:\\SFX\\Door_100%", name: "Door_100%", count: 5, hasChildren: false }] });
    const onFilter = vi.fn();
    render(<LibraryNavigator libraries={libraries} facets={facets} organization={organization} filters={{}} onFilter={onFilter} onTab={vi.fn()} tab="paths" request={request as DesktopApi["request"]} />);
    expect(request).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "展开 Boom" }));
    await screen.findByRole("button", { name: /选择目录 Door_100%/ });
    expect(request).toHaveBeenCalledWith("browse_paths", { library_id: "boom", parent_path: "E:\\SFX" });
    fireEvent.click(screen.getByRole("button", { name: /选择目录 Door_100%/ }));
    expect(onFilter).toHaveBeenCalledWith({ libraryId: "boom", pathPrefix: "E:\\SFX\\Door_100%" }, true);
  });
  it("opens path roots and libraries as fresh scopes rather than intersecting stale categories", () => {
    const onFilter = vi.fn();
    const props = { libraries, facets, organization, filters: { ucs: "DOORWood", favorite: true }, onFilter, onTab: vi.fn() };
    const view = render(<LibraryNavigator {...props} tab="paths" />);
    fireEvent.click(screen.getByRole("button", { name: "选择目录 Boom" }));
    expect(onFilter).toHaveBeenLastCalledWith({ libraryId: "boom", pathPrefix: "E:\\SFX" }, true);
    view.rerender(<LibraryNavigator {...props} tab="libraries" />);
    fireEvent.click(screen.getByRole("button", { name: /Boom\s*15/ }));
    expect(onFilter).toHaveBeenLastCalledWith({ libraryId: "boom", pathPrefix: "" }, true);
  });
  it("exposes retry after a directory query fails", async () => {
    const request = vi.fn().mockRejectedValueOnce(new Error("目录暂不可用")).mockResolvedValue({ nodes: [], parentPath: "E:\\SFX" });
    render(<LibraryNavigator libraries={libraries} facets={facets} organization={organization} filters={{}} onFilter={vi.fn()} onTab={vi.fn()} tab="paths" request={request as DesktopApi["request"]} />);
    fireEvent.click(screen.getByRole("button", { name: "展开 Boom" }));
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "重试读取目录 Boom" }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });
});
