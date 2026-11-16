import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ReferenceAudition from "./ReferenceAudition";
import type { DesktopApi } from "./lib/backend";
import type { ReferenceJob } from "./contracts";
import type { ScheduledRequest } from "./lib/request-scheduling";

const job: ReferenceJob = { id: "reference-job", state: "completed", reference: { version: 1, fileName: "reference.wav", durationSeconds: 1, sha256: "a".repeat(64), modelSha256: "b".repeat(64), embeddingSpaceId: "clap-lora-v3", preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1", embedding: [1, ...Array(511).fill(0)] } };
const preview = { version: 1, jobId: job.id, path: "E:\\cache\\reference.wav", durationSeconds: 1, sampleRate: 48000, channels: 2, frames: 48000, peaks: [.1, .5, .2], sourceSha256: job.reference!.sha256, previewPolicy: "reference-first-stream-stereo-48000-pcm16-listening-ffmpeg-v1" };
function deferred<Result>() { let resolve!: (result: Result) => void; let reject!: (reason: unknown) => void; const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; }); return { resolve, reject, promise }; }
function harness(promise: Promise<unknown> = Promise.resolve(preview)) {
  const cancel = vi.fn().mockResolvedValue({ scope: "reference_preview", generation: 1, status: "requested" });
  const scheduledRequest = vi.fn(() => Object.assign(promise, { cancel }) as ScheduledRequest<unknown>);
  const api = { scheduledRequest, toAssetUrl: vi.fn((path: string) => `asset://localhost/${path}`), request: vi.fn() } as unknown as DesktopApi;
  return { api, scheduledRequest, cancel };
}
async function prepare() { await act(async () => { fireEvent.click(screen.getByRole("button", { name: "准备参考试听" })); }); }
beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

it("does not request or play automatically and uses only the reference_preview lane", async () => {
  const { api, scheduledRequest } = harness(); const playing = vi.fn(); render(<ReferenceAudition api={api} job={job} onPreviewPlay={playing} />);
  expect(scheduledRequest).not.toHaveBeenCalled(); await prepare();
  expect(scheduledRequest).toHaveBeenCalledExactlyOnceWith("preview_external_reference", { job_id: job.id }, "reference_preview");
  expect(api.request).not.toHaveBeenCalled(); expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled(); expect(playing).not.toHaveBeenCalled();
  expect(screen.getByLabelText("参考试听波形")).toBeInTheDocument();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); });
  expect(playing).not.toHaveBeenCalled(); fireEvent.playing(screen.getByLabelText("参考音频试听")); expect(playing).toHaveBeenCalledOnce();
});
it.each([{ jobId: "foreign" }, { sourceSha256: "b".repeat(64) }, { channels: 1 }, { sampleRate: 44100 }, { frames: 1 }, { durationSeconds: NaN }, { peaks: [Infinity] }, { peaks: Array(601).fill(.5) }, { previewPolicy: "mono-clap" }, { path: "https://example.org/audio.wav" }])("rejects mismatched preview metadata without invalidating the vector: %j", async (override) => {
  const { api } = harness(Promise.resolve({ ...preview, ...override })); render(<ReferenceAudition api={api} job={job} />); await prepare();
  expect(screen.getByRole("alert")).toBeInTheDocument(); expect(screen.queryByRole("button", { name: "播放参考试听" })).not.toBeInTheDocument(); expect(api.toAssetUrl).not.toHaveBeenCalled();
  expect(job.reference?.sha256).toBe("a".repeat(64));
});
it.each(["close", "api", "job", "stop"])("cancels a pending decode on %s and ignores its late response", async (disposal) => {
  const pending = deferred<unknown>(); const { api, cancel } = harness(pending.promise); const playing = vi.fn();
  const view = render(<ReferenceAudition api={api} job={job} onPreviewPlay={playing} />); await prepare();
  if (disposal === "close") view.unmount();
  if (disposal === "api") view.rerender(<ReferenceAudition api={harness().api} job={job} />);
  if (disposal === "job") view.rerender(<ReferenceAudition api={api} job={{ ...job, id: "new-job" }} />);
  if (disposal === "stop") view.rerender(<ReferenceAudition api={api} job={job} stopSignal={1} />);
  await act(async () => { pending.resolve(preview); }); expect(cancel).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button", { name: "播放参考试听" })).not.toBeInTheDocument(); expect(playing).not.toHaveBeenCalled(); expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
});
it.each(["close", "stop"])("stops a late play promise on %s and never announces stale playback", async (disposal) => {
  const playing = vi.fn(); const { api } = harness(); const pending = deferred<void>(); vi.mocked(HTMLMediaElement.prototype.play).mockReturnValue(pending.promise);
  const view = render(<ReferenceAudition api={api} job={job} onPreviewPlay={playing} />); await prepare();
  fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); const audio = screen.getByLabelText("参考音频试听");
  if (disposal === "close") view.unmount(); else view.rerender(<ReferenceAudition api={api} job={job} stopSignal={1} onPreviewPlay={playing} />);
  vi.mocked(HTMLMediaElement.prototype.pause).mockClear(); await act(async () => { pending.resolve(); }); fireEvent.playing(audio);
  expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled(); expect(playing).not.toHaveBeenCalled();
});
it("keeps audition errors separate and surfaces failed cancellation", async () => {
  const pending = deferred<unknown>(); const { api, cancel } = harness(pending.promise); cancel.mockRejectedValue(new Error("cancel refused"));
  render(<ReferenceAudition api={api} job={job} />); await prepare();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "取消试听准备" })); });
  expect(screen.getByRole("alert")).toHaveTextContent("cancel refused"); expect(job.state).toBe("completed");
});
it("rejects the one-hour sentinel instead of publishing playable extra frames", async () => {
  const longJob = { ...job, reference: { ...job.reference!, durationSeconds: 3600 } };
  const { api } = harness(Promise.resolve({ ...preview, frames: 3600 * 48000 + 1, durationSeconds: 3600 + 1 / 48000 }));
  render(<ReferenceAudition api={api} job={longJob} />); await prepare();
  expect(screen.getByRole("alert")).toBeInTheDocument(); expect(api.toAssetUrl).not.toHaveBeenCalled(); expect(longJob.state).toBe("completed");
});
it("disposal clears a pending play deadline and pauses even a response later than the deadline", async () => {
  vi.useFakeTimers(); const pending = deferred<void>(); vi.mocked(HTMLMediaElement.prototype.play).mockReturnValue(pending.promise);
  const { api } = harness(); const playing = vi.fn(); const view = render(<ReferenceAudition api={api} job={job} onPreviewPlay={playing} />); await prepare();
  fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); view.unmount();
  await act(async () => { await vi.advanceTimersByTimeAsync(0); }); expect(vi.getTimerCount()).toBe(0);
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); }); vi.mocked(HTMLMediaElement.prototype.pause).mockClear();
  await act(async () => { pending.resolve(); }); expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled(); expect(playing).not.toHaveBeenCalled();
});
