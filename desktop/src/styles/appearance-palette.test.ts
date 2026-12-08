import { afterEach, beforeEach, describe, expect, it } from "vitest";
import playerSource from "../WaveformPlayer.tsx?raw";
import referenceSource from "../ReferenceAudition.tsx?raw";
import studioSource from "../Studio.tsx?raw";
import thumbnailSource from "../WaveformThumbnail.tsx?raw";

const styles = import.meta.glob<string>("./*.css", { eager: true, query: "?raw", import: "default" });
const tokens = styles["./tokens.css"];
function readTokens(source: string) {
  return Object.fromEntries([...source.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((match) => [match[1], match[2]]));
}
const dark = readTokens(tokens.match(/:root\s*\{([^}]+)\}/)![1]);
const light = { ...dark, ...readTokens(tokens.match(/:root\[data-theme="light"\]\s*\{([^}]+)\}/)![1]) };
const componentStyles = Object.entries(styles).filter(([name]) => !["./tokens.css", "./workbench.css", "./blue-gray.css", "./emil-workbench.css"].includes(name)).map(([, css]) => css).join("\n");
let stylesheet: HTMLStyleElement;
let fixture: HTMLDivElement;

function install(palette: Record<string, string>) {
  const resolve = (source: string): string => source.replace(/var\((--[\w-]+)\)/g, (match, key: string) => palette[key] ? resolve(palette[key]) : match);
  stylesheet.textContent = resolve([componentStyles, styles["./workbench.css"], styles["./blue-gray.css"], styles["./emil-workbench.css"]].join("\n"));
}

function rgb(hex: string) {
  return `rgb(${hex.slice(1).match(/../g)!.map((part) => parseInt(part, 16)).join(", ")})`;
}

beforeEach(() => {
  stylesheet = document.createElement("style");
  document.head.append(stylesheet);
  fixture = document.createElement("div");
  fixture.className = "app-frame workbench-frame";
  document.body.append(fixture);
});

afterEach(() => { fixture.remove(); stylesheet.remove(); });

describe("workbench appearance", () => {
  it.each([dark, light])("applies neutral surfaces and consistent state colors", (palette) => {
    install(palette);
    for (const key of ["--background", "--surface-1", "--surface-2", "--text", "--accent", "--selected"]) {
      expect(palette[key], key).toMatch(/^#([0-9a-f]{2})\1\1$/i);
    }
    expect(getComputedStyle(fixture).backgroundColor).toBe(rgb(palette["--background"]));
    expect(getComputedStyle(fixture).backgroundImage).toBe("none");
    const backgrounds = [
      ['<aside class="detail-panel"></aside>', ".detail-panel", "--surface-1"],
      ['<section class="results-panel"></section>', ".results-panel", "--background"],
      ['<footer class="player-bar"></footer>', ".player-bar", "--background"],
      ['<div class="result-table__header"></div>', ".result-table__header", "--surface-1"],
      ['<button class="result-row result-row--selected"></button>', ".result-row", "--selected"],
      ['<button class="collection-node collection-node--active"></button>', ".collection-node", "--selected"],
      ['<button class="playlist-file playlist-file--selected"></button>', ".playlist-file", "--selected"],
      ['<button class="result-columns-layout__tab is-visible" aria-selected="true"></button>', ".result-columns-layout__tab", "--selected"],
      ['<div class="selection-waveform"></div>', ".selection-waveform", "--surface-1"],
      ['<div class="waveform-controls"><input type="number"></div>', "input", "--background"],
      ['<div class="metadata-editor"><input></div>', "input", "--background"],
      ['<div class="studio-workspace"><input></div>', "input", "--background"],
      ['<div class="studio-track-title"></div>', ".studio-track-title", "--surface-2"],
      ['<div class="backup-panel"><input></div>', "input", "--background"],
    ];
    for (const [markup, selector, token] of backgrounds) {
      fixture.innerHTML = markup;
      expect(getComputedStyle(fixture.querySelector(selector)!).backgroundColor, selector).toBe(rgb(palette[token]));
    }
  });

  it.each([dark, light])("uses a softer waveform stroke and preserves distinct feedback colors", (palette) => {
    install(palette);
    fixture.innerHTML = '<div class="real-waveform"><svg><path /></svg></div><div class="selection-waveform"><svg><path /></svg></div><div class="reference-waveform"><svg><path /></svg></div><div class="result-waveform"><svg><path stroke="currentColor" /></svg></div><p class="success-banner"></p><p class="warning-banner"></p><p class="error-banner"></p>';
    for (const selector of [".real-waveform path", ".reference-waveform path"]) {
      expect(getComputedStyle(fixture.querySelector(selector)!).stroke, selector).toBe(rgb(palette["--accent"]));
    }
    expect(getComputedStyle(fixture.querySelector(".selection-waveform path")!).stroke).toBe(rgb(palette["--text-faint"]));
    expect(getComputedStyle(fixture.querySelector(".result-waveform svg")!).color).toBe(rgb(palette["--accent"]));
    for (const [className, token] of [[".success-banner", "--success"], [".warning-banner", "--warning"], [".error-banner", "--danger"]]) {
      expect(getComputedStyle(fixture.querySelector(className)!).color).toBe(rgb(palette[token]));
    }
  });

  it("keeps waveform palette colors in CSS and thumbnail strokes on currentColor", () => {
    for (const source of [playerSource, referenceSource, studioSource, thumbnailSource]) {
      expect(source).not.toMatch(/#[\da-f]{3,8}\b|rgba?\(|hsla?\(|["'](?:green|lime|seagreen|springgreen)["']/i);
    }
    expect(thumbnailSource).toContain('stroke="currentColor"');
  });
});
