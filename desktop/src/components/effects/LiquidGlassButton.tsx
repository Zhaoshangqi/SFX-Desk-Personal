"use client";

import { animate, type AnimationPlaybackControls } from "motion/react";
import { useEffect, useRef, type ComponentPropsWithRef, type CSSProperties } from "react";
import { useReducedMotionPreference } from "./reduced-motion";

type Props = Omit<ComponentPropsWithRef<"button">, "children" | "title"> & {
  title: string;
  subtitle?: string;
  blur?: number;
  tint?: number;
  thickness?: number;
  bounce?: number;
  highlight?: boolean;
  glyph?: "plus" | "reference" | "message";
  size?: "full" | "toolbar";
};

const down = { type: "spring", stiffness: 640, damping: 34, mass: 0.7 } as const;

export function LiquidGlassButton({
  title, subtitle, glyph = "message", size = "full", blur = 10, tint = 0.13,
  thickness = size === "full" ? 9 : 3, bounce = 0.6, highlight = true, className = "", ...attrs
}: Props) {
  const reduced = useReducedMotionPreference();
  const pressure = useRef(0);
  const surface = useRef<HTMLSpanElement>(null);
  const setPressure = (p: number) => {
    pressure.current = p;
    if (!surface.current) return;
    const x = 1 + (size === "full" ? 0.05 : 0.025) * p;
    const y = 1 - (size === "full" ? 0.14 : 0.09) * p;
    surface.current.style.transform = p ? `translateY(${0.55 * thickness * p}px) scale(${x}, ${y})` : "";
  };
  const pressed = useRef(false);
  const animation = useRef<AnimationPlaybackControls | null>(null);
  const press = (next: boolean) => {
    if (next === pressed.current || attrs.disabled || reduced) return;
    pressed.current = next;
    animation.current?.stop();
    animation.current = animate(pressure.current, next ? 1 : 0, {
      ...(next ? down : { type: "spring", stiffness: 460, damping: 22.8 * (1.6 - bounce), mass: 0.7 } as const),
      onUpdate: setPressure,
      onComplete: () => { setPressure(next ? 1 : 0); animation.current = null; },
    });
  };
  useEffect(() => {
    if (!reduced && !attrs.disabled) return;
    pressed.current = false;
    animation.current?.stop();
    animation.current = null;
    setPressure(0);
  }, [reduced, attrs.disabled]);
  useEffect(() => () => animation.current?.stop(), []);

  const faceFilter = `blur(${blur}px) saturate(1.7) brightness(0.97)`;
  const edgeFilter = `blur(${blur}px) saturate(1.4) brightness(0.8)`;
  return <button {...attrs} type="button" className={`liquid-glass liquid-glass--${size} ${className}`} data-audition-controls=""
    style={{ ...attrs.style, "--glass-thickness": `${thickness}px`, "--glass-tint": tint } as CSSProperties}
    onPointerMove={(event) => {
      attrs.onPointerMove?.(event);
      if (reduced || !highlight || attrs.disabled) return;
      const box = event.currentTarget.getBoundingClientRect();
      if (!(box.width && box.height)) return;
      event.currentTarget.style.setProperty("--mx", `${(event.clientX - box.x) / box.width * 100}%`);
      event.currentTarget.style.setProperty("--my", `${(event.clientY - box.y) / box.height * 100}%`);
    }}
    onPointerDown={(event) => { attrs.onPointerDown?.(event); if (event.button === 0) press(true); }}
    onPointerUp={(event) => { attrs.onPointerUp?.(event); press(false); }}
    onPointerCancel={(event) => { attrs.onPointerCancel?.(event); press(false); }}
    onPointerLeave={(event) => { attrs.onPointerLeave?.(event); press(false); }}
    onBlur={(event) => { attrs.onBlur?.(event); press(false); }}
    onKeyDown={(event) => { attrs.onKeyDown?.(event); if (event.key === " " && !event.repeat) press(true); }}
    onKeyUp={(event) => { attrs.onKeyUp?.(event); if (event.key === " ") press(false); }}>
    <span className="liquid-glass__hover">
      <span aria-hidden="true" className="liquid-glass__edge" style={{ backdropFilter: edgeFilter, WebkitBackdropFilter: edgeFilter }} />
      <span ref={surface} className="liquid-glass__moving">
        <span aria-hidden="true" className="liquid-glass__face" style={{ backdropFilter: faceFilter, WebkitBackdropFilter: faceFilter }}>
          <span className="liquid-glass__shine" />
          {highlight ? <span className="liquid-glass__glint" /> : null}
        </span>
        <span className="liquid-glass__content">
          <span aria-hidden="true" className="liquid-glass__glyph" data-glyph={glyph} />
          <span className="liquid-glass__copy"><span>{title}</span>{subtitle ? <small>{subtitle}</small> : null}</span>
          {size === "full" ? <span aria-hidden="true" className="liquid-glass__chevron" /> : null}
        </span>
      </span>
    </span>
  </button>;
}
