// Glyphs drawn for this app, one per page and named for what the page holds:
// a pulse line (service health), a waveform (narration), two linked nodes (agents connected
// to the service), and stacked rows with a progress tick (the job queue).

const base = { width: 20, height: 20, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor",
  strokeWidth: 1.6, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };

export const PulseIcon = () => (
  <svg {...base}><path d="M2 10.5h3.5l2-5 3 9 2.2-6 1.3 2H18" /></svg>
);

export const WaveIcon = () => (
  <svg {...base}><path d="M3 8v4M6.5 5v10M10 3v14M13.5 6v8M17 8.5v3" /></svg>
);

export const LinkIcon = () => (
  <svg {...base}><rect x="2.5" y="3" width="6" height="5" rx="1.2" /><rect x="11.5" y="12" width="6" height="5" rx="1.2" />
    <path d="M5.5 8v3.5a1 1 0 0 0 1 1h5" /></svg>
);

export const QueueIcon = () => (
  <svg {...base}><path d="M3 5h14M3 10h14M3 15h8" /><path d="M14.5 13.5l1.5 1.5 2.5-3" /></svg>
);

const win = { width: 10, height: 10, viewBox: "0 0 10 10", fill: "none", stroke: "currentColor", strokeWidth: 1, "aria-hidden": true };

export const MinimizeIcon = () => <svg {...win}><path d="M0 5.5h10" /></svg>;
export const MaximizeIcon = () => <svg {...win}><rect x="0.5" y="0.5" width="9" height="9" /></svg>;
export const RestoreIcon = () => (
  <svg {...win}><rect x="0.5" y="2.5" width="7" height="7" /><path d="M2.5 2.5v-2h7v7h-2" /></svg>
);
export const CloseIcon = () => <svg {...win}><path d="M0.5 0.5l9 9M9.5 0.5l-9 9" /></svg>;
