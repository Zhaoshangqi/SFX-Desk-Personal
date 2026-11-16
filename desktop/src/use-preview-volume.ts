import { useCallback, useState } from "react";

export const previewVolumeKey = "sfx-desk-preview-volume";

export function usePreviewVolume() {
  const [volume, setVolume] = useState(() => {
    try {
      const stored = localStorage.getItem(previewVolumeKey);
      const value = stored?.trim() ? Number(stored) : NaN;
      return Number.isFinite(value) && value >= 0 && value <= 1 ? value : 1;
    } catch { return 1; }
  });
  const updateVolume = useCallback((value: number) => {
    if (!Number.isFinite(value) || value < 0 || value > 1) return;
    setVolume(value);
    try { localStorage.setItem(previewVolumeKey, String(value)); } catch {}
  }, []);
  return [volume, updateVolume] as const;
}
