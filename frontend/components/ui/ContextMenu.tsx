"use client";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

export type ContextItem =
  | { label: string; icon?: ReactNode; onSelect: () => void; danger?: boolean; disabled?: boolean; hint?: string }
  | "separator";

/**
 * A right-click menu at (x, y). Esc, a click outside, scrolling or choosing an item closes it.
 * Arrow keys move between items (editor-ui: secondary actions live here, not in new buttons).
 */
export default function ContextMenu({
  x,
  y,
  items,
  onClose,
}: {
  x: number;
  y: number;
  items: ContextItem[];
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const left = Math.max(4, Math.min(x, window.innerWidth - el.offsetWidth - 4));
    const top = y + el.offsetHeight > window.innerHeight - 4 ? Math.max(4, y - el.offsetHeight) : y;
    setPos({ left, top });
  }, [x, y]);

  const placed = pos !== null;
  useEffect(() => {
    if (placed) ref.current?.querySelector<HTMLElement>("button:not(:disabled)")?.focus();
  }, [placed]);

  useEffect(() => {
    const down = (e: PointerEvent) => !ref.current?.contains(e.target as Node) && onClose();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    const scroll = () => onClose();
    document.addEventListener("pointerdown", down, true);
    document.addEventListener("keydown", key, true);
    window.addEventListener("wheel", scroll, { passive: true });
    window.addEventListener("resize", scroll);
    return () => {
      document.removeEventListener("pointerdown", down, true);
      document.removeEventListener("keydown", key, true);
      window.removeEventListener("wheel", scroll);
      window.removeEventListener("resize", scroll);
    };
  }, [onClose]);

  const move = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const btns = [...(ref.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
    const i = btns.indexOf(document.activeElement as HTMLButtonElement);
    btns[(i + (e.key === "ArrowDown" ? 1 : -1) + btns.length) % btns.length]?.focus();
  };

  return (
    <div
      ref={ref}
      role="menu"
      className="menu-pop context-menu"
      style={pos ?? { left: x, top: y, visibility: "hidden" }}
      onKeyDown={(e) => {
        e.stopPropagation();
        move(e);
      }}
      onContextMenu={(e) => e.preventDefault()}
    >
      {items.map((it, i) =>
        it === "separator" ? (
          <div key={`s${i}`} role="separator" className="menu-sep" />
        ) : (
          <button
            key={it.label}
            type="button"
            role="menuitem"
            className={`menu-item${it.danger ? " danger" : ""}`}
            disabled={it.disabled}
            title={it.hint}
            onClick={() => {
              onClose();
              it.onSelect();
            }}
          >
            {it.icon && <span className="menu-icon">{it.icon}</span>}
            {it.label}
          </button>
        ),
      )}
    </div>
  );
}
