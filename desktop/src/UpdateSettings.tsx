import { useRef, useState } from "react";
import "./styles/update-settings.css";

export interface UpdateCheck {
  current: string;
  state: "current" | "notConfigured" | "manual" | "available";
  version?: string;
  bytes?: number;
  notes?: string;
}

export interface UpdateProgress { bytes: number; total: number }

export interface UpdateClient {
  version(): Promise<string>;
  check(): Promise<UpdateCheck>;
  download(onProgress: (progress: UpdateProgress) => void): Promise<void>;
  restart(): Promise<void>;
}

export function UpdateSettings({ client, canRestart, beforeRestart }: {
  client: UpdateClient; canRestart: boolean; beforeRestart(): Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [current, setCurrent] = useState("");
  const [update, setUpdate] = useState<UpdateCheck>();
  const [phase, setPhase] = useState<"idle" | "checking" | "downloading" | "ready" | "restarting">("idle");
  const [progress, setProgress] = useState<UpdateProgress>();
  const [error, setError] = useState("");
  const active = useRef(false);

  const run = async (kind: "checking" | "downloading" | "restarting", action: () => Promise<void>, success: typeof phase, retry: typeof phase) => {
    if (active.current) return;
    active.current = true;
    setError("");
    setPhase(kind);
    try {
      await action();
      setPhase(success);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setPhase(retry);
    } finally {
      active.current = false;
    }
  };

  const check = () => void run("checking", async () => {
    setUpdate(undefined);
    const result = await client.check();
    setCurrent(result.current);
    setUpdate(result);
  }, "idle", "idle");
  const download = () => void run("downloading", async () => {
    setProgress(undefined);
    await client.download(setProgress);
  }, "ready", "idle");
  const restart = () => {
    if (!canRestart) return;
    void run("restarting", async () => {
      await beforeRestart();
      await client.restart();
    }, "restarting", "ready");
  };

  return <>
    <button type="button" className="quiet-button update-about" aria-label="关于和更新" title="关于和更新" onClick={() => {
      dialog.current?.showModal();
      void client.version().then(setCurrent).catch(() => {});
    }}>ⓘ</button>
    <dialog ref={dialog} className="update-dialog" aria-labelledby="update-heading" onCancel={(event) => {
      if (phase === "restarting") event.preventDefault();
    }}>
      <header className="update-dialog__header">
        <div>
          <h2 id="update-heading">SFX Desk Personal</h2>
          {current ? <p>当前版本 {current}</p> : null}
        </div>
        <button type="button" className="quiet-button" aria-label="关闭关于和更新" disabled={phase === "restarting"} onClick={() => dialog.current?.close()}>×</button>
      </header>
      {update?.version ? <p className="update-dialog__version">版本 {update.version}{update.bytes ? " · " + (update.bytes / 1048576).toFixed(1) + " MiB" : ""}</p> : null}
      {update?.notes ? <p className="update-dialog__notes">{update.notes}</p> : null}
      {update?.state === "manual" ? <p role="status">这个安装方式暂时没有可用的直达补丁。</p> : null}
      {update?.state === "notConfigured" ? <p role="status">此构建尚未启用在线更新。</p> : null}
      {update?.state === "current" ? <p role="status">已是最新版本。</p> : null}
      {phase === "downloading" ? <progress aria-label="更新下载进度" max={progress?.total || 1} value={progress?.bytes} /> : null}
      {phase === "ready" && !canRestart ? <p role="status">等待当前任务结束后重启。</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      <footer className="update-dialog__footer">
        {phase === "ready" || phase === "restarting"
          ? <button type="button" className="quiet-button" disabled={!canRestart || phase === "restarting"} onClick={restart}>{phase === "restarting" ? "正在重启…" : "更新并重启"}</button>
          : update?.state === "available"
            ? <button type="button" className="quiet-button" disabled={phase === "downloading"} onClick={download}>{phase === "downloading" ? "正在下载…" : "下载更新"}</button>
            : <button type="button" className="quiet-button" disabled={phase === "checking"} onClick={check}>{phase === "checking" ? "正在检查…" : "检查更新"}</button>}
      </footer>
    </dialog>
  </>;
}
