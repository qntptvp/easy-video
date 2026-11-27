/**
 * Text element look (schema v5 TitleStyle) → CSS for the preview, matching the ASS render:
 * sizes are pixels at 1080p, so they become `cqh` of the preview frame (1080 px = 100cqh).
 * Pure.
 */

export type TitleStyleLike = {
  font?: string;
  bold?: boolean;
  italic?: boolean;
  color?: string;
  outline?: number;
  outline_color?: string;
  shadow?: number;
  shadow_color?: string;
  box?: boolean;
  box_color?: string;
  box_opacity?: number;
  box_padding?: number;
  fade_ms?: number;
};

/** Defaults of TitleStyle (backend app/schemas/timeline.py). */
export const STYLE_DEFAULTS: Required<TitleStyleLike> = {
  font: "Arial",
  bold: true,
  italic: false,
  color: "#FFFFFF",
  outline: 4,
  outline_color: "#000000",
  shadow: 0,
  shadow_color: "#000000",
  box: false,
  box_color: "#000000",
  box_opacity: 0.7,
  box_padding: 14,
  fade_ms: 250,
};

/** Fonts allowed by the backend (installed with Windows, complete for Vietnamese). */
export const TITLE_FONTS = [
  "Arial",
  "Segoe UI",
  "Tahoma",
  "Verdana",
  "Times New Roman",
  "Georgia",
  "Bahnschrift",
  "Cambria",
  "Calibri",
] as const;

/** Colours offered as one-click swatches next to the colour picker. */
export const SWATCHES = ["#FFFFFF", "#000000", "#FFE600", "#FFD400", "#D62828", "#1E5EFF", "#2EC27E", "#FF7A00"];

const cqh = (px1080: number) => `${Math.round((px1080 / 1080) * 100 * 1000) / 1000}cqh`;

/** #RRGGBB + opacity → rgba(). */
export function rgba(hex: string, opacity: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${Math.round(opacity * 1000) / 1000})`;
}

/** Fill in defaults (a partial or missing style = the backend's defaults). */
export function fullStyle(s: TitleStyleLike | null | undefined): Required<TitleStyleLike> {
  return { ...STYLE_DEFAULTS, ...(s ?? {}) };
}

/**
 * CSS of a styled text element. The outline is a stroke painted under the fill (so it grows
 * outwards like libass's), the shadow a text-shadow offset to the bottom right, the box a
 * background with padding.
 */
export function titleCss(style: TitleStyleLike, sizePx1080: number): Record<string, string> {
  const s = fullStyle(style);
  const css: Record<string, string> = {
    fontFamily: `"${s.font}", sans-serif`,
    fontWeight: s.bold ? "700" : "400",
    fontStyle: s.italic ? "italic" : "normal",
    fontSize: cqh(sizePx1080),
    color: s.color,
    lineHeight: "1.15",
  };
  if (s.outline > 0) {
    css.WebkitTextStroke = `${cqh(s.outline * 2)} ${s.outline_color}`;
    css.paintOrder = "stroke fill";
  }
  if (s.shadow > 0) css.textShadow = `${cqh(s.shadow)} ${cqh(s.shadow)} 0 ${rgba(s.shadow_color, 0.5)}`;
  if (s.box) {
    css.background = rgba(s.box_color, s.box_opacity);
    css.padding = cqh(s.box_padding);
  }
  return css;
}
