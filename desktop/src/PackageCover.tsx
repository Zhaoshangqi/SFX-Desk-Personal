import { memo, useEffect, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { artworkKey, cancelArtworkRequest, packageArtworkQueue, requestPackageArtwork, resolvePackageArtwork, type PackageArtwork } from "./package-artwork-queue";

function CoverImage({ cover, className, onError }: { cover: PackageArtwork; className?: string; onError?: () => void }) {
  return <img className={className} src={cover.src} alt={`${cover.packageName} 封面`} onError={onError} draggable={false} decoding="async" />;
}

export const PackageThumbnail = memo(function PackageThumbnail({ api, file, root }: { api: DesktopApi; file: AudioFileRecord; root: RefObject<HTMLDivElement | null> }) {
  const slot = useRef<HTMLSpanElement>(null);
  const key = artworkKey(file);
  const [loaded, setLoaded] = useState<{ key: string; api: DesktopApi; cover: PackageArtwork } | null>(null);
  const art = loaded?.api === api && loaded.key === key ? loaded.cover : null;
  useEffect(() => {
    const element = slot.current;
    if (!element || typeof IntersectionObserver === "undefined") return;
    const queue = packageArtworkQueue(api);
    let current = true;
    let unsubscribe: (() => void) | undefined;
    const observer = new IntersectionObserver((entries) => {
      if (!current) return;
      if (entries.some((entry) => entry.target === element && entry.isIntersecting)) {
        unsubscribe ??= queue.subscribe(file, (cover) => setLoaded(cover && { key, api, cover }));
      } else if (unsubscribe) {
        unsubscribe();
        unsubscribe = undefined;
        setLoaded(null);
      }
    }, { root: root.current });
    observer.observe(element);
    return () => { current = false; observer.disconnect(); unsubscribe?.(); };
  }, [api, file, key, root]);
  return <span ref={slot} className="package-thumbnail" aria-hidden="true" title={art?.packageName}>
    {art ? <CoverImage cover={art} onError={() => setLoaded(null)} /> : null}
  </span>;
});

export const PackageGallery = memo(function PackageGallery({ api, files, onOpen }: { api: DesktopApi; files: readonly AudioFileRecord[]; onOpen: (art: PackageArtwork) => void }) {
  const queue = packageArtworkQueue(api);
  useSyncExternalStore(queue.changed, queue.version);
  const packages = new Map<string, PackageArtwork>();
  for (const file of files) {
    const cover = queue.get(file);
    if (cover && !packages.has(cover.packageId)) packages.set(cover.packageId, cover);
  }
  if (!packages.size) return null;
  return <details className="package-gallery">
    <summary>封面 <span>{packages.size}</span></summary>
    <div className="package-gallery__images">{Array.from(packages.values(), (cover) => <button type="button" key={cover.packageId}
      title={cover.packageName} aria-label={`浏览音效包 ${cover.packageName}`} onClick={() => onOpen(cover)}>
      <CoverImage cover={cover} />
    </button>)}</div>
  </details>;
});

export default function PackageCover({ api, file, onOpen }: { api: DesktopApi; file: AudioFileRecord; onOpen: (art: PackageArtwork) => void }) {
  const key = artworkKey(file);
  const owner = useRef<string | null>(null);
  const [loaded, setLoaded] = useState<{ api: DesktopApi; key: string; cover: PackageArtwork } | null>(null);
  const art = loaded?.api === api && loaded.key === key ? loaded.cover : null;

  useEffect(() => {
    if (!api.request) return;
    const ownerId = owner.current ??= `pack-original-${crypto.randomUUID()}`;
    let current = true;
    let operation: ReturnType<typeof requestPackageArtwork> | undefined;
    const timer = window.setTimeout(() => {
      try {
        operation = requestPackageArtwork(api, [file.id], false, ownerId);
        void operation.then((response) => {
          if (!current) return;
          const cover = resolvePackageArtwork(response, file);
          setLoaded(cover && { api, key, cover });
        }).catch(() => {});
      } catch {}
    }, 90);
    return () => { current = false; window.clearTimeout(timer); cancelArtworkRequest(operation); };
  }, [api, key, file]);

  if (!art) return null;
  return <figure className="library-cover" aria-label="音效包封面">
    <button className="library-cover__link" type="button" onClick={() => onOpen(art)} aria-label={`浏览音效包 ${art.packageName}`} title={art.packageName}>
      <CoverImage className="library-cover__image" cover={art} onError={() => setLoaded(null)} />
    </button>
    <figcaption className="library-cover__name" title={art.packageName}>{art.packageName}</figcaption>
  </figure>;
}
