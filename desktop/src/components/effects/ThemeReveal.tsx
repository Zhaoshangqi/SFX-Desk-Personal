"use client";

import { useEffect, useId, useRef, type MouseEvent } from "react";
import { flushSync } from "react-dom";

export type Theme = "light" | "dark";
type Props = {
  theme?: Theme;
  target?: HTMLElement | null;
  onThemeChange?: (theme: Theme) => void;
  duration?: number;
  fromClick?: boolean;
  fade?: boolean;
};

const snapshots = (name: string) =>
  `::view-transition-group(${name}), ::view-transition-old(${name}), ::view-transition-new(${name}) { animation: none; mix-blend-mode: normal; }`;

export function ThemeReveal({ theme, target, onThemeChange, duration = 350, fromClick = true, fade = false }: Props) {
  const scope = `sfx-theme-${useId().replace(/[^a-z0-9-]/gi, "")}`;
  const active = useRef<{ next: Theme; dispose: () => void } | null>(null);
  const generation = useRef(0);
  useEffect(() => () => {
    generation.current++;
    active.current?.dispose();
    active.current = null;
  }, []);

  const switchTheme = (event: MouseEvent<HTMLButtonElement>) => {
    const doc = event.currentTarget.ownerDocument;
    const view = doc.defaultView;
    const element = target ?? doc.documentElement;
    if (!view || !element.isConnected) return;
    const root = element === doc.documentElement;
    const current = active.current?.next ?? element.dataset.theme ?? theme ?? "dark";
    const next: Theme = current === "light" ? "dark" : "light";
    const epoch = ++generation.current;
    active.current?.dispose();
    active.current = null;
    const name = root ? "root" : scope;
    const belongs = () => epoch === generation.current && element.isConnected;
    const apply = () => {
      if (!belongs()) return;
      flushSync(() => {
        element.dataset.theme = next;
        if (root) {
          try { view.localStorage.setItem("theme-reveal", next); } catch {}
        }
        onThemeChange?.(next);
      });
    };
    const reduced = view.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    if (reduced || typeof doc.startViewTransition !== "function") {
      apply();
      if (!reduced && fade && typeof element.animate === "function") {
        const motion = element.animate([{ opacity: 0.55 }, { opacity: 1 }], { duration: 120 });
        active.current = { next, dispose: () => motion.cancel() };
        void motion.finished.catch(() => {}).finally(() => { if (belongs()) active.current = null; });
      }
      return;
    }

    const button = event.currentTarget.getBoundingClientRect();
    const box = root ? { x: 0, y: 0, width: view.innerWidth, height: view.innerHeight } : element.getBoundingClientRect();
    const clamp = (value: number, max: number) => Math.min(max, Math.max(0, value));
    const x = fromClick ? clamp((event.detail > 0 ? event.clientX : button.x + button.width / 2) - box.x, box.width) : box.width / 2;
    const y = fromClick ? clamp((event.detail > 0 ? event.clientY : button.y + button.height / 2) - box.y, box.height) : box.height / 2;
    const radius = Math.hypot(Math.max(x, box.width - x), Math.max(y, box.height - y));
    const previousName = element.style.getPropertyValue("view-transition-name");
    const previousPriority = element.style.getPropertyPriority("view-transition-name");
    if (!root) element.style.setProperty("view-transition-name", name);
    const restore = () => {
      if (root || element.style.getPropertyValue("view-transition-name") !== name) return;
      if (previousName) element.style.setProperty("view-transition-name", previousName, previousPriority);
      else element.style.removeProperty("view-transition-name");
    };
    let transition: ViewTransition;
    try { transition = doc.startViewTransition(apply); }
    catch { restore(); apply(); return; }
    let motion: Animation | undefined;
    const dispose = () => { motion?.cancel(); transition.skipTransition(); restore(); };
    active.current = { next, dispose };
    void transition.ready.then(() => {
      if (!belongs()) { transition.skipTransition(); return; }
      motion = doc.documentElement.animate(
        [{ clipPath: `circle(0px at ${x}px ${y}px)` }, { clipPath: `circle(${radius}px at ${x}px ${y}px)` }],
        { duration: Math.min(700, Math.max(200, duration)), easing: "ease-out", pseudoElement: `::view-transition-new(${name})`, fill: "both" },
      );
    }).catch(() => { if (belongs()) transition.skipTransition(); });
    void transition.finished.catch(() => {}).finally(() => {
      if (epoch !== generation.current) return;
      motion?.cancel();
      restore();
      active.current = null;
    });
  };

  return <>
    <style>{snapshots(target && target !== target.ownerDocument.documentElement ? scope : "root")}</style>
    <button type="button" className="theme-reveal" aria-label="切换主题" data-audition-controls=""
      title={theme === "light" ? "切换为深色" : "切换为浅色"} onClick={switchTheme}>
      <span aria-hidden="true" className="theme-reveal__mark" />主题
    </button>
  </>;
}
