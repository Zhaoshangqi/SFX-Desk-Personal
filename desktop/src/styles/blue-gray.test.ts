import { afterEach, beforeEach, describe, expect, it } from "vitest";
import playerSource from "../WaveformPlayer.tsx?raw";
import referenceSource from "../ReferenceAudition.tsx?raw";
import studioSource from "../Studio.tsx?raw";
import thumbnailSource from "../WaveformThumbnail.tsx?raw";

const styles = import.meta.glob<string>("./*.css", { eager: true, query: "?raw", import: "default" });
const palette = Object.fromEntries([...styles["./tokens.css"].matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((match) => [match[1], match[2]]));
const resolveTokens = (source: string): string => source.replace(/var\((--[\w-]+)\)/g, (match, name: string) => palette[name] ? resolveTokens(palette[name]) : match);
const legacyStyles = Object.entries(styles).filter(([name]) => !["./tokens.css", "./workbench.css", "./blue-gray.css"].includes(name)).map(([, css]) => css).join("\n");
let stylesheet: HTMLStyleElement;
let fixture: HTMLDivElement;

beforeEach(() => {
  stylesheet = document.createElement("style");
  stylesheet.textContent = resolveTokens([styles["./tokens.css"], legacyStyles, styles["./workbench.css"], styles["./blue-gray.css"] ?? ""].join("\n"));
  document.head.append(stylesheet);
  fixture = document.createElement("div");
  fixture.className = "app-frame workbench-frame";
  document.body.append(fixture);
});

afterEach(() => {
  fixture.remove();
  stylesheet.remove();
});

describe("approved blue-gray palette", () => {
  it("keeps charcoal surfaces and legacy mint aliases on the soft-blue palette", () => {
    expect(palette).toMatchObject({
      "--background": "#101319",
      "--surface-1": "#171b23",
      "--surface-2": "#1c222c",
      "--text": "#e4e8f0",
      "--text-muted": "#9aa5b5",
      "--accent": "#78a2ff",
      "--selected": "#233149",
      "--mint": "var(--accent)",
      "--mint-strong": "var(--accent-strong)",
      "--mint-dim": "var(--accent-dim)",
    });
  });

  it("overrides green surfaces and selection states without tinting the whole workbench blue", () => {
    expect(getComputedStyle(fixture).backgroundColor).toBe("rgb(16, 19, 25)");
    expect(getComputedStyle(fixture).backgroundImage).toBe("none");
    const cases = [
      ['<aside class="detail-panel"></aside>', ".detail-panel", "rgb(23, 27, 35)"],
      ['<section class="results-panel"></section>', ".results-panel", "rgb(16, 19, 25)"],
      ['<footer class="player-bar"></footer>', ".player-bar", "rgb(23, 27, 35)"],
      ['<div class="result-table__header"></div>', ".result-table__header", "rgb(28, 34, 44)"],
      ['<button class="result-row result-row--selected"></button>', ".result-row", "rgb(35, 49, 73)"],
      ['<button class="collection-node collection-node--active"></button>', ".collection-node", "rgb(35, 49, 73)"],
      ['<button class="playlist-file playlist-file--selected"></button>', ".playlist-file", "rgb(35, 49, 73)"],
      ['<button class="result-columns-layout__tab is-visible" aria-selected="true"></button>', ".result-columns-layout__tab", "rgb(35, 49, 73)"],
      ['<div class="selection-waveform"></div>', ".selection-waveform", "rgb(16, 19, 25)"],
      ['<div class="waveform-controls"><input type="number"></div>', "input", "rgb(16, 19, 25)"],
      ['<div class="metadata-editor"><input></div>', "input", "rgb(16, 19, 25)"],
      ['<div class="studio-workspace"><input></div>', "input", "rgb(16, 19, 25)"],
      ['<div class="studio-track-title"></div>', ".studio-track-title", "rgb(28, 34, 44)"],
      ['<div class="backup-panel"><input></div>', "input", "rgb(16, 19, 25)"],
    ];
    for (const [markup, selector, background] of cases) {
      fixture.innerHTML = markup;
      expect(getComputedStyle(fixture.querySelector(selector)!).backgroundColor, selector).toBe(background);
    }
  });

  it("colors real waveform paths and status accents blue while retaining warning and error cues", () => {
    fixture.innerHTML = '<div class="real-waveform"><svg><path /></svg></div><div class="selection-waveform"><svg><path /></svg></div><div class="reference-waveform"><svg><path /></svg></div><div class="result-waveform"><svg><path stroke="currentColor" /></svg></div><p class="success-banner"></p><p class="warning-banner"></p><p class="error-banner"></p>';
    for (const selector of [".real-waveform path", ".selection-waveform path", ".reference-waveform path"]) {
      expect(getComputedStyle(fixture.querySelector(selector)!).stroke, selector).toBe("rgb(120, 162, 255)");
    }
    expect(getComputedStyle(fixture.querySelector(".result-waveform svg")!).color).toBe("rgb(120, 162, 255)");
    expect(getComputedStyle(fixture.querySelector(".success-banner")!).color).toBe("rgb(120, 162, 255)");
    expect(getComputedStyle(fixture.querySelector(".warning-banner")!).color).toBe("rgb(232, 188, 119)");
    expect(getComputedStyle(fixture.querySelector(".error-banner")!).color).toBe("rgb(255, 137, 125)");
  });

  it("keeps waveform palette colors in CSS and thumbnail strokes on currentColor", () => {
    for (const source of [playerSource, referenceSource, studioSource, thumbnailSource]) {
      expect(source).not.toMatch(/#[\da-f]{3,8}\b|rgba?\(|hsla?\(|["'](?:green|lime|seagreen|springgreen)["']/i);
    }
    expect(thumbnailSource).toContain('stroke="currentColor"');
  });
});
