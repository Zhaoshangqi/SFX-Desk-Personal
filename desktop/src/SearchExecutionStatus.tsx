import type { SearchResponse } from './contracts';

const reasons: Record<string, string> = {
  index_unavailable: '索引未就绪、正在更新或忙碌',
  index_error: '快速索引不可用',
  empty_scope_candidates: '当前范围没有快速候选',
  invalid_candidates: '快速候选校验未通过',
  small_scope: '小范围直接精确计算',
};

export default function SearchExecutionStatus({ approximate, execution }: { approximate?: boolean; execution?: SearchResponse['searchExecution'] }) {
  if (approximate) return <div className="retrieval-status" role="status" aria-label="搜索执行方式">快速近似 · 计数和分类仅针对本次候选，不是全库命中总数；可能漏检，可切换“完整搜索”核对。</div>;
  if (!execution) return null;
  return <div className="retrieval-status" role="status" aria-label="搜索执行方式">{execution.fallbackReason === 'small_scope' ? '完整搜索' : '已回退完整搜索'} · {reasons[execution.fallbackReason || ''] || '完整计算'}；本次未使用近似候选。</div>;
}
