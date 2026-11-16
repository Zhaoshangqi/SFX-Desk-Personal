import { describe, expect, it } from "vitest";
import { defaultLayout, parseLayout, resizePanel, fitPanels } from "./layout-model";

describe("persistent compact workbench layout", () => {
  it("recovers safely from invalid storage and unsupported versions", () => {
    for (const raw of [null, "{", "null", '{"version":20,"leftWidth":700}']) expect(parseLayout(raw)).toEqual(defaultLayout);
  });
  it("clamps stored widths and validates visibility and navigation independently", () => {
    expect(parseLayout(JSON.stringify({ version: 1, leftWidth: 10, rightWidth: 999, leftHidden: true, rightHidden: "false", tab: "paths" })))
      .toEqual({ ...defaultLayout, leftWidth: 180, rightWidth: 480, leftHidden: true, tab: "paths" });
  });
  it("never persists nonfinite widths or loses stored expanded width on collapse", () => {
    expect(resizePanel(defaultLayout, "left", Infinity)).toEqual(defaultLayout);
    expect(resizePanel({ ...defaultLayout, leftHidden: true }, "left", 250).leftWidth).toBe(250);
  });
  it("fits side panels without squeezing the result area below 360 pixels", () => {
    const fitted = fitPanels({ ...defaultLayout, leftWidth: 760, rightWidth: 480 }, 1024);
    expect(fitted.left + fitted.right + 12).toBeLessThanOrEqual(664);
    expect(fitted.left).toBeGreaterThanOrEqual(180);
    expect(fitted.right).toBeGreaterThanOrEqual(200);
    expect(fitPanels({ ...defaultLayout, leftHidden: true, rightHidden: true }, 1024)).toEqual({ left: 0, right: 0 });
  });
});
