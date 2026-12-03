const amplitude = (db: number) => 10 ** (db / 20);
const TARGET = amplitude(-18);
const PEAK_LIMIT = amplitude(-1);
const SIGNAL_FLOOR = amplitude(-60);
const MAX_BOOST = amplitude(6);

// Existing waveform bins contain measured source sample peaks. RMS over active
// bin maxima is a level proxy, not PCM RMS, LUFS or a decoded true-peak limit.
export function auditionLevelGain(peaks: readonly number[], channels?: number): number {
  let peak = 0;
  for (const value of peaks) {
    if (!Number.isFinite(value) || value < 0) return 1;
    peak = Math.max(peak, value);
  }
  if (peak < SIGNAL_FLOOR) return 1;

  // Ignore quiet tails and empty bins so short hits are not over-boosted.
  const gate = Math.max(SIGNAL_FLOOR, peak * .1);
  let energy = 0;
  let active = 0;
  for (const value of peaks) {
    if (value < gate) continue;
    energy += (value / peak) ** 2;
    active++;
  }
  const level = peak * Math.sqrt(energy / active);
  // The stereo proxy can sum channels; source peaks cannot justify a boost.
  const boostLimit = channels === 1 || channels === 2 ? MAX_BOOST : 1;
  return Math.min(TARGET / level, PEAK_LIMIT / peak, boostLimit);
}
