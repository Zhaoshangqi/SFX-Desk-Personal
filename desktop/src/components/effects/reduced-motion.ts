import { useSyncExternalStore } from "react";

const query = "(prefers-reduced-motion: reduce)";
const current = () => globalThis.matchMedia?.(query).matches ?? false;
const subscribe = (notify: () => void) => {
  const media = globalThis.matchMedia?.(query);
  media?.addEventListener?.("change", notify);
  return () => media?.removeEventListener?.("change", notify);
};

export const useReducedMotionPreference = () => useSyncExternalStore(subscribe, current, () => false);
