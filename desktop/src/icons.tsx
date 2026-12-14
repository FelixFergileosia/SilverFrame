const base = { width: 20, height: 20, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor",
  strokeWidth: 1.6, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };

const paths = {
  grid: "M2 2h6v6H2z M12 2h6v6h-6z M2 12h6v6H2z M12 12h6v6h-6z",
  film: "M2 3h16v14H2z M6 3v14 M14 3v14 M2 8h4 M2 12h4 M14 8h4 M14 12h4",
  voice: "M2 8v4 M6 5v10 M10 2v16 M14 6v8 M18 8v4",
  link: "M8 6l2.7-2.7a4.2 4.2 0 0 1 6 6L14 12a4.2 4.2 0 0 1-6 0 M12 14l-2.7 2.7a4.2 4.2 0 0 1-6-6L6 8a4.2 4.2 0 0 1 6 0",
  queue: "M2 4h16 M2 10h13 M2 16h9",
  server: "M2 2h16v6H2z M2 12h16v6H2z M5 5h.5 M5 15h.5",
  refresh: "M17 3v6h-6 M17 9a7 7 0 1 0-1.5 5",
  copy: "M7 7h11v11H7z M13 4V2H2v11h2",
  next: "M7 4l6 6-6 6",
  warning: "M10 2l9 16H1z M10 8v4 M10 15v.1",
  shield: "M10 2l8 3v5c0 4-5 7-8 8-3-1-8-4-8-8V5z M6.5 9.5l2.5 2.5 4.5-5",
  style: "M14 10a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M10 1v2 M10 17v2 M1 10h2 M17 10h2 M4 4l1 1 M15 15l1 1 M4 16l1-1 M15 5l1-1",
  check: "M3 10l5 5 9-10",
  clock: "M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0 M10 5v5l3 2",
  play: "M5 3l11 7-11 7z",
  lock: "M4 9h12v9H4z M6 9V6a4 4 0 0 1 8 0v3",
  search: "M14 8A6 6 0 1 1 2 8a6 6 0 1 1 12 0 M13 13l5 5",
  start: "M12 1L3 11h6l-1 8 9-11h-6z",
  home: "M2 9l8-7 8 7M4 8v10h4v-6h4v6h4V8",
  download: "M10 2v11M5 8l5 5 5-5M3 17h14",
  github: "M7 17c-4 1-4-2-5-2m10 4v-3c0-1-.3-1.5-.8-2 3-.4 5-1.7 5-5 0-1.4-.6-2.5-1.1-3 .3-1 .3-2-.1-3-1-.1-2 .4-3 1a11 11 0 0 0-5 0c-1-.6-2-1.1-3-1-.4 1-.4 2-.1 3C3.4 6.5 3 7.6 3 9c0 3.3 2 4.6 5 5-.5.5-.8 1-.8 2v3",
  external: "M11 2h7v7M18 2l-9 9M8 4H3v13h13v-5",
  music: "M8 15V4l10-2v10M8 15a3 2 0 1 1-6 0 3 2 0 1 1 6 0M18 12a3 2 0 1 1-6 0 3 2 0 1 1 6 0",
  volume: "M2 8h3l5-4v12l-5-4H2zM13 7a4 4 0 0 1 0 6M16 4a8 8 0 0 1 0 12",
};

export function Icon({ name, size = 16 }: { name: keyof typeof paths; size?: number }) {
  return <svg {...base} width={size} height={size}><path d={paths[name]} /></svg>;
}

const win = { width: 10, height: 10, viewBox: "0 0 10 10", fill: "none", stroke: "currentColor", strokeWidth: 1, "aria-hidden": true };

export const MinimizeIcon = () => <svg {...win}><path d="M0 5.5h10" /></svg>;
export const MaximizeIcon = () => <svg {...win}><rect x="0.5" y="0.5" width="9" height="9" /></svg>;
export const RestoreIcon = () => (
  <svg {...win}><rect x="0.5" y="2.5" width="7" height="7" /><path d="M2.5 2.5v-2h7v7h-2" /></svg>
);
export const CloseIcon = () => <svg {...win}><path d="M0.5 0.5l9 9M9.5 0.5l-9 9" /></svg>;
