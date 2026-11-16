import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import WaveformThumbnail from "./WaveformThumbnail";
import type { DesktopApi } from "./lib/backend";

const file = { id: 1, libraryId: "qa", fileName: "metal.wav", path: "E:\\qa\\metal.wav", parentPath: "E:\\qa", extension: "wav", sizeBytes: 40, score: null };
const value = { fileId: 1, sourceIdentity: "a".repeat(64), peaks: [.1, .8, .2], duration: 1, channels: 2, sampleRate: 48000 };
let observers: { callback: IntersectionObserverCallback; element?: Element; disconnect: () => void }[];
beforeEach(() => {
  observers = []; vi.useFakeTimers();
  vi.stubGlobal("IntersectionObserver", class {
    entry: typeof observers[number];
    constructor(callback: IntersectionObserverCallback) { this.entry = { callback, disconnect: vi.fn() }; observers.push(this.entry); }
    observe(element: Element) { this.entry.element = element; }
    disconnect() { this.entry.disconnect(); }
  });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
const intersect = (index: number, visible: boolean) => act(() => observers[index].callback([{ target: observers[index].element, isIntersecting: visible }] as IntersectionObserverEntry[], {} as IntersectionObserver));
const flush = async () => { await act(async () => { await vi.advanceTimersByTimeAsync(100); }); };

it("does not read offscreen rows, then renders genuine bounded peaks without an audio element", async () => {
  const request = vi.fn().mockResolvedValue(value);
  const parent = vi.fn();
  const { container } = render(<button onClick={parent}><WaveformThumbnail api={{ request } as unknown as DesktopApi} file={file} root={{ current: null }} /></button>);
  await flush(); expect(request).not.toHaveBeenCalled();
  intersect(0, true); await flush();
  expect(request).toHaveBeenCalledExactlyOnceWith("waveform_thumbnail", { file_id: 1 });
  expect(screen.getByLabelText("波形 metal.wav")).toHaveAttribute("data-state", "ready");
  expect(container.querySelector("svg path")?.getAttribute("d")).toContain("M");
  expect(container.querySelector("audio")).toBeNull();
  fireEvent.click(screen.getByLabelText("波形 metal.wav"));
  expect(parent).toHaveBeenCalledTimes(1);
});

it("cancels offscreen loading and does not draw a late waveform for a different row", async () => {
  let finish!: (value: unknown) => void;
  const cancel = vi.fn().mockResolvedValue({ status: "requested" });
  const request = Object.assign(new Promise((resolve) => { finish = resolve; }), { cancel });
  const api = { scheduledRequest: vi.fn().mockReturnValue(request) } as unknown as DesktopApi;
  const view = render(<WaveformThumbnail api={api} file={file} root={{ current: null }} />);
  intersect(0, true); await flush();
  intersect(0, false); expect(cancel).toHaveBeenCalledTimes(1);
  view.rerender(<WaveformThumbnail api={api} file={{ ...file, id: 2, fileName: "cloth.wav" }} root={{ current: null }} />);
  await act(async () => finish(value));
  expect(screen.getByLabelText("波形 cloth.wav")).not.toHaveAttribute("data-state", "ready");
  expect(observers[0].disconnect).toHaveBeenCalled();
});

it("reports unavailable files without inventing a waveform or blocking the row", async () => {
  const request = vi.fn().mockRejectedValue(new Error("source offline"));
  render(<WaveformThumbnail api={{ request } as unknown as DesktopApi} file={file} root={{ current: null }} />);
  intersect(0, true); await flush();
  expect(screen.getByLabelText("波形 metal.wav")).toHaveAttribute("data-state", "error");
  expect(screen.getByTitle(/source offline/)).toBeVisible();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
