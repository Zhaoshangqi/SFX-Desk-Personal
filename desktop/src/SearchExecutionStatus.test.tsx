import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import SearchExecutionStatus from './SearchExecutionStatus';
import RetrievalPolicyControls from './RetrievalPolicyControls';
import { normalizeRetrievalPolicy, retrievalDraftFromPolicy, retrievalPolicyFromDraft } from './search-model';

afterEach(cleanup);

it('offers complete strategies without an approximate search option', () => {
  render(<RetrievalPolicyControls draft={{ mode: 'focused', threshold: '' }} keywordOnly={false} browsing={false} onChange={() => {}} />);
  expect(screen.queryByRole('option', { name: '快速搜索（近似）' })).not.toBeInTheDocument();
  expect(screen.getByRole('option', { name: '完整搜索 · 智能精选' })).toBeInTheDocument();
});

it('keeps fast policy explicit and legacy histories complete', () => {
  expect(normalizeRetrievalPolicy({ version: 1, mode: 'fast' })).toEqual({ version: 1, mode: 'fast' });
  expect(retrievalDraftFromPolicy(undefined).mode).toBe('all');
  expect(retrievalDraftFromPolicy({ version: 1, mode: 'fast' }).mode).toBe('focused');
  expect(retrievalPolicyFromDraft({ mode: 'fast', threshold: '' })).toEqual({ version: 1, mode: 'focused' });
});

it('does not label approximate candidate totals as full-library counts', () => {
  render(<SearchExecutionStatus approximate execution={{ backend: 'approximate', scopeCount: 240000, candidateLimit: 6096, qualityCertified: false }} />);
  expect(screen.getByRole('status')).toHaveTextContent('快速近似');
  expect(screen.getByRole('status')).toHaveTextContent('不是全库命中总数');
});

it('makes complete fallback visible', () => {
  render(<SearchExecutionStatus execution={{ backend: 'complete', scopeCount: 240000, candidateLimit: 6096, qualityCertified: false, fallbackReason: 'index_unavailable' }} />);
  expect(screen.getByRole('status')).toHaveTextContent('已回退完整搜索');
  expect(screen.getByRole('status')).toHaveTextContent('索引未就绪');
});
