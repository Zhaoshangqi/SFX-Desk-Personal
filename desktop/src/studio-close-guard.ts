import { isTauri } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";

interface CloseGuardOptions {
  save(): Promise<unknown>;
  onBusy(busy: boolean): void;
  onError(message: string): void;
  onReady?(): void;
  timeoutMs?: number;
}

export function installStudioCloseGuard({ save, onBusy, onError, onReady, timeoutMs = 10000 }: CloseGuardOptions) {
  let disposed = false;
  let busy = false;
  let unlisten: (() => void) | undefined;
  let registering: Promise<void> | undefined;
  const nativeWindow = isTauri() ? getCurrentWindow() : null;
  const bounded = async <Result,>(operation: Promise<Result>): Promise<Result> => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      return await Promise.race([operation, new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error("操作超时，请重试；窗口和修改仍保留")), timeoutMs);
      })]);
    } finally { clearTimeout(timer); }
  };
  const close = async () => {
    if (disposed || busy || !nativeWindow || !unlisten) return;
    busy = true;
    onBusy(true);
    onError("");
    try {
      await bounded(save());
      if (!disposed) await bounded(nativeWindow.destroy());
    } catch (reason) {
      if (!disposed) onError(`关闭失败：${String(reason)}。请重试保存并关闭。`);
    } finally {
      busy = false;
      if (!disposed) onBusy(false);
    }
  };
  const register = () => {
    if (registering) return registering;
    registering = (async () => {
      if (!nativeWindow) { if (!disposed) onReady?.(); return; }
      let abandoned = false;
      try {
        await bounded(nativeWindow.onCloseRequested((event) => {
          event.preventDefault();
          return close();
        }).then((stop) => {
          if (disposed || abandoned) stop();
          else { unlisten = stop; onReady?.(); }
        }));
      } catch (reason) {
        abandoned = true;
        if (!disposed) onError(`关闭保护未就绪，编辑已禁用：${String(reason)}`);
      }
    })().finally(() => { registering = undefined; });
    return registering;
  };
  void register();
  return {
    retry: async () => { if (!unlisten) await register(); else await close(); },
    dispose: () => { disposed = true; unlisten?.(); unlisten = undefined; },
  };
}
