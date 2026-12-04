import { useEffect, useState } from "react";
import type { DesktopApi } from "./lib/backend";

interface Cover {
  packageName: string;
  src: string;
}

export default function PackageCover({ request, fileId }: { request: DesktopApi["request"]; fileId: number }) {
  // The parent remounts this view when the indexed library or source directory changes.
  const [cover, setCover] = useState<Cover | null>(null);

  useEffect(() => {
    if (!request || cover) return;
    let current = true;
    const timer = window.setTimeout(() => {
      void request<Cover | null>("package_cover", { file_id: fileId }).then((result) => {
        if (current && result?.src && /^data:image\/(jpeg|png|webp);base64,/.test(result.src)) setCover(result);
      }).catch(() => {});
    }, 100);
    return () => { current = false; window.clearTimeout(timer); };
  }, [cover, fileId, request]);

  if (!cover) return null;
  return <figure className="library-cover" aria-label="音效包封面">
    <img className="library-cover__image" src={cover.src} alt={`${cover.packageName} 封面`} onError={() => setCover(null)} />
    <figcaption className="library-cover__name" title={cover.packageName}>{cover.packageName}</figcaption>
  </figure>;
}
