import type { AudioFileRecord, LibraryRecord } from "./contracts";

export interface IndexedFolder {
  libraryId: string;
  pathPrefix: string;
  name: string;
}

function indexedPath(path: string) {
  const normal = path.replaceAll("\\", "/");
  const drive = /^[a-z]:\//i.exec(normal);
  const unc = /^\/\/[^/]+\/[^/]+(?=\/|$)/.exec(normal);
  const anchor = drive?.[0] ?? unc?.[0] ?? (normal.startsWith("/") ? "/" : "");
  if (!anchor || (normal.startsWith("//") && !unc)) return null;
  const parts = normal.slice(anchor.length).split("/").filter(Boolean);
  if (parts.some((part) => part === "." || part === ".." || part.includes("\0"))) return null;
  return { anchor, parts, windows: Boolean(drive || unc) };
}

export function sourceBreadcrumb(file: Pick<AudioFileRecord, "libraryId" | "parentPath" | "path">, library: Pick<LibraryRecord, "id" | "rootPath" | "name"> | undefined): IndexedFolder[] {
  if (!library || file.libraryId !== library.id) return [];
  const root = indexedPath(library.rootPath);
  const parent = indexedPath(file.parentPath || file.path.replace(/[^\\/]*$/, ""));
  if (!root || !parent || root.windows !== parent.windows) return [];
  const same = (left: string, right: string) => root.windows ? left.toLowerCase() === right.toLowerCase() : left === right;
  if (!same(root.anchor, parent.anchor) || root.parts.some((part, i) => parent.parts[i] === undefined || !same(part, parent.parts[i]))) return [];
  const separator = root.windows ? "\\" : "/";
  let pathPrefix = (root.anchor + (root.parts.length && !root.anchor.endsWith("/") ? "/" : "") + root.parts.join("/")).replaceAll("/", separator);
  const folders: IndexedFolder[] = [{ libraryId: library.id, pathPrefix, name: library.name }];
  for (const name of parent.parts.slice(root.parts.length)) {
    pathPrefix += (pathPrefix.endsWith(separator) ? "" : separator) + name;
    folders.push({ libraryId: library.id, pathPrefix, name });
  }
  return folders;
}

export function indexedFolderKey(folder: IndexedFolder) {
  const path = folder.pathPrefix.replaceAll("\\", "/");
  return JSON.stringify([folder.libraryId, /^(?:[a-z]:\/|\/\/)/i.test(path) ? path.toLowerCase() : path]);
}
