"use client";

import { useRef, useState, type ReactNode } from "react";

import { dragMove, dragRotation, dragScale, dragWidth, type Pt } from "@/lib/element-math";

/** `width`: set only when a side handle changed a text box width (frame fractions). */
export type ElementChange = { x: number; y: number; rotation: number; factor: number; width?: number };

type Drag = {
  mode: "move" | "resize" | "rotate" | "width";
  start: Pt;
  centre: Pt;
  frame: DOMRect;
  base: Pt;
  baseWidth: number;
  live: ElementChange;
};

/**
 * An element on the preview frame that can be moved, resized and rotated (any element: image,
 * video, text). Positioned by its centre (x, y in frame fractions), rotated clockwise.
 * While dragging only the preview changes; one `onCommit` on release.
 *
 * `x`/`y` null: the element is laid out by its class (text in a template's fixed place); the
 * first drag measures where it is and makes it free.
 *
 * `boxWidth` (text only): the text box width in frame fractions; given (even null = as wide as
 * its text), the element gets side handles that change it. `overflow`: drawn with a red outline
 * (it crosses the frame edge), selected or not.
 */
export default function FreeElement({
  x,
  y,
  rotation,
  flipH = false,
  flipV = false,
  opacity = 1,
  width,
  height,
  boxWidth,
  overflow = false,
  className,
  selected,
  onSelect,
  onCommit,
  onContextMenu,
  children,
}: {
  x: number | null;
  y: number | null;
  rotation: number;
  flipH?: boolean;
  flipV?: boolean;
  opacity?: number;
  width?: string; // CSS size (e.g. "30%"); omitted = sized by its content (text)
  height?: string;
  boxWidth?: number | null;
  overflow?: boolean;
  className?: string;
  selected: boolean;
  onSelect: () => void;
  onCommit: (c: ElementChange) => void;
  /** right click: select, then the editor shows the element's menu */
  onContextMenu?: (e: React.MouseEvent) => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);

  const begin = (mode: Drag["mode"], e: React.PointerEvent) => {
    e.stopPropagation();
    e.preventDefault();
    try {
      (e.target as Element).setPointerCapture(e.pointerId);
    } catch {
      // some pointers cannot be captured; dragging still works over the element
    }
    onSelect();
    const el = ref.current;
    const frameEl = el?.closest(".preview-frame");
    if (!el || !frameEl) return;
    const frame = frameEl.getBoundingClientRect();
    const r = el.getBoundingClientRect(); // the rotated box: its centre is the element's centre
    const centre = { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    const base = {
      x: x ?? (centre.x - frame.left) / frame.width,
      y: y ?? (centre.y - frame.top) / frame.height,
    };
    setDrag({
      mode,
      start: { x: e.clientX, y: e.clientY },
      centre,
      frame,
      base,
      // offsetWidth: the layout width, before rotation and scale
      baseWidth: boxWidth ?? el.offsetWidth / frame.width,
      live: { ...base, rotation, factor: 1 },
    });
  };
  const move = (e: React.PointerEvent) => {
    if (!drag) return;
    const now = { x: e.clientX, y: e.clientY };
    const live = { ...drag.live };
    if (drag.mode === "move") {
      Object.assign(
        live,
        dragMove(drag.base, now.x - drag.start.x, now.y - drag.start.y, drag.frame.width, drag.frame.height),
      );
    } else if (drag.mode === "resize") {
      live.factor = dragScale(drag.centre, drag.start, now);
    } else if (drag.mode === "width") {
      live.width = dragWidth(drag.centre, drag.start, now, rotation, drag.baseWidth);
    } else {
      live.rotation = dragRotation(drag.centre, drag.start, now, rotation, e.shiftKey);
    }
    setDrag({ ...drag, live });
  };
  const end = (e: React.PointerEvent) => {
    e.stopPropagation();
    if (!drag) return;
    const { live, base, mode } = drag;
    setDrag(null);
    const changed =
      (mode === "move" && (live.x !== base.x || live.y !== base.y)) ||
      (mode === "resize" && Math.abs(live.factor - 1) > 0.005) ||
      (mode === "rotate" && live.rotation !== rotation) ||
      (mode === "width" && live.width !== undefined && Math.abs(live.width - drag.baseWidth) > 0.002);
    if (changed) onCommit(live);
  };

  const cx = drag ? drag.live.x : x;
  const cy = drag ? drag.live.y : y;
  const rot = drag ? drag.live.rotation : rotation;
  const factor = drag?.mode === "resize" ? drag.live.factor : 1;
  const placed = cx !== null && cy !== null;
  const liveBox = drag?.mode === "width" ? drag.live.width : boxWidth;
  const boxCss = liveBox != null ? `${liveBox * 100}%` : width;
  const style: React.CSSProperties = {
    opacity,
    ...(placed
      ? {
          position: "absolute",
          left: `${cx * 100}%`,
          top: `${cy * 100}%`,
          width: boxCss,
          height,
          transform: `translate(-50%, -50%) rotate(${rot}deg) scale(${factor})`,
        }
      : { width: boxCss, transform: `rotate(${rot}deg) scale(${factor})` }),
  };

  return (
    <div
      ref={ref}
      className={`free-el${selected ? " selected" : ""}${overflow ? " overflow" : ""}${className ? ` ${className}` : ""}`}
      style={style}
      title={
        boxWidth !== undefined
          ? "Kéo để dời · hai cạnh bên: đổi chiều rộng (chữ tự xuống dòng) · góc dưới phải: đổi cỡ chữ · chấm tròn: xoay (giữ Shift: bước 15°)"
          : "Kéo để dời · góc dưới phải: đổi cỡ · chấm tròn: xoay (giữ Shift: bước 15°)"
      }
      onClick={(e) => e.stopPropagation()}
      onContextMenu={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onSelect();
        onContextMenu?.(e);
      }}
      onPointerDown={(e) => e.button === 0 && begin("move", e)}
      onPointerMove={move}
      onPointerUp={end}
    >
      <div className="free-el-body" style={{ transform: `scale(${flipH ? -1 : 1}, ${flipV ? -1 : 1})` }}>
        {children}
      </div>
      {selected && (
        <>
          <span
            className="free-el-rotate"
            onPointerDown={(e) => begin("rotate", e)}
            onPointerMove={move}
            onPointerUp={end}
          />
          {boxWidth !== undefined &&
            (["left", "right"] as const).map((side) => (
              <span
                key={side}
                className={`free-el-width ${side}`}
                onPointerDown={(e) => begin("width", e)}
                onPointerMove={move}
                onPointerUp={end}
              />
            ))}
          <span
            className="free-el-resize"
            onPointerDown={(e) => begin("resize", e)}
            onPointerMove={move}
            onPointerUp={end}
          />
        </>
      )}
    </div>
  );
}
