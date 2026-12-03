import type { AudioFileRecord } from "./contracts";
import type { NativeTransferOperation } from "./lib/backend";

export type QuickMode = "keyword" | "hybrid";
export type QuickPin = { query: string; mode: QuickMode };
export const PIN_LIMIT = 6;
export const PIN_KEY = "sfx-desk.quick-search.pins.v1";

export function searchInput(query: string, mode: QuickMode) {
  const text = query.trim();
  return text ? { query: text, mode, limit: 60 } : null;
}

export function samePin(a: QuickPin, b: QuickPin) {
  return a.query === b.query && a.mode === b.mode;
}

export function addPin(pins: QuickPin[], value: QuickPin): QuickPin[] {
  const pin = { query: value.query.trim(), mode: value.mode };
  return !pin.query || pins.length >= PIN_LIMIT || pins.some((item) => samePin(item, pin)) ? pins : [...pins, pin];
}

export function readPins(raw: string | null): QuickPin[] {
  const pins: QuickPin[] = [];
  try {
    const parsed: unknown = JSON.parse(raw ?? "[]");
    if (!Array.isArray(parsed)) return pins;
    let valid = pins;
    for (const item of parsed) {
      if (typeof item?.query === "string" && (item.mode === "keyword" || item.mode === "hybrid")) valid = addPin(valid, item);
      if (valid.length === PIN_LIMIT) break;
    }
    return valid;
  } catch { return pins; }
}

type Lane = "search" | "preview";
type Operation<Result> = Promise<Result> & { cancel?: () => Promise<unknown> };
type Ticket = { cancel?: () => Promise<unknown> };

export class QuickRequests {
  private pending = new Map<Lane, Ticket>();

  run<Result>(lane: Lane, start: () => Operation<Result>, accept: (result: Result) => void, fail: (error: unknown) => void) {
    this.cancel(lane);
    let operation: Operation<Result>;
    try { operation = start(); }
    catch (error) { fail(error); return; }
    this.pending.set(lane, operation);
    const finish = (settle: () => void) => {
      if (this.pending.get(lane) !== operation) return;
      this.pending.delete(lane);
      settle();
    };
    void operation.then((result) => finish(() => accept(result)), (error) => finish(() => fail(error)));
  }

  cancel(lane: Lane) {
    const operation = this.pending.get(lane);
    this.pending.delete(lane);
    void operation?.cancel?.().catch(() => undefined);
  }

  clear() {
    this.cancel("search");
    this.cancel("preview");
  }
}

export function stepResult(index: number, direction: -1 | 1, count: number) {
  if (!count) return -1;
  if (index < 0) return direction === 1 ? 0 : count - 1;
  return Math.min(count - 1, Math.max(0, index + direction));
}

export function isDragMovement(origin: { x: number; y: number }, pointer: { x: number; y: number; buttons: number }) {
  return (pointer.buttons & 1) === 1 && Math.hypot(pointer.x - origin.x, pointer.y - origin.y) >= 5;
}

export function startWholeFileDrag(
  transfer: ((fileIds: number[], clipboard: boolean) => NativeTransferOperation) | undefined,
  file: Pick<AudioFileRecord, "id" | "available">,
) {
  if (file.available === false) throw new Error("Audio file is offline");
  if (!transfer) throw new Error("Native file drag is unavailable");
  return transfer([file.id], false);
}
