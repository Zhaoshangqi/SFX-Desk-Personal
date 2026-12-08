import type { ReactNode } from "react";

const marks = {
  stop: <rect x="7" y="7" width="10" height="10" rx="1" fill="currentColor" stroke="none" />,
  zoom: <><circle cx="10" cy="10" r="5.5" /><path d="m14 14 5 5M10 7.5v5M7.5 10h5" /></>,
  fit: <path d="M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5" />,
  clear: <><path d="M4 5v14m16-14v14m-11-10 6 6m0-6-6 6" /></>,
  reset: <path d="M3 11a9 9 0 1 1 2.6 6.4M3 5v6h6" />,
  regionPlay: <><path d="M3 6v12m18-12v12" /><path d="m10 8 6 4-6 4z" fill="currentColor" stroke="none" /></>,
  copy: <><rect x="8" y="8" width="12" height="12" rx="2" /><path d="M16 4H6a2 2 0 0 0-2 2v10" /></>,
} satisfies Record<string, ReactNode>;

export default function WaveformToolIcon({ icon }: { icon: keyof typeof marks }) {
  return <svg aria-hidden="true" width="15" height="15" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{marks[icon]}</svg>;
}
