export type NavigationTab = "categories" | "paths" | "libraries" | "lists";
export interface WorkbenchLayout {
  version: 1;
  leftWidth: number;
  rightWidth: number;
  leftHidden: boolean;
  rightHidden: boolean;
  tab: NavigationTab;
}
export const layoutStorageKey = "sfx-desk.workbench.v1";
export const defaultLayout: WorkbenchLayout = { version: 1, leftWidth: 210, rightWidth: 240, leftHidden: false, rightHidden: false, tab: "categories" };
export const panelBounds = { left: { min: 180, max: 760 }, right: { min: 200, max: 480 } };

export function resizePanel(layout: WorkbenchLayout, side: "left" | "right", width: number): WorkbenchLayout {
  if (!Number.isFinite(width)) return layout;
  const bounds = panelBounds[side];
  return { ...layout, [`${side}Width`]: Math.max(bounds.min, Math.min(bounds.max, Math.round(width))) };
}

export function parseLayout(raw: string | null): WorkbenchLayout {
  try {
    const saved = JSON.parse(raw || "null");
    if (!saved || saved.version !== 1) return { ...defaultLayout };
    let layout = { ...defaultLayout };
    layout = resizePanel(layout, "left", saved.leftWidth);
    layout = resizePanel(layout, "right", saved.rightWidth);
    if (typeof saved.leftHidden === "boolean") layout.leftHidden = saved.leftHidden;
    if (typeof saved.rightHidden === "boolean") layout.rightHidden = saved.rightHidden;
    if (["categories", "paths", "libraries", "lists"].includes(saved.tab)) layout.tab = saved.tab;
    return layout;
  } catch { return { ...defaultLayout }; }
}

export function fitPanels(layout: WorkbenchLayout, viewportWidth: number) {
  let left = layout.leftHidden ? 0 : layout.leftWidth;
  let right = layout.rightHidden ? 0 : layout.rightWidth;
  const available = Math.max(380, viewportWidth - 360 - (left ? 6 : 0) - (right ? 6 : 0));
  const excess = Math.max(0, left + right - available);
  const leftReduction = Math.min(excess, Math.max(0, left - panelBounds.left.min));
  left -= leftReduction;
  right -= Math.min(excess - leftReduction, Math.max(0, right - panelBounds.right.min));
  return { left, right };
}
