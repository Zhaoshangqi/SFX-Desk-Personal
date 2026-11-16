import { useState } from "react";
import type { AudioFileRecord } from "./contracts";

export type CategoryLanguage = "zh-CN" | "en";
const storageKey = "sfx-desk-category-language";

export function categoryLabel(original: string, translated: string | undefined, language: CategoryLanguage) {
  return language === "zh-CN" && translated?.trim() ? translated : original;
}

export function fileCategoryLabel(file: AudioFileRecord, names?: ReadonlyMap<string, string>) {
  return (file.ucsCatid && names?.get(file.ucsCatid)) || [file.ucsCategory, file.ucsSubcategory].filter(Boolean).join(" › ") || file.ucsCatid || "未分类";
}

export function useCategoryLanguage() {
  const [language, setLanguage] = useState<CategoryLanguage>(() => {
    try { return localStorage.getItem(storageKey) === "en" ? "en" : "zh-CN"; }
    catch { return "zh-CN"; }
  });
  const changeLanguage = (value: CategoryLanguage) => {
    setLanguage(value);
    try { localStorage.setItem(storageKey, value); } catch {}
  };
  return [language, changeLanguage] as const;
}
