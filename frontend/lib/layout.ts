/**
 * Editor panel sizes (icon rail | left panel | preview | properties panel, and timeline height).
 * Pure helpers; the sizes are a per-browser preference kept in localStorage, not project data.
 */

export type Layout = {
  libW: number; // px, library column
  sideW: number; // px, right side panel
  tlH: number; // px, timeline height
  libOpen: boolean;
  sideOpen: boolean;
  /** which panel the left icon rail shows */
  leftTab: LeftTab;
};

export const LEFT_TABS = ["library", "transcript", "captions", "titles", "effects", "audio"] as const;
export type LeftTab = (typeof LEFT_TABS)[number];

export const DEFAULT_LAYOUT: Layout = {
  libW: 280,
  sideW: 300,
  tlH: 260,
  libOpen: true,
  sideOpen: true,
  leftTab: "library",
};

/** Default timeline height for a window `h` px high: room for all lanes on a laptop screen
 * (≈320 px at 768), more on a big one (420 px at 1080), never below the old fixed 260. */
export function defaultTimelineHeight(h: number): number {
  return Math.round(Math.min(420, Math.max(260, h * 0.42)));
}

/** The timeline height to use for a saved layout: one still at the old fixed default (260, so
 * never resized by hand) gets the screen-sized default; a hand-picked height is kept. */
export function savedTimelineHeight(saved: Layout, h: number): number {
  return saved.tlH === 260 ? defaultTimelineHeight(h) : saved.tlH;
}

/** Width of the icon rail at the far left (always shown). */
export const RAIL_PX = 44;

/** Rail click: open that panel, or close the left panel when it is the one already open. */
export function railClick(l: Layout, tab: LeftTab): Pick<Layout, "leftTab" | "libOpen"> {
  if (l.libOpen && l.leftTab === tab) return { leftTab: tab, libOpen: false };
  return { leftTab: tab, libOpen: true };
}

export const SPLITTER_PX = 6;
export const MIN = { libW: 180, sideW: 240, tlH: 140, previewW: 320, previewH: 160 };
/** Side columns never take the preview's room: past these widths they only add empty space. */
export const MAX = { libW: 480, sideW: 520 };
export const HEAD_PX = 48; // editor header (approximate; only used to keep the preview visible)

export const STORAGE_KEY = "easy-video.layout.v1";

const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));

/**
 * Keep every panel usable in a viewport of `w`×`h`: each panel stays within its minimum and the
 * preview never gets narrower than MIN.previewW or lower than MIN.previewH. When the window is too
 * small for both side panels, the side panel gives up width first, then the library.
 */
export function clampLayout(l: Layout, w: number, h: number): Layout {
  const lib = l.libOpen ? l.libW : 0;
  const side = l.sideOpen ? l.sideW : 0;
  const splitters = (l.libOpen ? SPLITTER_PX : 0) + (l.sideOpen ? SPLITTER_PX : 0);
  const room = w - RAIL_PX - MIN.previewW - splitters; // width the two side columns may share
  let sideW = l.sideOpen ? clamp(side, MIN.sideW, Math.min(MAX.sideW, room - (l.libOpen ? MIN.libW : 0))) : l.sideW;
  let libW = l.libOpen ? clamp(lib, MIN.libW, Math.min(MAX.libW, room - (l.sideOpen ? sideW : 0))) : l.libW;
  if (l.sideOpen && l.libOpen && libW + sideW > room) {
    sideW = Math.max(MIN.sideW, room - libW);
    libW = Math.max(MIN.libW, room - sideW);
  }
  const tlH = clamp(l.tlH, MIN.tlH, h - HEAD_PX - MIN.previewH - SPLITTER_PX);
  return { ...l, libW: Math.round(libW), sideW: Math.round(sideW), tlH: Math.round(tlH) };
}

/** Saved layout, or the default for anything missing or malformed. */
export function parseLayout(json: string | null): Layout {
  if (!json) return DEFAULT_LAYOUT;
  try {
    const v = JSON.parse(json) as Partial<Record<keyof Layout, unknown>>;
    const num = (x: unknown, d: number) => (typeof x === "number" && Number.isFinite(x) ? x : d);
    const bool = (x: unknown, d: boolean) => (typeof x === "boolean" ? x : d);
    return {
      libW: num(v.libW, DEFAULT_LAYOUT.libW),
      sideW: num(v.sideW, DEFAULT_LAYOUT.sideW),
      tlH: num(v.tlH, DEFAULT_LAYOUT.tlH),
      libOpen: bool(v.libOpen, true),
      sideOpen: bool(v.sideOpen, true),
      leftTab: LEFT_TABS.includes(v.leftTab as LeftTab) ? (v.leftTab as LeftTab) : DEFAULT_LAYOUT.leftTab,
    };
  } catch {
    return DEFAULT_LAYOUT;
  }
}

/** CSS grid templates for the editor (columns: rail, left panel, splitter, preview, splitter, side). */
export function gridTemplates(l: Layout): { columns: string; rows: string } {
  const lib = l.libOpen ? `${l.libW}px ${SPLITTER_PX}px` : "0px 0px";
  const side = l.sideOpen ? `${SPLITTER_PX}px ${l.sideW}px` : "0px 0px";
  return {
    columns: `${RAIL_PX}px ${lib} minmax(0, 1fr) ${side}`,
    rows: `auto minmax(0, 1fr) ${SPLITTER_PX}px ${l.tlH}px`,
  };
}

export type LayoutPreset = "default" | "preview" | "timeline";
export const LAYOUT_PRESETS: readonly { value: LayoutPreset; label: string }[] = [
  { value: "default", label: "Mặc định" },
  { value: "preview", label: "Xem trước lớn" },
  { value: "timeline", label: "Timeline lớn" },
];

/** The "Bố cục" menu (E5a): panel sizes for a window `h` px high; the open left tab is kept. */
export function presetLayout(preset: LayoutPreset, l: Layout, h: number): Layout {
  const base = { ...l, libW: DEFAULT_LAYOUT.libW, sideW: DEFAULT_LAYOUT.sideW, libOpen: true, sideOpen: true };
  if (preset === "preview") return { ...base, libOpen: false, tlH: Math.round(Math.max(MIN.tlH, h * 0.3)) };
  if (preset === "timeline") return { ...base, tlH: Math.round(h * 0.55) };
  return { ...base, tlH: defaultTimelineHeight(h) };
}
