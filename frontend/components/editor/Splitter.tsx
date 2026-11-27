"use client";

import { useRef } from "react";

/**
 * A drag handle between two panels. Reports the pointer movement since the drag started
 * (`delta` px; + = right/down) so the parent computes sizes from the size at drag start.
 * Double-click resets.
 */
export default function Splitter({
  orientation,
  area,
  onStart,
  onDrag,
  onEnd,
  onReset,
  title,
}: {
  orientation: "vertical" | "horizontal"; // vertical = a column divider (drag left/right)
  area: string; // grid-area name
  onStart: () => void;
  onDrag: (delta: number) => void;
  onEnd: () => void;
  onReset: () => void;
  title: string;
}) {
  const start = useRef<number | null>(null);
  const pos = (e: React.PointerEvent) => (orientation === "vertical" ? e.clientX : e.clientY);
  return (
    <div
      className={`splitter ${orientation}`}
      style={{ gridArea: area }}
      role="separator"
      aria-orientation={orientation}
      title={title}
      onPointerDown={(e) => {
        e.preventDefault();
        try {
          (e.target as Element).setPointerCapture(e.pointerId);
        } catch {
          // synthetic events cannot be captured; dragging still works while over the handle
        }
        start.current = pos(e);
        onStart();
      }}
      onPointerMove={(e) => {
        if (start.current !== null) onDrag(pos(e) - start.current);
      }}
      onPointerUp={() => {
        if (start.current === null) return;
        start.current = null;
        onEnd();
      }}
      onDoubleClick={onReset}
    />
  );
}
