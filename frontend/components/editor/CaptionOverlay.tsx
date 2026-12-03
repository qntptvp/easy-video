"use client";

import { useEffect, useRef, useState } from "react";

import type { Schemas } from "@/lib/api";
import { assFontScale } from "@/lib/title-style";

type Style = Schemas["CaptionStyle"];

/** Hex #RRGGBB → rgba() with the given alpha. */
function rgba(hex: string, alpha: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

/**
 * Preview of the current caption over the video, styled like the render (ASS) as closely as
 * HTML allows. Sizes are for a 1080-pixel-high frame, scaled to the displayed picture, which is
 * letterboxed inside the stage like the <video> elements (object-fit: contain).
 */
export default function CaptionOverlay({
  text,
  words,
  style,
  outputWidth,
  outputHeight,
}: {
  text: string | null;
  /** with a highlight colour: the words, `on` while spoken (see lib/caption-words) */
  words?: { text: string; on: boolean }[] | null;
  style: Style;
  outputWidth: number;
  outputHeight: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = ref.current?.parentElement;
    if (!el) return;
    const ro = new ResizeObserver(() => setBox({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // displayed picture rectangle inside the stage
  const scale = Math.min(box.w / outputWidth, box.h / outputHeight) || 0;
  const picW = outputWidth * scale;
  const picH = outputHeight * scale;
  const k = picH / 1080;
  const size = Math.max(1, (style.size ?? 48) * k * assFontScale(style.font ?? "Arial"));
  const outline = (style.outline ?? 3) * k;
  const margin = (style.margin_v ?? 60) * k;
  const color = style.color ?? "#FFFFFF";
  const outlineColor = style.outline_color ?? "#000000";
  const position = style.position ?? "bottom";
  const shadow =
    !style.box && outline > 0
      ? [-1, 0, 1]
          .flatMap((x) => [-1, 0, 1].map((y) => [x, y]))
          .filter(([x, y]) => x || y)
          .map(([x, y]) => `${x * outline}px ${y * outline}px 0 ${outlineColor}`)
          .join(", ")
      : "none";

  return (
    <div
      ref={ref}
      className="caption-overlay"
      style={{
        width: picW,
        height: picH,
        left: (box.w - picW) / 2,
        top: (box.h - picH) / 2,
        justifyContent: position === "top" ? "flex-start" : position === "middle" ? "center" : "flex-end",
        padding: `${position === "middle" ? 0 : margin}px ${40 * k}px`,
      }}
    >
      {text && (
        <span
          style={{
            fontFamily: `"${style.font ?? "Arial"}", Arial, sans-serif`,
            fontSize: size,
            fontWeight: style.bold ? 700 : 400,
            color,
            textShadow: shadow,
            background: style.box ? rgba(outlineColor, 0.62) : "transparent",
            padding: style.box ? `${0.1 * size}px ${0.25 * size}px` : 0,
            lineHeight: 1.2,
            textAlign: "center",
            whiteSpace: "pre-wrap",
          }}
        >
          {words && style.highlight
            ? words.map((w, i) => (
                <span key={i} style={w.on ? { color: style.highlight ?? undefined } : undefined}>
                  {i > 0 && " "}
                  {w.text}
                </span>
              ))
            : text}
        </span>
      )}
    </div>
  );
}
