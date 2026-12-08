import { useEffect, useLayoutEffect, useRef, useState } from "react";

type Theme = "dark" | "light";
const storageKey = "sfx-desk-appearance";

function readTheme(): Theme {
  try { return localStorage.getItem(storageKey) === "light" ? "light" : "dark"; }
  catch { return "dark"; }
}

export function useAppearance() {
  const [theme, setTheme] = useState(readTheme);
  useLayoutEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => {
    const sync = (event: StorageEvent) => {
      if (event.key === storageKey || event.key === null) setTheme(readTheme());
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  const chooseTheme = (value: Theme) => {
    setTheme(value);
    try { localStorage.setItem(storageKey, value); } catch {}
  };
  return { theme, chooseTheme };
}

export function AppearanceSettings({ theme, chooseTheme }: ReturnType<typeof useAppearance>) {
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !container.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [open]);
  return <div className="appearance-settings" ref={container} data-audition-controls="" onBlur={(event) => {
    if (event.relatedTarget instanceof Node && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }} onKeyDown={(event) => {
    if (!open || event.key !== "Escape") return;
    event.preventDefault(); event.stopPropagation();
    setOpen(false); trigger.current?.focus();
  }}>
    <button type="button" className="quiet-button appearance-settings__trigger" ref={trigger} aria-label="外观设置"
      title="外观设置" aria-expanded={open} onClick={() => setOpen((current) => !current)}>
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="8" /><path d="M12 4a8 8 0 0 0 0 16z" fill="currentColor" />
      </svg>
    </button>
    {open ? <fieldset className="appearance-settings__panel">
      <legend>主题</legend>
      <div className="appearance-settings__choices">
        <button type="button" aria-pressed={theme === "dark"} onClick={() => chooseTheme("dark")}><span aria-hidden="true">✓ </span>深色</button>
        <button type="button" aria-pressed={theme === "light"} onClick={() => chooseTheme("light")}><span aria-hidden="true">✓ </span>浅色</button>
      </div>
    </fieldset> : null}
  </div>;
}
