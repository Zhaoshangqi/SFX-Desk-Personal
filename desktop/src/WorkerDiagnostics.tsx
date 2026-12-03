import { useCallback, useEffect, useRef, useState } from "react";
import type { DesktopApi } from "./lib/backend";
import { requestError } from "./lib/request-scheduling";
import type { NativeDiagnostics } from "./native-diagnostics";
import "./styles/worker-diagnostics.css";

const failures: Record<string, string> = {
  worker_runtime_missing: "后台运行文件缺失",
  worker_runtime_unreadable: "后台运行文件不可读",
  worker_start_failed: "后台启动或握手失败",
  worker_disconnected: "后台连接已中断",
  worker_restart_limited: "后台启动次数已达上限",
};
const states: Record<string, string> = { ready: "后台已就绪", starting: "后台启动中", idle: "后台尚未启动", unavailable: "后台不可用", failed: "后台启动失败", disconnected: "后台连接已中断" };

export default function WorkerDiagnostics({ api }: { api: DesktopApi }) {
  const [report, setReport] = useState<NativeDiagnostics | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState("");
  const generation = useRef(0);
  const pending = useRef(false);

  const refresh = useCallback(async () => {
    if (!api.diagnostics || pending.current) return;
    const epoch = generation.current;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const value = await api.diagnostics();
      if (epoch === generation.current) setReport(value);
    } catch (reason) {
      if (epoch === generation.current) setError(requestError(reason).message);
    } finally {
      if (epoch === generation.current) { pending.current = false; setBusy(false); }
    }
  }, [api]);

  useEffect(() => {
    pending.current = false;
    setReport(null);
    setReceipt("");
    void refresh();
    return () => { generation.current++; pending.current = false; };
  }, [refresh]);

  async function exportReport() {
    if (!api.chooseDiagnosticDirectory || !api.exportDiagnostics || pending.current) return;
    const epoch = generation.current;
    pending.current = true;
    setBusy(true);
    setError("");
    setReceipt("");
    try {
      const directory = await api.chooseDiagnosticDirectory();
      if (!directory || epoch !== generation.current) return;
      const result = await api.exportDiagnostics(directory);
      if (epoch === generation.current) setReceipt(`已导出：${result.path}`);
    } catch (reason) {
      if (epoch === generation.current) setError(requestError(reason).message);
    } finally {
      if (epoch === generation.current) { pending.current = false; setBusy(false); }
    }
  }

  if (!api.diagnostics) return null;
  const worker = report?.worker;
  const state = worker?.currentFailureCode ? failures[worker.currentFailureCode] ?? "后台状态异常" : worker ? states[worker.state] ?? "后台状态未知" : "正在读取后台状态";
  return <div className="worker-diagnostics" aria-label="后台诊断" aria-busy={busy}>
    <div className="worker-diagnostics-toolbar">
      <h3>后台诊断</h3>
      <button type="button" disabled={busy} aria-label="刷新后台诊断" title="刷新后台诊断" onClick={() => void refresh()}>↻</button>
      <button type="button" disabled={busy || !api.exportDiagnostics || !api.chooseDiagnosticDirectory} onClick={() => void exportReport()}>导出诊断</button>
    </div>
    <div role="status" aria-label="后台运行状态">
      <strong>{state}</strong>
      {worker ? <span> · 最近一分钟启动 {worker.recentStarts} 次{worker.restartLimited ? " · 启动限流中" : ""}</span> : null}
      {worker?.state === "ready" && worker.lastFailureCode ? <p>最近故障：{failures[worker.lastFailureCode] ?? "后台异常"}</p> : null}
    </div>
    {error ? <p role="alert">{error}</p> : null}
    {receipt ? <p role="status" className="diagnostic-receipt">{receipt}</p> : null}
  </div>;
}
