export type AuditionChannel = "all" | "left" | "right";
export type AuditionRange = readonly [start: number, end: number];

export function transformParams(reverse: boolean, pitch: number, channel: AuditionChannel) {
  return { ...(reverse ? { reverse: true } : {}), ...(pitch ? { pitch_semitones: pitch } : {}), ...(channel === "all" ? {} : { channel }) };
}

export function validateAuditionRanges(value: unknown, duration: number): AuditionRange[] {
  if (!Array.isArray(value)) throw new Error("有声区分析结果无效");
  let boundary = 0;
  return value.map((range) => {
    if (!Array.isArray(range) || range.length !== 2 || !Number.isFinite(range[0]) || !Number.isFinite(range[1])
        || range[0] < boundary || range[1] <= range[0] || range[1] > duration + 1e-9) throw new Error("有声区边界无效");
    boundary = range[1];
    return [range[0], range[1]];
  });
}

export function nextAudibleTime(ranges: readonly AuditionRange[], position: number) {
  let low = 0, high = ranges.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (ranges[middle][1] <= position) low = middle + 1;
    else high = middle;
  }
  return low < ranges.length ? Math.max(position, ranges[low][0]) : null;
}

export function quietRegions(ranges: readonly AuditionRange[], duration: number) {
  const gaps: AuditionRange[] = [];
  let end = 0;
  for (const [start, finish] of ranges) {
    if (start > end) gaps.push([end, start]);
    end = finish;
  }
  if (end < duration) gaps.push([end, duration]);
  return gaps;
}
