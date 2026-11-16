import { describe, expect, it } from "vitest";
import * as model from "./search-model";
import type { SearchOptions } from "./organization-model";

const base: SearchOptions = { query: "metal", mode: "hybrid", sort: "relevance", filters: {} };
const auto = { version: 1, mode: "auto" } as const;
const manual = { version: 1, mode: "manual", threshold: .3 } as const;

describe("retrieval policy model", () => {
  it("omits all without injecting fields into legacy saved JSON", () => {
    const legacy = { ...base, filters: { favorite: false } };
    expect(JSON.stringify(model.canonicalSearchOptions(legacy))).toBe(JSON.stringify(legacy));
    expect(model.canonicalSearchOptions({ ...legacy, retrievalPolicy: { version: 1, mode: "all" } })).toEqual(legacy);
    expect(model.normalizeRetrievalPolicy(undefined)).toBeUndefined();
  });
  it("bypasses only an inapplicable invalid draft without changing it or relaxing persisted validation", () => {
    const draft = { mode: "manual", threshold: "" } as const;
    expect(model.retrievalPolicyFromDraft(draft, { mode: "keyword", hasQuery: true })).toBeUndefined();
    expect(model.retrievalPolicyFromDraft(draft, { mode: "hybrid", hasQuery: false })).toBeUndefined();
    expect(draft).toEqual({ mode: "manual", threshold: "" });
    for (const mode of ["hybrid", "semantic", "audio"]) expect(() => model.retrievalPolicyFromDraft(draft, { mode, hasQuery: true })).toThrow();
    expect(() => model.retrievalPolicyFromDraft(draft, { mode: "audio", hasQuery: false })).toThrow();
    expect(() => model.normalizeRetrievalPolicy({ version: 1, mode: "manual", threshold: "" })).toThrow();
    expect(model.retrievalPolicyFromDraft({ mode: "auto", threshold: "" }, { mode: "keyword", hasQuery: true })).toEqual(auto);
  });
  it.each([null, {}, [], "auto", { version: 2, mode: "auto" }, { version: 1, mode: "other" }, { version: 1, mode: "auto", threshold: .3 }, { version: 1, mode: "all", extra: true }, { version: 1, mode: "manual" }, ...[NaN, Infinity, -Infinity, true, ".3", 1.1, -1.1].map((threshold) => ({ version: 1, mode: "manual", threshold }))])("rejects malformed persisted policy %j", (value) => {
    expect(() => model.normalizeRetrievalPolicy(value)).toThrow();
  });
  it.each(["", " ", "NaN", "Infinity", "0x0", "true", "1e", "1.1", "-1.1"])("does not coerce invalid manual draft %j", (threshold) => {
    expect(() => model.retrievalPolicyFromDraft({ mode: "manual", threshold })).toThrow(/-1.*1/);
  });
  it.each([-1, 0, 1, .35])("retains valid finite manual values %s", (threshold) => {
    expect(model.normalizeRetrievalPolicy({ ...manual, threshold })).toEqual({ ...manual, threshold });
    expect(model.retrievalPolicyFromDraft({ mode: "manual", threshold: String(threshold) })).toEqual({ ...manual, threshold });
  });
  it("makes independent policy copies and restores the whole mode/value pair", () => {
    const original = { ...base, retrievalPolicy: { ...manual, threshold: .3 } };
    const normalized = model.canonicalSearchOptions(original);
    original.retrievalPolicy.threshold = .8;
    expect(normalized.retrievalPolicy).toEqual(manual);
    expect(model.retrievalDraftFromPolicy(auto)).toEqual({ mode: "auto", threshold: "" });
    expect(model.retrievalDraftFromPolicy(manual)).toEqual({ mode: "manual", threshold: "0.3" });
    expect(model.retrievalDraftFromPolicy(undefined)).toEqual({ mode: "all", threshold: "" });
  });
  it("separates policies and thresholds in snapshot identity without changing legacy keys", () => {
    expect(model.searchKey(base, null)).toBe(JSON.stringify(["metal", "hybrid", "relevance", null, null, "neutral", [], null]));
    expect(model.searchKey({ ...base, retrievalPolicy: auto }, null)).not.toBe(model.searchKey(base, null));
    expect(model.searchKey({ ...base, retrievalPolicy: manual }, "parent")).not.toBe(model.searchKey({ ...base, retrievalPolicy: { ...manual, threshold: .4 } }, "parent"));
    expect(model.searchKey({ ...base, retrievalPolicy: auto }, "parent")).not.toBe(model.searchKey({ ...base, retrievalPolicy: auto }, null));
  });
  it("canonicalizes explicit all to the exact omitted-policy key", () => {
    expect(model.searchKey({ ...base, retrievalPolicy: { version: 1, mode: "all" } }, null)).toBe(model.searchKey(base, null));
  });
  it("restores the policy as one unit while preserving later changes", () => {
    const target = { ...base, retrievalPolicy: manual };
    expect(model.mergeRestoredOptions(target, base, { ...base, retrievalPolicy: auto }).retrievalPolicy).toEqual(auto);
    expect(model.mergeRestoredOptions(target, { ...base, retrievalPolicy: auto }, base)).not.toHaveProperty("retrievalPolicy");
    expect(model.mergeRestoredOptions(base, base, base)).not.toHaveProperty("retrievalPolicy");
    expect(model.mergeRestoredOptions(target, base, base).retrievalPolicy).toEqual(manual);
  });
});
