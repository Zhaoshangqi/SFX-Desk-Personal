import type { AudioFileRecord } from "./contracts";

export type Effect = { type: string; bypass: boolean; [key: string]: string | boolean | number };
export interface Layer {
  id: string; fileId: number; name: string; mute: boolean; solo: boolean; reverse: boolean;
  offset: number; trimStart: number; trimEnd: number | null; gainDb: number; pan: number;
  speed: number; pitch: number; fadeIn: number; fadeOut: number; loops: number;
  effects: Effect[]; automation: { gainDb: number[][]; pan: number[][] };
}
export interface LayerProject {
  version: 1; name: string; layers: Layer[]; masterGainDb: number; sampleRate: number;
  channels: number; bitDepth: number; tail: number; limiter: boolean; seed: number;
}
export interface SavedProject { id: string; revision: number; project: LayerProject }
export interface ProjectSummary { id: string; name: string; revision: number }
export interface RenderJob {
  id: string; project_id: string; state: string; error: string | null;
  result: { previewPath?: string; duration?: number; peak?: number; revision?: number; outputs: { path: string; sha256: string }[] } | null;
}
export interface EffectDefinition { name: string; parameters: Record<string, [string, number, number, number, number]> }
export const effectDefinitions: Record<string, EffectDefinition> = {
  lowpass: { name: "低通", parameters: { frequency: ["截止频率 (Hz)", 20, 20000, 8000, 10] } },
  highpass: { name: "高通", parameters: { frequency: ["截止频率 (Hz)", 20, 20000, 80, 10] } },
  eq: { name: "参数均衡", parameters: { frequency: ["中心频率 (Hz)", 20, 20000, 1000, 10], gain: ["EQ 增益 (dB)", -24, 24, 0, .5], q: ["Q 值", .1, 10, 1, .1] } },
  distortion: { name: "失真", parameters: { drive: ["驱动", 1, 30, 3, .1] } },
  reverb: { name: "短室内回响", parameters: { mix: ["回响湿度", 0, .9, .25, .05], size: ["空间大小", .1, 3, 1, .1] } },
  distance: { name: "距离", parameters: { meters: ["距离 (米)", 0, 1000, 5, 1], rolloff: ["衰减强度", .1, 2, 1, .1] } },
  adsr: { name: "ADSR 包络", parameters: { attack: ["起音 (秒)", 0, 60, .01, .01], decay: ["衰减 (秒)", 0, 60, .1, .01], sustain: ["保持电平", 0, 1, .7, .05], release: ["释放 (秒)", 0, 60, .2, .01] } },
  random: { name: "固定种子随机化", parameters: { gainRange: ["随机增益范围 (dB)", 0, 12, 2, .5], panRange: ["随机声像范围", 0, 1, .2, .05] } },
};
export function createEffect(type: string): Effect {
  return { type, bypass: false, ...Object.fromEntries(Object.entries(effectDefinitions[type].parameters).map(([key, values]) => [key, values[3]])) };
}
export function createProject(): LayerProject {
  return { version: 1, name: "未命名音效", layers: [], masterGainDb: 0, sampleRate: 48000, channels: 2, bitDepth: 24, tail: 1, limiter: false, seed: 1 };
}
export function createLayer(file: AudioFileRecord): Layer {
  return { id: crypto.randomUUID(), fileId: file.id, name: file.fileName, mute: false, solo: false, reverse: false,
    offset: 0, trimStart: 0, trimEnd: file.durationMs ? Math.min(3600, file.durationMs / 1000) : null, gainDb: 0,
    pan: 0, speed: 1, pitch: 0, fadeIn: 0, fadeOut: 0, loops: 1, effects: [], automation: { gainDb: [], pan: [] } };
}
