import { createContext, useContext, useId, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";

const ActiveMenu = createContext<{ active: string | null; setActive: (value: string | null) => void } | null>(null);
const EXIT_MS = 110;

export function HistoryMenuScope({ children }: { children: ReactNode }) {
  const [active, setActive] = useState<string | null>(null);
  return <ActiveMenu.Provider value={{ active, setActive }}>{children}</ActiveMenu.Provider>;
}

export default function HistoryActionMenu({ label, groupLabel, disabled, triggerRef, children }: {
  label: string; groupLabel: string; disabled?: boolean; triggerRef?: RefObject<HTMLButtonElement | null>; children: ReactNode;
}) {
  const id = useId();
  const scope = useContext(ActiveMenu);
  const [localOpen, setLocalOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const button = triggerRef ?? buttonRef;
  const panel = useRef<HTMLDivElement>(null);
  const native = typeof HTMLElement !== "undefined" && typeof HTMLElement.prototype.showPopover === "function";
  const open = !disabled && (scope ? scope.active === id : localOpen);
  const enabledItems = () => Array.from(panel.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []);
  const setOpen = (next: boolean) => scope ? scope.setActive(next ? id : null) : setLocalOpen(next);
  const close = (restore: boolean) => {
    setOpen(false);
    if (restore) button.current?.focus({ preventScroll: true });
  };

  useLayoutEffect(() => {
    const surface = panel.current, anchor = button.current;
    if (!surface || !anchor) return;
    if (!open) {
      if (!native || !surface.matches(":popover-open")) return;
      const hide = () => { if (surface.isConnected && surface.matches(":popover-open")) surface.hidePopover(); };
      if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) { hide(); return; }
      const timer = window.setTimeout(hide, EXIT_MS);
      return () => window.clearTimeout(timer);
    }
    if (native && !surface.matches(":popover-open")) surface.showPopover();
    const position = () => {
      const rect = anchor.getBoundingClientRect(), gap = 5, margin = 8;
      const { width, height } = surface.getBoundingClientRect();
      const below = innerHeight - rect.bottom, above = rect.top;
      const flip = below < height + gap + margin && above > below;
      surface.dataset.side = flip ? "above" : "below";
      surface.style.left = `${Math.max(margin, Math.min(rect.right - width, innerWidth - margin - width))}px`;
      surface.style.top = `${Math.max(margin, Math.min(flip ? rect.top - height - gap : rect.bottom + gap, innerHeight - margin - height))}px`;
    };
    position();
    (enabledItems()[0] ?? surface).focus({ preventScroll: true });
    const dismissOutside = (event: Event) => {
      if (event.target instanceof Node && !surface.contains(event.target) && !anchor.contains(event.target)) close(false);
    };
    const trackScroll = ({ target }: Event) => {
      if (target instanceof Node && surface.contains(target)) return;
      if (target instanceof HTMLElement && target.contains(anchor)) {
        const item = anchor.getBoundingClientRect(), scroller = target.getBoundingClientRect();
        if (item.bottom <= scroller.top || item.top >= scroller.bottom) { close(false); return; }
      }
      position();
    };
    document.addEventListener("pointerdown", dismissOutside, true);
    document.addEventListener("focusin", dismissOutside);
    document.addEventListener("scroll", trackScroll, true);
    window.addEventListener("resize", position);
    return () => {
      document.removeEventListener("pointerdown", dismissOutside, true);
      document.removeEventListener("focusin", dismissOutside);
      document.removeEventListener("scroll", trackScroll, true);
      window.removeEventListener("resize", position);
    };
  }, [open, native]);

  return <div className="history-action-menu" role="group" aria-label={groupLabel}>
    <button ref={button} type="button" className="quiet-button history-menu-trigger" aria-label={label} aria-expanded={open}
      aria-controls={id} title={label} disabled={disabled} data-audition-controls=""
      onClick={() => open ? close(true) : setOpen(true)} onKeyDown={(event) => {
        if (["ArrowDown", "ArrowUp"].includes(event.key)) { event.preventDefault(); setOpen(true); }
        if (event.key === "Escape" && open) { event.stopPropagation(); close(true); }
      }}><span aria-hidden="true">⋯</span></button>
    <div id={id} ref={panel} className="history-menu-panel" popover={native ? "manual" : undefined} data-open={open}
      aria-hidden={!open} inert={!open} tabIndex={-1} data-audition-controls=""
      onClick={(event) => {
        if (open && event.target instanceof Element && event.target.closest("button:not(:disabled)")) close(true);
      }}
      onKeyDown={(event) => {
        const items = enabledItems(), current = items.indexOf(document.activeElement as HTMLButtonElement);
        if (event.key === "Escape" || (event.key === "Tab" && (event.shiftKey ? current <= 0 : current >= items.length - 1))) {
          event.preventDefault(); event.stopPropagation(); close(true);
          return;
        }
        if (!items.length || !["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 :
          (current + (event.key === "ArrowDown" ? 1 : items.length - 1)) % items.length;
        items[next]?.focus();
      }}>{children}</div>
  </div>;
}
