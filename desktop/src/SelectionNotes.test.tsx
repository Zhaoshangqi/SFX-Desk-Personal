import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import SelectionNotes from "./SelectionNotes";
import type { AudioFileRecord } from "./contracts";

const file = (id: number, name: string): AudioFileRecord => ({
  id, fileName: name, libraryId: "test", path: `E:\\Audio\\${name}`, extension: "wav",
  parentPath: "E:\\Audio", sizeBytes: 1000, score: null,
});

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("keeps explicit role feedback across a remount and audibly selects only in-scope matches", () => {
  const metal = file(1, "metal.wav"), sparkle = file(2, "sparkle.wav");
  const listen = vi.fn();
  const first = render(<SelectionNotes selected={metal} candidates={[metal, sparkle]} query="金属撞击 dur:<2s" onAudition={listen} />);
  fireEvent.change(screen.getByLabelText("选材理由"), { target: { value: "尾巴干净，能留出打击的空间" } });
  fireEvent.change(screen.getByLabelText("素材用途"), { target: { value: "tail" } });
  fireEvent.click(screen.getByRole("button", { name: "记下选材" }));
  expect(screen.getByRole("status")).toHaveTextContent("已记下");
  first.unmount();
  const second = render(<SelectionNotes selected={sparkle} candidates={[metal, sparkle]} query="金属撞击 dur:<2s" onAudition={listen} />);
  const suggestions = screen.getByRole("region", { name: "按用途推荐" });
  fireEvent.change(within(suggestions).getByLabelText("推荐用途"), { target: { value: "tail" } });
  expect(within(suggestions).getByText("尾巴干净，能留出打击的空间")).toBeVisible();
  fireEvent.click(within(suggestions).getByRole("button", { name: "试听 metal.wav" }));
  expect(listen).toHaveBeenCalledWith(metal);
  second.rerender(<SelectionNotes selected={sparkle} candidates={[sparkle]} query="金属撞击 dur:<2s" onAudition={listen} />);
  expect(within(suggestions).queryByRole("button", { name: "试听 metal.wav" })).toBeNull();
});

it("does not report a note as saved if local storage rejects the write", () => {
  const metal = file(1, "metal.wav");
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("full"); });
  render(<SelectionNotes selected={metal} candidates={[metal]} query="" onAudition={() => {}} />);
  fireEvent.change(screen.getByLabelText("选材理由"), { target: { value: "音头够短" } });
  fireEvent.click(screen.getByRole("button", { name: "记下选材" }));
  expect(screen.getByRole("alert")).toHaveTextContent("未能保存");
  expect(screen.getByDisplayValue("音头够短")).toBeVisible();
});
