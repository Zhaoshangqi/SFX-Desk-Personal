import type { NativeTransferOperation, NativeTransferResult } from "./backend";

type Invoke = (method: string, params: Record<string, unknown>) => Promise<unknown>;
interface DragIntent { id: string }
interface ActiveTransfer {
  drag: boolean;
  cancelled: boolean;
  intent?: DragIntent;
  cancellation?: Promise<void>;
  cancellationError?: unknown;
}

const notStarted: NativeTransferResult = { status: "not_started", effect: 0 };
const cancelEvents = ["pointerup", "mouseup", "pointerdown", "mousedown", "blur", "pagehide"];

export class NativeTransfers {
  private active: ActiveTransfer | null = null;

  constructor(private invoke: Invoke, private events: Window) {}

  private cancel(current: ActiveTransfer) {
    if (this.active !== current || !current.drag) return;
    current.cancelled = true;
    if (!current.intent || current.cancellation) return;
    current.cancellation = Promise.resolve();
    try {
      current.cancellation = this.invoke("cancel_transfer_intent", { intent: current.intent })
        .then(() => undefined, (reason) => { current.cancellationError = reason; });
    } catch (reason) { current.cancellationError = reason; }
  }

  cancelPending = () => { if (this.active) this.cancel(this.active); };

  transfer(method: "transfer_files" | "transfer_clip", params: Record<string, unknown>): NativeTransferOperation {
    if (this.active) return Promise.resolve(notStarted);
    const current: ActiveTransfer = { drag: params.clipboard !== true, cancelled: false };
    this.active = current;
    const cancel = () => this.cancel(current);
    return Object.assign(this.perform(method, params, current, cancel), { cancelBeforeStart: cancel });
  }

  private async perform(method: string, params: Record<string, unknown>, current: ActiveTransfer, cancel: () => void): Promise<NativeTransferResult | void> {
    const keydown = (event: KeyboardEvent) => { if (event.key === "Escape") cancel(); };
    let deadline: ReturnType<typeof setTimeout> | undefined;
    if (current.drag) {
      for (const name of cancelEvents) this.events.addEventListener(name, cancel, true);
      this.events.addEventListener("keydown", keydown, true);
      deadline = setTimeout(cancel, 2000);
    }
    try {
      if (current.drag) {
        const intent = await this.invoke("create_transfer_intent", {}) as DragIntent | undefined;
        if (!intent || typeof intent.id !== "string" || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(intent.id)) throw new Error("原生拖放令牌无效，请重新拖动");
        current.intent = intent;
        if (current.cancelled) { cancel(); await current.cancellation; return notStarted; }
      }
      const result = await this.invoke(method, current.intent ? { ...params, dragIntent: current.intent } : params) as NativeTransferResult | undefined;
      await current.cancellation;
      if (current.cancellationError && (!result || !["not_started", "cancelled", "dropped"].includes(result.status))) {
        throw new Error(`撤销拖放请求失败，未确认取消：${String(current.cancellationError)}`);
      }
      return result;
    } finally {
      clearTimeout(deadline);
      for (const name of cancelEvents) this.events.removeEventListener(name, cancel, true);
      this.events.removeEventListener("keydown", keydown, true);
      if (this.active === current) this.active = null;
    }
  }
}
