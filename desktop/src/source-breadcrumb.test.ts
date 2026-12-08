import { expect, it } from "vitest";
import { indexedFolderKey, sourceBreadcrumb } from "./source-breadcrumb";

const library = { id: "one", name: "Library", rootPath: "\\\\storage\\audio\\SFX" };

it("keeps every ancestor in indexed UNC coordinates, including its library identity", () => {
  expect(sourceBreadcrumb({ libraryId: "one", path: "", parentPath: "//STORAGE/audio/sfx/Pack/Sub" }, library)).toEqual([
    { libraryId: "one", pathPrefix: "\\\\storage\\audio\\SFX", name: "Library" },
    { libraryId: "one", pathPrefix: "\\\\storage\\audio\\SFX\\Pack", name: "Pack" },
    { libraryId: "one", pathPrefix: "\\\\storage\\audio\\SFX\\Pack\\Sub", name: "Sub" },
  ]);
});

it("rejects duplicate folder names from another library, a sibling prefix, and path traversal", () => {
  const row = { libraryId: "one", path: "", parentPath: "\\\\storage\\audio\\SFX-two\\Pack" };
  expect(sourceBreadcrumb(row, library)).toEqual([]);
  expect(sourceBreadcrumb({ ...row, libraryId: "two", parentPath: library.rootPath }, library)).toEqual([]);
  expect(sourceBreadcrumb({ ...row, parentPath: library.rootPath + "\\..\\Pack" }, library)).toEqual([]);
  expect(sourceBreadcrumb({ ...row, parentPath: "F:\\relocated\\Pack" }, library)).toEqual([]);
});

it("supports root-level files, long directories, and case-sensitive local coordinates", () => {
  const file = { libraryId: "one", path: "E:\\wind.wav", parentPath: "" };
  const root = { ...library, rootPath: "E:\\" };
  expect(sourceBreadcrumb(file, root).map((folder) => folder.pathPrefix)).toEqual(["E:\\"]);
  const longName = "a".repeat(140);
  expect(sourceBreadcrumb({ ...file, parentPath: "/SFX/" + longName }, { ...root, rootPath: "/SFX" }).at(-1)?.name).toBe(longName);
  expect(sourceBreadcrumb({ ...file, parentPath: "/sfx/Pack" }, { ...root, rootPath: "/SFX" })).toEqual([]);
});

it("never merges equally named folders from different libraries or POSIX paths", () => {
  const folder = { libraryId: "one", pathPrefix: "E:\\Vault\\Pack", name: "Pack" };
  expect(indexedFolderKey(folder)).toBe(indexedFolderKey({ ...folder, pathPrefix: "e:/VAULT/pack" }));
  expect(indexedFolderKey(folder)).not.toBe(indexedFolderKey({ ...folder, libraryId: "two" }));
  expect(indexedFolderKey({ ...folder, pathPrefix: "/vault/Pack" })).not.toBe(indexedFolderKey({ ...folder, pathPrefix: "/vault/PACK" }));
});
