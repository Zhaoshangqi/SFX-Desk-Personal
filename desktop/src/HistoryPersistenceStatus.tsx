import type { SearchHistorySummary } from "./contracts";

interface Props {
  summary?: SearchHistorySummary;
  retrying: boolean;
  retryError: string | null;
  onRetry?: () => void;
}

export function canRetrySearchHistory(summary?: SearchHistorySummary): boolean {
  return Boolean(summary && !summary.admissionClosed && (summary.failed > 0 || (summary.pending > 0 && !summary.projectorRunning)));
}

export default function HistoryPersistenceStatus({ summary, retrying, retryError, onRetry }: Props) {
  if (!summary || !(summary.pending || summary.failed || summary.diagnostic || summary.admissionClosed || retrying || retryError)) return null;
  const attention = Boolean(summary.failed || summary.diagnostic || summary.admissionClosed || retryError);

  return <div className={`history-persistence${attention ? " history-persistence--attention" : ""}`} role={attention ? "alert" : "status"} aria-label="搜索历史持久化状态" aria-atomic="true">
    <span>
      {summary.pending > 0 ? <span>搜索历史 {summary.pending} 条已持久化排队，等待写入历史（重启可恢复）</span> : null}
      {summary.failed > 0 ? <span>搜索历史 {summary.failed} 条写入失败，已保留，可重试</span> : null}
      {summary.pending > 0 && !summary.projectorRunning ? <span>历史写入器未运行</span> : null}
      {summary.admissionClosed ? <span>搜索历史暂不接受新记录</span> : null}
      {summary.diagnostic ? <span>搜索历史诊断异常：{summary.diagnostic}</span> : null}
      {retryError ? <span>{retryError}</span> : null}
    </span>
    {onRetry && (canRetrySearchHistory(summary) || retrying) ? <button type="button" className="quiet-button" disabled={retrying || summary.admissionClosed} onClick={onRetry}>{retrying ? "正在重试历史…" : "重试历史写入"}</button> : null}
  </div>;
}
