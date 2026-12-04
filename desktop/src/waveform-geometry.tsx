import { memo } from "react";
import type { PreviewData } from "./WaveformPlayer";

export function waveformGeometry(preview: Pick<PreviewData, "channels" | "channelPeaks" | "peaks">, reverseRange?: { start: number; end: number }) {
  const channels = preview.channelPeaks;
  const hasChannelPeaks = Number.isInteger(preview.channels) && (preview.channels ?? 0) > 0
    && Array.isArray(channels) && channels.length === preview.channels
    && channels.every((channel) => Array.isArray(channel) && channel.length > 0 && channel.length <= 600
      && channel.length === channels[0].length && channel.every((peak) => Number.isFinite(peak) && peak >= 0));
  const rows = hasChannelPeaks ? channels! : [preview.peaks];
  return { hasChannelPeaks, paths: rows.map((peaks) => {
    const start = reverseRange ? Math.min(peaks.length, Math.max(0, Math.ceil(reverseRange.start * peaks.length))) : 0;
    const end = reverseRange ? Math.min(peaks.length, Math.ceil(reverseRange.end * peaks.length)) : 0;
    return peaks.map((value, index) => {
      const peak = index >= start && index < end ? peaks[start + end - 1 - index] : value;
      return `M${index / Math.max(1, peaks.length) * 600},${30 - Math.min(1, peak) * 29}v${Math.max(1, Math.min(1, peak) * 58)}`;
    }).join(" ");
  }) };
}

export const WaveformChannels = memo(function WaveformChannels({ geometry, viewBox }: { geometry: ReturnType<typeof waveformGeometry>; viewBox: string }) {
  return geometry.paths.map((path, channel) => <div className="waveform-channel" role="img" aria-label={geometry.hasChannelPeaks ? `声道 ${channel + 1}` : "旧版波形（声道未知）"} key={channel}>
    <span className="waveform-channel-label">{geometry.hasChannelPeaks ? `CH ${channel + 1}` : "声道未知"}</span>
    <svg viewBox={viewBox} preserveAspectRatio="none" aria-hidden="true"><path d={path} /></svg>
  </div>);
});
