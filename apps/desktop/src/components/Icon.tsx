// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
// Small inline icon set (stroke icons, 20px grid) so the app has no icon dependency.
const PATHS: Record<string, string> = {
  select: "M5 3l11 6.5-5 1.5-2 5z",
  wall: "M3 6h14M3 14h14M3 6v8M17 6v8",
  door: "M5 17V4h7v13M5 17h11M12 4a9 9 0 0 1 5 8",
  window: "M3 6h14v8H3zM3 10h14M10 6v8",
  calibrate: "M3 14l11-11 3 3-11 11zM6 11l1.5 1.5M8.5 8.5L10 10M11 6l1.5 1.5",
  undo: "M7 5L3 9l4 4M3 9h9a5 5 0 0 1 0 10h-2",
  redo: "M13 5l4 4-4 4M17 9H8a5 5 0 0 0 0 10h2",
  back: "M12 4l-6 6 6 6",
  download: "M10 3v10M6 9l4 4 4-4M4 17h12",
  heat: "M10 3c2 3 5 5 5 9a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-8z",
  trash: "M4 6h12M8 6V4h4v2M6 6l1 11h6l1-11",
  plus: "M10 4v12M4 10h12",
  close: "M5 5l10 10M15 5L5 15",
  chat: "M4 4h12v9H9l-4 3v-3H4z",
  send: "M3 10l14-6-5 14-2.5-5.5z",
  roof: "M2 10l8-6 8 6M4 9v8h12V9",
  check: "M4 10l4 4 8-8",
  chip: "M6 6h8v8H6zM8 3v3M12 3v3M8 14v3M12 14v3M3 8h3M3 12h3M14 8h3M14 12h3",
  refresh: "M16 10a6 6 0 1 1-2-4.5M16 3v4h-4",
  upload: "M10 14V4M6 8l4-4 4 4M4 17h12",
  house: "M3 9l7-6 7 6v8H3zM8 17v-5h4v5",
  sparkle: "M10 3l1.6 4.4L16 9l-4.4 1.6L10 15l-1.6-4.4L4 9l4.4-1.6zM15.5 13.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z",
  camera: "M3 7h3l1.5-2h5L14 7h3v9H3zM10 14a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  film: "M3 4h14v12H3zM6 4v12M14 4v12M3 8h3M3 12h3M14 8h3M14 12h3",
  play: "M6 4l10 6-10 6z",
  stop: "M5 5h10v10H5z",
  folder: "M3 6h5l2 2h7v8H3z",
  box: "M10 3l7 4v6l-7 4-7-4V7zM3 7l7 4 7-4M10 11v6",
  trace: "M3 15l4-4M8 4l8 8-3 3-8-8zM8 4l2-2 8 8-2 2",
  scan: "M3 7V4h3M14 4h3v3M17 13v3h-3M6 16H3v-3M3 10h14",
  stair: "M3 17h4v-4h4V9h4V5h2",
  layers: "M10 3l7 4-7 4-7-4zM3 11l7 4 7-4M3 14.5l7 4 7-4",
  rupee: "M6 4h9M6 8h9M6 4c5 0 7 1.5 7 4s-3 4-7 4l7 6",
  shield: "M10 3l6 2v5c0 4-3 6.5-6 7.5C7 16.5 4 14 4 10V5z M7.5 10l2 2 3.5-4",
  branch: "M6 3v14M6 13c0-4 8-2 8-7M14 6a2 2 0 1 0 0-.1M6 17a2 2 0 1 0 0-.1",
  compare: "M3 5h6v10H3zM11 5h6v10h-6z",
  sheet: "M5 3h7l3 3v11H5zM12 3v3h3M7 10h6M7 13h6",
};

export function Icon({ name, size = 18 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.6}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name] ?? ""} />
    </svg>
  );
}
