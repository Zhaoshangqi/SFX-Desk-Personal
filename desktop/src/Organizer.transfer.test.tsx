import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Organizer from "./Organizer";
import { emptyOrganization } from "./organization-model";
import type { DesktopApi, NativeTransferResult } from "./lib/backend";

function setup(transferFiles: NonNullable<DesktopApi["transferFiles"]>) {
  const collection = { id: "list", name: "候选", kind: "playlist" as const, parent_id: null, description: "", position: 0, revision: 1, itemCount: 1 };
  const file = { id: 1, libraryId: "library", path: "E:\\SFX\\door.wav", fileName: "door.wav", parentPath: "E:\\SFX", extension: "wav", sizeBytes: 100, score: null };
  const request = vi.fn().mockImplementation(async (method) => method === "playlist_items" ? { collection, items: [file], total: 1, hasMore: false } : {});
  const api = { transferFiles, request, toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  render(<Organizer api={api} visible data={{ ...emptyOrganization, collections: [collection] }} libraries={[]} selected={null} refreshVersion={0} onChanged={vi.fn().mockResolvedValue(undefined)} onSelect={vi.fn()} onSearch={vi.fn()} onStudio={vi.fn()} />);
  return { request };
}

describe("playlist native transfer outcomes", () => {
  it("does not record cancelled copies and surfaces the actual outcome", async () => {
    const transferFiles = vi.fn().mockResolvedValue({ status: "cancelled", effect: 0 });
    const { request } = setup(transferFiles);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "打开 候选" }));
    await user.click(await screen.findByRole("checkbox", { name: "勾选列表素材 door.wav" }));
    await user.click(screen.getByRole("button", { name: "复制文件" }));
    await waitFor(() => expect(transferFiles).toHaveBeenCalledWith([1], true));
    expect(request.mock.calls.some(([method]) => method === "record_interaction")).toBe(false);
    expect(screen.getByRole("status")).toHaveTextContent("已取消");
  });
  it("guards pending drags and records an accepted copy once", async () => {
    let complete: (result: NativeTransferResult) => void = () => {};
    const transferFiles = vi.fn().mockImplementation(() => new Promise((resolve) => { complete = resolve; }));
    const { request } = setup(transferFiles);
    fireEvent.click(screen.getByRole("button", { name: "打开 候选" }));
    const row = await screen.findByRole("button", { name: "选择 door.wav" });
    fireEvent.dragStart(row); fireEvent.dragStart(row);
    expect(transferFiles).toHaveBeenCalledTimes(1);
    complete({ status: "dropped", effect: 1 });
    await waitFor(() => expect(request).toHaveBeenCalledWith("record_interaction", { file_ids: [1], action: "drag" }));
  });
});
