import { expect, it } from "vitest";
import { auditionLevelGain } from "./audition-level";

const target = 10 ** (-18 / 20);

it("matches the measured active-bin envelope of sustained sounds to one target", () => {
  expect(auditionLevelGain([.7, .7]) * .7).toBeCloseTo(target);
  expect(auditionLevelGain([.1, .1], 2) * .1).toBeCloseTo(target);
});

it("does not dilute a transient with silent bins or reject a one-bin clip", () => {
  expect(auditionLevelGain([.6])).toBeCloseTo(target / .6);
  expect(auditionLevelGain([0, 0, .6, 0, .006])).toBeCloseTo(target / .6);
});

it("bounds boost for quiet clips and leaves silence, near-silence and invalid data alone", () => {
  expect(auditionLevelGain([.006], 1)).toBeCloseTo(10 ** (6 / 20));
  for (const peaks of [[], [0], [.0002], [NaN, .5], [Infinity], [-.1]]) {
    expect(auditionLevelGain(peaks)).toBe(1);
  }
});

it("reserves peak headroom and never boosts a multichannel downmix or unknown channel count", () => {
  expect(auditionLevelGain([2, ...Array(599).fill(.2)], 2) * 2).toBeLessThanOrEqual(10 ** (-1 / 20));
  expect(auditionLevelGain([.02], 6)).toBe(1);
  expect(auditionLevelGain([.02])).toBe(1);
});
