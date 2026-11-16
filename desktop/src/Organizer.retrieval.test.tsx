import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import Organizer from "./Organizer";
import { emptyOrganization } from "./organization-model";
import type { DesktopApi } from "./lib/backend";

it("describes saved and historical policies and restores their intact optional contracts", () => {
  const legacy = { query: "old", mode: "hybrid", sort: "relevance", filters: {} };
  const manual = { ...legacy, query: "metal", retrievalPolicy: { version: 1, mode: "manual", threshold: .35 } } as const;
  const auto = { ...legacy, query: "wind", retrievalPolicy: { version: 1, mode: "auto" } } as const;
  const onSearch = vi.fn();
  render(<Organizer api={{ request: vi.fn().mockResolvedValue({}) } as unknown as DesktopApi} visible data={{ ...emptyOrganization, savedSearches: [{ name: "legacy saved", options: legacy }, { name: "manual saved", options: manual }], searchHistory: [{ options: auto, usedAt: "2026-09-08T12:00:00Z" }] }} libraries={[]} selected={null} refreshVersion={0} onChanged={vi.fn().mockResolvedValue(undefined)} onSelect={vi.fn()} onSearch={onSearch} onStudio={vi.fn()} />);
  expect(screen.getByRole("button", { name: /^manual saved/ })).toHaveTextContent("指定相似度 ≥ 0.35");
  expect(screen.getByRole("button", { name: /^legacy saved/ })).toHaveTextContent("全部候选");
  fireEvent.click(screen.getByRole("button", { name: /^manual saved/ }));
  expect(onSearch).toHaveBeenLastCalledWith(manual);
  fireEvent.click(screen.getByRole("button", { name: /^legacy saved/ }));
  expect(onSearch).toHaveBeenLastCalledWith(legacy);
  expect(onSearch.mock.calls.at(-1)?.[0]).not.toHaveProperty("retrievalPolicy");
  fireEvent.click(screen.getByText("搜索历史"));
  fireEvent.click(screen.getByRole("button", { name: /wind/ }));
  expect(onSearch).toHaveBeenLastCalledWith(auto);
  expect(screen.getByRole("button", { name: /wind/ })).toHaveTextContent("智能筛选（自研）");
});
