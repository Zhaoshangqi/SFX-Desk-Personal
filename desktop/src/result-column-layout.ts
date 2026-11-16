export interface ResultColumnDescriptor {
  readonly id: string;
  readonly name: string;
  readonly pinned: boolean;
  readonly collapsed: boolean;
}

export interface ResultColumnLayoutInput {
  readonly columns: readonly ResultColumnDescriptor[];
  readonly focusedId: string | null;
  readonly width: number;
}

export interface ResultColumnLayoutState {
  readonly budget: number;
  readonly focusedId: string | null;
  readonly visibleIds: readonly string[];
  readonly evictedIds: readonly string[];
  readonly mruIds: readonly string[];
}

export type ResultColumnWeights = Readonly<Record<string, number>>;

export function resultColumnBudget(width: number): number {
  return Number.isFinite(width) ? Math.max(1, Math.floor(width / 300)) : 1;
}

export function resultColumnScore(column: ResultColumnDescriptor, focusedId: string | null, mruIds: readonly string[], columnCount: number): number {
  const mruIndex = mruIds.indexOf(column.id);
  return (column.id === focusedId ? 100000 : 0)
    + (column.pinned ? 1000 : 0)
    + (mruIndex >= 0 ? columnCount - mruIndex : 0);
}

export function reconcileResultColumnLayout(input: ResultColumnLayoutInput, previous?: ResultColumnLayoutState): ResultColumnLayoutState {
  const { columns, width } = input;
  const budget = resultColumnBudget(width);
  const liveIds = new Set(columns.map((column) => column.id));
  const focusedId = input.focusedId !== null && liveIds.has(input.focusedId) ? input.focusedId : null;
  let mruIds = previous?.mruIds.filter((id) => liveIds.has(id)) ?? [];
  if (focusedId !== null && previous?.focusedId !== focusedId) {
    mruIds = [focusedId, ...mruIds.filter((id) => id !== focusedId)];
  }
  let eligible = columns.filter((column) => !column.collapsed || column.id === focusedId);
  if (!eligible.length && columns.length) eligible = [columns[0]];
  const eligibleIds = new Set(eligible.map((column) => column.id));
  const ranked = [...eligible].sort((left, right) =>
    resultColumnScore(right, focusedId, mruIds, columns.length) - resultColumnScore(left, focusedId, mruIds, columns.length));
  const candidates = new Set(previous
    ? previous.visibleIds.filter((id) => eligibleIds.has(id))
    : ranked.slice(0, budget).map((column) => column.id));
  if (focusedId !== null) candidates.add(focusedId);
  if (!candidates.size && ranked.length) candidates.add(ranked[0].id);
  const selected = new Set(ranked.filter((column) => candidates.has(column.id)).slice(0, budget).map((column) => column.id));
  if (focusedId !== null && !selected.has(focusedId)) {
    const lowest = [...selected].at(-1);
    if (lowest !== undefined) selected.delete(lowest);
    selected.add(focusedId);
  }
  const evictedIds = previous?.evictedIds.filter((id) => liveIds.has(id) && !selected.has(id)) ?? [];
  if (previous && budget < previous.budget) {
    for (const column of columns) {
      if (candidates.has(column.id) && !selected.has(column.id) && !evictedIds.includes(column.id)) {
        evictedIds.push(column.id);
      }
    }
  }
  if (previous && budget > previous.budget) {
    while (selected.size < budget && evictedIds.length) {
      const restoredId = evictedIds.pop()!;
      if (eligibleIds.has(restoredId)) selected.add(restoredId);
    }
  }
  return {
    budget,
    focusedId,
    visibleIds: columns.filter((column) => selected.has(column.id)).map((column) => column.id),
    evictedIds,
    mruIds,
  };
}

export function resultColumnWeight(weights: ResultColumnWeights, id: string): number {
  const weight = weights[id];
  return Number.isFinite(weight) && weight > 0 ? weight : 1;
}

export function resizeResultColumnPair(weights: ResultColumnWeights, leftId: string, rightId: string, leftWidth: number, rightWidth: number, delta: number): ResultColumnWeights {
  const pairWidth = leftWidth + rightWidth;
  if (leftId === rightId || ![leftWidth, rightWidth, pairWidth, delta].every(Number.isFinite)
    || leftWidth < 0 || rightWidth < 0 || pairWidth < 600) return weights;
  const pairWeight = resultColumnWeight(weights, leftId) + resultColumnWeight(weights, rightId);
  const leftPixels = Math.max(300, Math.min(pairWidth - 300, leftWidth + delta));
  const leftWeight = leftPixels / pairWidth * pairWeight;
  return { ...weights, [leftId]: leftWeight, [rightId]: pairWeight - leftWeight };
}

export function equalizeResultColumnPair(weights: ResultColumnWeights, leftId: string, rightId: string): ResultColumnWeights {
  if (leftId === rightId) return weights;
  const halfWeight = (resultColumnWeight(weights, leftId) + resultColumnWeight(weights, rightId)) / 2;
  return { ...weights, [leftId]: halfWeight, [rightId]: halfWeight };
}
