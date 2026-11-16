export type RequestScope = "search" | "preview" | "batch" | "reference_preview" | "thumbnail";
export interface RequestScheduling { scope: RequestScope; generation: number; owner?: string }
export interface CancellationReceipt extends RequestScheduling {
  status: "cancelled" | "requested" | "committed" | "not_found";
}
export type ScheduledRequest<Result> = Promise<Result> & { cancel(): Promise<CancellationReceipt> };
export type OwnedRequest<Result> = Promise<Result> & { cancel?: () => Promise<CancellationReceipt> };
type Invoke = <Result>(command: string, params: Record<string, unknown>) => Promise<Result>;

export function isRequestCancelled(reason: unknown): boolean {
  return typeof reason === "object" && reason !== null && "code" in reason && reason.code === "request_cancelled";
}

export function requestError(reason: unknown): Error & { code?: string } {
  if (reason instanceof Error) return reason;
  const error = new Error(typeof reason === "object" && reason && "message" in reason ? String(reason.message) : String(reason));
  return typeof reason === "object" && reason && "code" in reason ? Object.assign(error, { code: String(reason.code) }) : error;
}

export function scheduleRequest<Result>(invoke: Invoke, method: string, params: Record<string, unknown>, scope: RequestScope, owner?: string): ScheduledRequest<Result> {
  if (owner !== undefined && (typeof owner !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(owner))) throw new Error("Invalid scheduling owner");
  let cancelled = false;
  let cancellation: Promise<CancellationReceipt> | undefined;
  const reservation = invoke<RequestScheduling>("reserve_worker_request", { scope, ...(owner === undefined ? {} : { owner }) }).then((token) => {
    if (!token || typeof token !== "object" || Array.isArray(token) || token.owner !== owner || token.scope !== scope || !Number.isSafeInteger(token.generation) || token.generation < 1) throw Object.assign(new Error("后台未返回本结果栏的有效请求归属，请使用配套版本"), { code: "request_owner_mismatch" });
    return token;
  });
  const operation = reservation.then((scheduling) => {
    if (cancelled) throw Object.assign(new Error("Request cancelled before submission"), { code: "request_cancelled" });
    return invoke<Result>("worker_request", { method, params, scheduling });
  }).catch((reason: unknown) => { throw requestError(reason); });
  return Object.assign(operation, {
    cancel() {
      cancelled = true;
      if (!cancellation) {
        cancellation = reservation.then((scheduling) => invoke<CancellationReceipt>("cancel_worker_request", { scheduling }).then((receipt) => {
          if (!receipt || receipt.owner !== scheduling.owner || receipt.scope !== scheduling.scope || receipt.generation !== scheduling.generation || !["cancelled", "requested", "committed", "not_found"].includes(receipt.status)) throw Object.assign(new Error("取消回执不属于本请求"), { code: "request_owner_mismatch" });
          return receipt;
        }))
          .catch((reason: unknown) => { throw requestError(reason); });
        void cancellation.catch((reason: unknown) => console.error("Worker request cancellation failed", reason));
      }
      return cancellation;
    },
  });
}
