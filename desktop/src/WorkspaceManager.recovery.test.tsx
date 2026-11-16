import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import WorkspaceManager from "./WorkspaceManager";

it("repairs an inactive missing-library group without selecting its invalid search scope", async () => {
  const onSave = vi.fn().mockResolvedValue(undefined);
  const onSelect = vi.fn();
  render(<WorkspaceManager state={{ activeId: null, workspaces: [{ id: "broken", name: "Broken", libraryIds: ["missing"] }] }} libraries={[]} busy={false} error={null} onSave={onSave} onSelect={onSelect} onDelete={vi.fn()} onRetry={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "编辑工作区 Broken" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "缺失素材库（missing）" }));
  fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith({ id: "broken", name: "Broken", library_ids: [] }));
  expect(onSelect).not.toHaveBeenCalled();
});
