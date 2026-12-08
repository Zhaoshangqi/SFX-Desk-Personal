"use client";

import { animate, type AnimationPlaybackControls } from "motion/react";
import { useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { useReducedMotionPreference } from "./reduced-motion";

const dragSlop = 3;
const flickThreshold = 350;
const maxVelocity = 1400;
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

type Props = {
  compact?: boolean;
  checked?: boolean;
  defaultChecked?: boolean;
  onChange?: (checked: boolean) => void;
  duration?: number;
  stretch?: number;
  label?: string;
  title?: string;
};

type Sample = { x: number; t: number };
type Gesture = {
  button: HTMLButtonElement;
  id: number;
  origin: number;
  start: number;
  shape: number;
  moved: boolean;
  last: Sample | null;
  previous: Sample | null;
};

export function JellyToggle({ compact = false, checked, defaultChecked = false, onChange, duration = compact ? 150 : 350, stretch = 0.38, label = "AI 搜索", title }: Props) {
  const travel = compact ? 10 : 56;
  const knobSize = compact ? 10 : 36;
  const maxStretch = compact ? 2 : 11;
  const [internal, setInternal] = useState(defaultChecked);
  const value = checked ?? internal;
  const reduced = useReducedMotionPreference();
  const knob = useRef<HTMLSpanElement>(null);
  const pose = useRef({ x: value ? travel : 0, sx: 1, sy: 1, origin: "" });
  const gesture = useRef<Gesture | null>(null);
  const animation = useRef<AnimationPlaybackControls | null>(null);
  const destination = useRef(value);
  const latest = useRef(value);
  const writePose = (next: typeof pose.current) => {
    pose.current = next;
    if (!knob.current) return;
    const layoutX = knob.current.parentElement?.getAttribute("aria-checked") === "true" ? travel : 0;
    const atRest = !next.origin && next.x === layoutX && next.sx === 1 && next.sy === 1;
    knob.current.style.transform = atRest ? "" : `translateX(${next.x}px) scale(${next.sx}, ${next.sy})`;
    knob.current.style.transformOrigin = next.origin;
  };
  const settle = (next: boolean, velocity = 0, dragged = false) => {
    destination.current = next;
    animation.current?.stop();
    animation.current = null;
    const end = next ? travel : 0;
    const terminal = { x: end, sx: 1, sy: 1, origin: "" };
    const startPose = dragged ? pose.current : { ...terminal, x: pose.current.x };
    if (reduced || (!dragged && startPose.x === end)) { writePose(terminal); return; }
    const delta = end - startPose.x;
    const speed = Math.abs(delta) >= 1 ? clamp(velocity, -maxVelocity, maxVelocity) / delta : 0;
    const span = Math.max(0.1, duration / 1000);
    const startTime = performance.now();
    const finish = () => { animation.current = null; writePose(terminal); };
    const controls = animate(0, 1, {
      type: "spring", visualDuration: span, bounce: dragged ? 0.15 : 0, velocity: speed,
      onUpdate: (p) => {
        if (performance.now() - startTime >= span * 1000 && animation.current) {
          animation.current.stop();
          finish();
          return;
        }
        writePose({ ...startPose, x: startPose.x + delta * p, sx: startPose.sx + (1 - startPose.sx) * p, sy: startPose.sy + (1 - startPose.sy) * p });
      },
      onComplete: finish,
    });
    animation.current = controls;
  };

  useLayoutEffect(() => {
    latest.current = value;
    if (value !== destination.current || (reduced && animation.current)) settle(value);
    else if (!gesture.current && !animation.current) writePose(pose.current);
  }, [value, reduced]);
  useLayoutEffect(() => {
    writePose(pose.current);
    return () => {
      animation.current?.stop();
      const current = gesture.current;
      gesture.current = null;
      if (current?.button.hasPointerCapture?.(current.id)) current.button.releasePointerCapture(current.id);
    };
  }, []);

  const commit = (next: boolean, velocity = 0, dragged = false) => {
    if (checked === undefined) setInternal(next);
    if (next !== value) onChange?.(next);
    settle(next, velocity, dragged);
    if (checked !== undefined) queueMicrotask(() => {
      if (knob.current && destination.current === next && latest.current !== next) settle(latest.current);
    });
  };
  const start = (event: PointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0 || gesture.current) return;
    event.preventDefault();
    const button = event.currentTarget;
    button.focus({ preventScroll: true });
    button.setPointerCapture?.(event.pointerId);
    animation.current?.stop();
    animation.current = null;
    gesture.current = {
      button, id: event.pointerId, origin: event.clientX, start: pose.current.x,
      shape: Math.max(0, (pose.current.sx - 1) * knobSize), moved: false, last: null, previous: null,
    };
  };
  const move = (event: PointerEvent<HTMLButtonElement>) => {
    const current = gesture.current;
    if (!current || current.id !== event.pointerId) return;
    current.previous = current.last;
    current.last = { x: event.clientX, t: event.timeStamp };
    const dx = event.clientX - current.origin;
    if (!current.moved && Math.abs(dx) <= dragSlop) return;
    const origin = current.moved ? pose.current.origin : dx > 0 ? "left center" : "right center";
    current.moved = true;
    const ratio = reduced ? 0 : Math.min(maxStretch, Math.max(current.shape, Math.abs(dx))) / knobSize;
    writePose({ x: clamp(current.start + dx, 0, travel), sx: 1 + ratio, sy: 1 - stretch * ratio, origin: reduced ? "" : origin });
  };
  const end = (event: PointerEvent<HTMLButtonElement>, cancel = false) => {
    const current = gesture.current;
    if (!current || current.id !== event.pointerId) return;
    gesture.current = null;
    if (current.button.hasPointerCapture?.(current.id)) current.button.releasePointerCapture(current.id);
    if (cancel) { settle(value, 0, current.moved); return; }
    if (!current.moved) { commit(!value); return; }
    const dt = current.last && current.previous ? current.last.t - current.previous.t : 0;
    const velocity = dt > 0 && current.last && current.previous ? (current.last.x - current.previous.x) * 1000 / dt : 0;
    const next = Math.abs(velocity) > flickThreshold ? velocity > 0 : pose.current.x >= travel / 2;
    commit(next, velocity, true);
  };

  return <button type="button" role="switch" aria-label={label} aria-checked={value} title={title} className={compact ? "jelly-toggle jelly-toggle--compact" : "jelly-toggle"} data-audition-controls=""
    onPointerDown={start} onPointerMove={move} onPointerUp={end}
    onPointerCancel={(event) => end(event, true)} onLostPointerCapture={(event) => end(event, true)}
    onClick={(event) => { if (event.detail === 0) commit(!value); }}>
    <span className="jelly-toggle__label" aria-hidden="true">AI</span>
    <span ref={knob} aria-hidden="true" className="jelly-toggle__knob" />
  </button>;
}
