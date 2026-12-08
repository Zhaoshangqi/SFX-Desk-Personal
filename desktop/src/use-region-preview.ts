import { useEffect, useState } from "react";
import type { DesktopApi } from "./lib/backend";
import { transformParams, validateAuditionRanges, type AuditionChannel, type AuditionRange } from "./audition-ranges";

interface RegionPreview {
  previewPath: string;
  duration: number;
  sourceIdentity: string;
  fileId: number;
  reversed?: boolean;
  activeRanges?: AuditionRange[];
}

export function useRegionPreview(api: DesktopApi, key: string, enabled: boolean, fileId: number, identity: string | undefined, range: { start: number; end: number } | null,
  reverse = false, pitch = 0, channel: AuditionChannel = "all", activeThreshold?: number) {
  const [state, setState] = useState<{ key: string; value?: RegionPreview; error?: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!enabled || !key || !range || !identity || !api.scheduledRequest) return;
    let current = true;
    setState({ key });
    const operation = api.scheduledRequest<RegionPreview>("preview", { file_id: fileId, phase: "region", start: range.start, end: range.end, source_identity: identity,
      ...transformParams(reverse, pitch, channel), ...(activeThreshold === undefined ? {} : { active_threshold_dbfs: activeThreshold }) }, "preview", "waveform-selection");
    void operation.then((value) => {
      if (!value?.previewPath || value.fileId !== fileId || value.sourceIdentity !== identity || (value.reversed === true) !== reverse
        || !Number.isFinite(value.duration) || value.duration <= 0 || Math.abs(value.duration - (range.end - range.start)) > 1 / 48000 + 1e-9) throw new Error("选区试听与当前素材或边界不匹配，请重试");
      const activeRanges = activeThreshold === undefined ? undefined : validateAuditionRanges(value.activeRanges, value.duration);
      if (current) setState({ key, value: { ...value, activeRanges } });
    }).catch((reason) => { if (current) setState({ key, error: String(reason) }); });
    return () => { current = false; void operation.cancel().catch(() => {}); };
  }, [api, key, enabled, fileId, identity, range?.start, range?.end, attempt, reverse, pitch, channel, activeThreshold]);
  return { value: enabled && state?.key === key ? state.value : undefined, error: enabled && state?.key === key ? state.error : undefined,
    retry: () => setAttempt((value) => value + 1) };
}
