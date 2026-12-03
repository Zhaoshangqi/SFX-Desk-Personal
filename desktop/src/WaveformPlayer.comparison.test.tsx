import { createRef, useState, type ComponentProps } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import CandidateAudition from "./CandidateAudition";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

function stubPlayback() {
  const ramps = vi.fn();
  vi.stubGlobal("AudioContext", class {
    state = "running";
    currentTime = 1;
    destination = {};
    createGain() { return { gain: { value: 0, setValueAtTime: vi.fn(), cancelScheduledValues: vi.fn(), linearRampToValueAtTime: ramps }, connect: vi.fn(), disconnect: vi.fn() }; }
    createMediaElementSource() { return { connect: vi.fn(), disconnect: vi.fn() }; }
    close() { return Promise.resolve(); }
  });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (this: HTMLMediaElement) {
    Object.defineProperty(this, "paused", { value: true, configurable: true });
  });
  const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    Object.defineProperty(this, "paused", { value: false, configurable: true });
    fireEvent.play(this); fireEvent.playing(this);
    return Promise.resolve();
  });
  return { play, ramps };
}

function setup() {
  const { play, ramps } = stubPlayback();
  const api = { toAssetUrl: (path: string) => path, request: vi.fn().mockResolvedValue({ token: "clip", previewPath: "E:/fixture/region.wav" }) } as unknown as DesktopApi;
  let props: ComponentProps<typeof WaveformPlayer> = {
    file: { id: 1, libraryId: "fixture", fileName: "a.wav", path: "E:/fixture/a.wav", extension: "wav", parentPath: "E:/fixture", sizeBytes: 10, score: null },
    preview: { path: "E:/fixture/preview.wav", sourceIdentity: "source-a", fileId: 1, duration: 2, channels: 1, peaks: [.5] },
    api, audioRef: createRef<HTMLAudioElement>(), onPlayed: vi.fn(), volume: .37, onVolumeChange: vi.fn(),
  };
  const view = () => <><div data-audition-controls><button type="button">Candidate control</button></div><WaveformPlayer {...props} /></>;
  const rendered = render(view());
  return { props, play, ramps, update(changes: Partial<typeof props>) { props = { ...props, ...changes }; rendered.rerender(view()); } };
}

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("updates the main route gain without replaying, changing volume, or rewriting the preview URL", async () => {
  const { props, play, ramps, update } = setup();
  update({ matchAuditionLevel: true });
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "播放" })));
  expect(ramps.mock.lastCall?.[0]).toBeCloseTo(10 ** (-18 / 20) / .5);
  update({ matchAuditionLevel: false });
  expect(ramps.mock.lastCall?.[0]).toBe(1);
  expect(play).toHaveBeenCalledOnce();
  expect(props.audioRef.current?.volume).toBe(.37);
  expect(props.audioRef.current?.getAttribute("src")).toBe("E:/fixture/preview.wav");
  expect(props.onVolumeChange).not.toHaveBeenCalled();
  expect(props.api.request).not.toHaveBeenCalled();
});

it("does not apply the full-file comparison gain to a region preview", async () => {
  const { play, ramps, update } = setup();
  update({ matchAuditionLevel: true });
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: ".1" } });
  await waitFor(() => expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled());
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "播放选区" })));
  expect(ramps.mock.lastCall?.[0]).toBe(1);
  expect(play.mock.contexts).toEqual([screen.getByLabelText("选区音频预览")]);
});

it("changes gain on an already playing main preview after seeking", async () => {
  const { props, play, ramps, update } = setup();
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "播放" })));
  const waveform = screen.getByLabelText("音频波形");
  waveform.setPointerCapture = vi.fn(); waveform.hasPointerCapture = vi.fn().mockReturnValue(false);
  waveform.getBoundingClientRect = () => new DOMRect(0, 0, 100, 60);
  fireEvent.pointerDown(waveform, { button: 0, clientX: 20 });
  fireEvent.pointerUp(waveform, { clientX: 20 });
  expect(props.audioRef.current?.currentTime).toBeCloseTo(.4);
  update({ matchAuditionLevel: true });
  expect(ramps.mock.lastCall?.[0]).toBeCloseTo(10 ** (-18 / 20) / .5);
  expect(play).toHaveBeenCalledOnce();
});

it("does not let WaveformPlayer capture Space from comparison controls", async () => {
  const { play } = setup();
  const control = screen.getByRole("button", { name: "Candidate control" });
  expect(fireEvent.keyDown(control, { key: " ", code: "Space" })).toBe(true);
  expect(play).not.toHaveBeenCalled();
});

it("lets a quick switch replace a pending autoplay without playing both candidates", async () => {
  const { play } = stubPlayback();
  const candidates = [1, 2].map((id) => ({ id, libraryId: "fixture", fileName: `${id}.wav`, path: `E:/fixture/${id}.wav`, extension: "wav", parentPath: "E:/fixture", sizeBytes: 10, score: null }));
  const audioRef = createRef<HTMLAudioElement>();
  const api = { toAssetUrl: (path: string) => path } as DesktopApi;
  function Host() {
    const [selection, select] = useState<{ id: number; signal: number } | null>(null);
    const file = candidates.find((candidate) => candidate.id === selection?.id);
    return <><CandidateAudition candidates={candidates} candidateToAdd={null} selectedCandidateId={selection?.id ?? null} levelMatch
      onCandidatesChange={() => {}} onLevelMatchChange={() => {}} onAudition={({ id }) => select((previous) => ({ id, signal: (previous?.signal ?? 0) + 1 }))} />
      {file && selection ? <WaveformPlayer key={file.id} file={file} api={api} audioRef={audioRef} onPlayed={() => {}}
        autoPlaySignal={selection.signal} matchAuditionLevel preview={{ path: file.path, duration: 1, peaks: [.5], fileId: file.id }} /> : null}</>;
  }
  const { container } = render(<Host />);
  const a = screen.getByRole("button", { name: "试听 A：1.wav" });
  const b = screen.getByRole("button", { name: "试听 B：2.wav" });
  fireEvent.click(a);
  const stale = audioRef.current!;
  fireEvent.keyDown(a, { key: "ArrowRight" });
  const current = audioRef.current!;
  expect(current).not.toBe(stale);
  expect(b).toHaveAttribute("aria-pressed", "true");
  await act(async () => { fireEvent.canPlay(stale); fireEvent.canPlay(current); fireEvent.canPlay(current); });
  expect(play.mock.contexts).toEqual([current]);
  expect(stale.paused).toBe(true);
  expect(container.querySelectorAll('audio[aria-label="音频预览"]')).toHaveLength(1);
  fireEvent.click(a);
  const switched = audioRef.current!;
  expect(current.paused).toBe(true);
  await act(async () => fireEvent.canPlay(switched));
  expect(play.mock.contexts).toEqual([current, switched]);
});
