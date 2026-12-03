import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import CandidateAudition from "./CandidateAudition";
import type { AudioFileRecord } from "./contracts";

function audio(id: number): AudioFileRecord {
  return { id, fileName: `${id}.wav`, libraryId: "fixture", path: `E:/fixture/${id}.wav`,
    parentPath: "E:/fixture", extension: "wav", sizeBytes: 10, score: null };
}
const a = audio(1), b = audio(2), c = audio(3), d = audio(4);

function setup(initial: readonly AudioFileRecord[] = [a, b, c], candidateToAdd = d) {
  const onAudition = vi.fn<(candidate: AudioFileRecord) => void>();
  function Host() {
    const [candidates, setCandidates] = useState(initial);
    const [selected, setSelected] = useState<number | null>(null);
    const [levelMatch, setLevelMatch] = useState(false);
    return <><input aria-label="feedback" /><CandidateAudition candidates={candidates} candidateToAdd={candidateToAdd}
      selectedCandidateId={selected} onCandidatesChange={setCandidates} levelMatch={levelMatch} onLevelMatchChange={setLevelMatch}
      onAudition={(candidate) => { onAudition(candidate); setSelected(candidate.id); }} /></>;
  }
  return { ...render(<Host />), onAudition };
}

afterEach(cleanup);

it("requires two explicit candidates and caps additions at three without starting audio", () => {
  const { onAudition } = setup([a], b);
  expect(screen.getByRole("button", { name: "试听 A：1.wav" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "加入对比" }));
  expect(screen.getByRole("button", { name: "试听 B：2.wav" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "加入对比" })).toBeDisabled();
  expect(onAudition).not.toHaveBeenCalled();
  cleanup();
  setup();
  expect(screen.getByRole("button", { name: "加入对比" })).toBeDisabled();
  expect(screen.queryByText("4.wav")).not.toBeInTheDocument();
});

it("hands the selected record back once and keeps Space as a normal focused button action", async () => {
  const { container, onAudition } = setup();
  const user = userEvent.setup();
  const button = screen.getByRole("button", { name: "试听 B：2.wav" });
  button.focus(); await user.keyboard(" ");
  fireEvent.click(button);
  expect(onAudition.mock.calls).toEqual([[b]]);
  expect(button).toHaveAttribute("aria-pressed", "true");
  expect(container.querySelector("audio")).toBeNull();
});

it("supports scoped arrows and A/B/C while ignoring repeat, modifiers and external text inputs", () => {
  const { onAudition } = setup();
  const button = screen.getByRole("button", { name: "试听 A：1.wav" });
  fireEvent.keyDown(button, { key: "c" });
  fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
  fireEvent.keyDown(button, { key: "ArrowRight", repeat: true });
  fireEvent.keyDown(button, { key: "b", ctrlKey: true });
  fireEvent.keyDown(screen.getByRole("textbox", { name: "feedback" }), { key: "ArrowRight" });
  expect(onAudition.mock.calls).toEqual([[c], [a]]);
  expect(button).toHaveFocus();
});

it("skips unavailable candidates and does not auto-select on removal or a level toggle", () => {
  const { onAudition } = setup([a, { ...b, available: false }, c]);
  const first = screen.getByRole("button", { name: "试听 A：1.wav" });
  expect(screen.getByRole("button", { name: "试听 B：2.wav" })).toBeDisabled();
  fireEvent.click(first);
  fireEvent.keyDown(first, { key: "ArrowRight" });
  fireEvent.click(screen.getByRole("checkbox", { name: "电平匹配" }));
  fireEvent.click(screen.getByRole("button", { name: "移除 C：3.wav" }));
  expect(onAudition.mock.calls).toEqual([[a], [c]]);
  expect(screen.queryByRole("button", { pressed: true })).toBeNull();
});
