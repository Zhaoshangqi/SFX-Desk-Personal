import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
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

type Phase = "idle" | "checking" | "downloading" | "ready" | "restarting";
type Reminder = { version: string; until: number };

const reminderKey = "sfx-desk-update-reminder";
const reminderDelay = 60 * 60 * 1000;
const startupDelay = 10_000;
const reconnectDelay = 3_000;

function readReminder(): Reminder | undefined {
  try {
    const reminder: Partial<Reminder> | null = JSON.parse(localStorage.getItem(reminderKey) ?? "null");
    const now = Date.now();
    if (typeof reminder?.version === "string" && typeof reminder.until === "number" &&
        reminder.until > now && reminder.until <= now + reminderDelay) {
      return { version: reminder.version, until: reminder.until };
    }
  } catch {
    // The reminder still works for this session if storage is unavailable.
  }
}

export function UpdateSettings({ client, canRestart, beforeRestart, noticeHost }: {
  client: UpdateClient; canRestart: boolean; beforeRestart(): Promise<void>; noticeHost?: HTMLElement | null;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [update, setUpdate] = useState<UpdateCheck>();
  const [phase, setPhase] = useState<Phase>("idle");
  const [progress, setProgress] = useState<UpdateProgress>();
  const [error, setError] = useState("");
  const [noticeVersion, setNoticeVersion] = useState<string>();
  const [reminder, setReminder] = useState<Reminder | undefined>(readReminder);
  const active = useRef(false);
  const restartState = useRef({ canRestart, beforeRestart });
  const offeredVersion = update?.state === "available" ? update.version : undefined;
  const showNotice = offeredVersion && offeredVersion === noticeVersion && offeredVersion !== reminder?.version && !dialogOpen;

  useLayoutEffect(() => {
    restartState.current = { canRestart, beforeRestart };
  }, [canRestart, beforeRestart]);

  const run = async (kind: "checking" | "downloading" | "restarting", action: () => Promise<Phase>, retry: () => Phase, quiet = false) => {
    if (active.current) return;
    active.current = true;
    setError("");
    setPhase(kind);
    try {
      setPhase(await action());
    } catch (reason) {
      if (!quiet) setError(reason instanceof Error ? reason.message : String(reason));
      setPhase(retry());
    } finally {
      active.current = false;
    }
  };

  const check = (background = false) => void run("checking", async () => {
    setUpdate(undefined);
    const result = await client.check();
    setCurrent(result.current);
    setUpdate(result);
    if (background) setNoticeVersion(result.state === "available" ? result.version : undefined);
    return "idle";
  }, () => "idle", background);

  const checkInBackground = useEffectEvent(() => {
    if (phase === "idle" && !dialogOpen && !showNotice) check(true);
  });
  useEffect(() => {
    if (dialogOpen) return;
    const initial = window.setTimeout(checkInBackground, startupDelay);
    const periodic = window.setInterval(checkInBackground, reminderDelay);
    let reconnect: number | undefined;
    const checkOnReconnect = () => {
      window.clearTimeout(initial);
      window.clearTimeout(reconnect);
      reconnect = window.setTimeout(checkInBackground, reconnectDelay);
    };
    window.addEventListener("online", checkOnReconnect);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(periodic);
      window.clearTimeout(reconnect);
      window.removeEventListener("online", checkOnReconnect);
    };
  }, [client, dialogOpen]);

  useEffect(() => {
    if (!reminder) return;
    const timeout = window.setTimeout(() => setReminder(undefined), Math.max(0, reminder.until - Date.now()));
    return () => window.clearTimeout(timeout);
  }, [reminder]);

  const snooze = (version: string) => {
    const next = { version, until: Date.now() + reminderDelay };
    setReminder(next);
    try { localStorage.setItem(reminderKey, JSON.stringify(next)); } catch { /* Session-only reminder. */ }
  };

  async function finish(): Promise<Phase> {
    if (!restartState.current.canRestart) return "ready";
    setPhase("restarting");
    await restartState.current.beforeRestart();
    if (!restartState.current.canRestart) return "ready";
    await client.restart();
    return "restarting";
  }

  const restart = () => void run("restarting", finish, () => "ready");
  const download = (install = false) => {
    let verified = false;
    void run("downloading", async () => {
      setProgress(undefined);
      await client.download(setProgress);
      verified = true;
      return install ? finish() : "ready";
    }, () => verified ? "ready" : "idle");
  };

  const status = <>
    {phase === "downloading" ? <progress aria-label="更新下载进度" max={progress?.total || 1} value={progress?.bytes} /> : null}
    {phase === "ready" && !canRestart ? <p role="status">更新已下载，当前任务结束后可重启。</p> : null}
    {error ? <p role="alert">{error}</p> : null}
  </>;
  const size = update?.bytes ? (update.bytes / 1048576).toFixed(1) + " MiB" : "";
  const notice = showNotice ? <aside className="update-notice" aria-labelledby="update-notice-heading">
    <header className="update-notice__header">
      <h2 id="update-notice-heading" role="status">发现新版本 {offeredVersion}</h2>
      {size ? <span>{size}</span> : null}
    </header>
    <p className="update-notice__notes">{update?.notes || "此版本未提供更新说明。"}</p>
    {status}
    <footer className="update-notice__footer">
      <button type="button" className="quiet-button" disabled={phase === "downloading" || phase === "restarting"} onClick={() => snooze(offeredVersion)}>稍后提醒我</button>
      <button type="button" className="quiet-button update-notice__install"
        disabled={phase === "downloading" || phase === "restarting" || phase === "checking" || (phase === "ready" && !canRestart)}
        onClick={() => phase === "ready" ? restart() : download(true)}>
        {phase === "downloading" ? "正在下载…" : phase === "restarting" ? "正在重启…" : "安装并重启"}
      </button>
    </footer>
  </aside> : null;

  return <>
    {noticeHost ? createPortal(notice, noticeHost) : notice}
    <button type="button" className="quiet-button update-about" aria-label="关于和更新" title="关于和更新" onClick={() => {
      dialog.current?.showModal();
      setDialogOpen(true);
      void client.version().then(setCurrent).catch(() => {});
    }}>ⓘ</button>
    <dialog ref={dialog} className="update-dialog" aria-labelledby="update-heading" onClose={() => setDialogOpen(false)} onCancel={(event) => {
      if (phase === "restarting") event.preventDefault();
    }}>
      <header className="update-dialog__header">
        <div>
          <h2 id="update-heading">SFX Desk Personal</h2>
          {current ? <p>当前版本 {current}</p> : null}
        </div>
        <button type="button" className="quiet-button" aria-label="关闭关于和更新" disabled={phase === "restarting"} onClick={() => dialog.current?.close()}>×</button>
      </header>
      {update?.version ? <p className="update-dialog__version">版本 {update.version}{size ? " · " + size : ""}</p> : null}
      {update?.notes ? <p className="update-dialog__notes">{update.notes}</p> : null}
      {update?.state === "manual" ? <p role="status">这个安装方式暂时没有可用的直达补丁。</p> : null}
      {update?.state === "notConfigured" ? <p role="status">此构建尚未启用在线更新。</p> : null}
      {update?.state === "current" ? <p role="status">已是最新版本。</p> : null}
      {dialogOpen ? status : null}
      <footer className="update-dialog__footer">
        {phase === "ready" || phase === "restarting"
          ? <button type="button" className="quiet-button" disabled={!canRestart || phase === "restarting"} onClick={restart}>{phase === "restarting" ? "正在重启…" : "更新并重启"}</button>
          : update?.state === "available"
            ? <button type="button" className="quiet-button" disabled={phase === "downloading"} onClick={() => download()}>{phase === "downloading" ? "正在下载…" : "下载更新"}</button>
            : <button type="button" className="quiet-button" disabled={phase === "checking"} onClick={() => check()}>{phase === "checking" ? "正在检查…" : "检查更新"}</button>}
      </footer>
    </dialog>
  </>;
}
