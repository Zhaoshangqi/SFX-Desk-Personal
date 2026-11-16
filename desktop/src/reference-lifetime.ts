import type { DesktopApi } from "./lib/backend";
import type { ReferenceJob } from "./contracts";

export function referenceDeadline<Result>(promise: Promise<Result>, signal?: AbortSignal, timeoutMs = 30000): Promise<Result> {
  return new Promise((resolve, reject) => {
    let finish: ((success: boolean, value: unknown) => void) | undefined = (success, value) => {
      finish = undefined;
      clearTimeout(timer);
      signal?.removeEventListener("abort", abort);
      if (success) resolve(value as Result); else reject(value);
    };
    const abort = () => finish?.(false, new DOMException("Reference operation aborted", "AbortError"));
    const timer = setTimeout(() => finish?.(false, new Error("Reference operation timed out")), timeoutMs);
    signal?.addEventListener("abort", abort, { once: true });
    void promise.then((result) => finish?.(true, result), (reason: unknown) => finish?.(false, reason));
    if (signal?.aborted) abort();
  });
}

export const terminalReference = (job: ReferenceJob) => ["completed", "failed", "cancelled"].includes(job.state);

function ownJob(value: ReferenceJob, expectedId: string): ReferenceJob {
  if (!value || value.id !== expectedId || !["queued", "running", "cancelling", "completed", "failed", "cancelled"].includes(value.state)) throw new Error("Reference cleanup returned a different or invalid job");
  return value;
}

export function referenceRetirement(request: NonNullable<DesktopApi["request"]>, resource: { token?: string; job?: ReferenceJob }): () => Promise<void> {
  let released = !resource.token;
  let current = resource.job;
  let cancelled = false;
  return async () => {
    const deadline = Date.now() + 30000;
    const remaining = () => { const milliseconds = deadline - Date.now(); if (milliseconds <= 0) throw new Error("Reference cleanup timed out waiting for terminal status"); return milliseconds; };
    const call = <Result>(method: string, params: Record<string, unknown>) => {
      const timeoutMs = remaining();
      return referenceDeadline(request<Result>(method, params), undefined, timeoutMs);
    };
    if (!released) {
      const receipt = await call<{ token?: string; released: boolean; pending: boolean; jobId?: string }>("release_reference_upload", { token: resource.token });
      if (!receipt || receipt.token !== undefined && receipt.token !== resource.token || typeof receipt.released !== "boolean" || typeof receipt.pending !== "boolean") throw new Error("Reference cleanup receipt is invalid");
      if (!receipt.pending) {
        if (!receipt.released) throw new Error("Reference cleanup release was not confirmed");
        released = true; current = undefined; return;
      }
      if (typeof receipt.jobId !== "string" || !/^[A-Za-z0-9_-]{1,256}$/.test(receipt.jobId) || current && current.id !== receipt.jobId) throw new Error("Reference cleanup did not identify its own job");
      released = true;
      current = { id: receipt.jobId, state: "running" };
    }
    if (!current || terminalReference(current)) return;
    if (!cancelled) {
      current = ownJob(await call<ReferenceJob>("cancel_external_reference", { job_id: current.id }), current.id);
      if (!terminalReference(current) && current.cancelRequested !== true) throw new Error("Reference cleanup cancellation was not confirmed");
      cancelled = true;
    }
    while (!terminalReference(current)) {
      await new Promise<void>((resolve) => setTimeout(resolve, Math.min(250, remaining())));
      current = ownJob(await call<ReferenceJob>("external_reference_status", { job_id: current.id }), current.id);
    }
  };
}

export function releaseReferenceToken(request: NonNullable<DesktopApi["request"]>, token: string): Promise<void> {
  return referenceRetirement(request, { token })();
}
