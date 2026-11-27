"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";

/**
 * A button that opens a small popover: menu items (`MenuItem`) and/or a few fields.
 * Positioned `fixed` from the trigger so scrolling containers (the timeline) do not clip it.
 * Closes on Esc, on a click outside and after a `MenuItem` is chosen; focus returns to the trigger.
 */
export default function Menu({
  label,
  trigger,
  children,
  align = "start",
  disabled = false,
  className,
  popClassName,
}: {
  /** accessible name and tooltip of the trigger */
  label: string;
  /** what the trigger shows (icon or text) */
  trigger: ReactNode;
  children: ReactNode | ((close: () => void) => ReactNode);
  align?: "start" | "end";
  disabled?: boolean;
  className?: string;
  /** extra class for the popover (e.g. a wider panel) */
  popClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const triggerId = useId();

  // no ref access here: `close` is handed to the children while rendering
  const close = () => {
    setOpen(false);
    document.getElementById(triggerId)?.focus();
  };

  useLayoutEffect(() => {
    if (!open || !btn.current || !pop.current) return;
    const r = btn.current.getBoundingClientRect();
    const w = pop.current.offsetWidth;
    const h = pop.current.offsetHeight;
    let left = align === "end" ? r.right - w : r.left;
    left = Math.max(4, Math.min(left, window.innerWidth - w - 4));
    const below = r.bottom + 4;
    const top = below + h > window.innerHeight - 4 ? Math.max(4, r.top - h - 4) : below;
    setPos({ left, top });
  }, [open, align]);

  // once placed (it is measured hidden first, and hidden elements cannot take focus),
  // focus the first control inside so the keyboard can continue
  const placed = pos !== null;
  useEffect(() => {
    if (open && placed) pop.current?.querySelector<HTMLElement>("button, input, select")?.focus();
  }, [open, placed]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!pop.current?.contains(t) && !btn.current?.contains(t)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
        btn.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  return (
    <>
      <button
        ref={btn}
        id={triggerId}
        type="button"
        className={`menu-trigger${className ? ` ${className}` : ""}`}
        aria-label={label}
        title={label}
        aria-haspopup="true"
        aria-expanded={open}
        disabled={disabled}
        onClick={(e) => {
          e.stopPropagation();
          setPos(null);
          setOpen((o) => !o);
        }}
      >
        {trigger}
      </button>
      {open && (
        <div
          ref={pop}
          className={`menu-pop${popClassName ? ` ${popClassName}` : ""}`}
          style={pos ? { left: pos.left, top: pos.top } : { visibility: "hidden", left: 0, top: 0 }}
          onClick={(e) => e.stopPropagation()}
          onPointerDown={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
        >
          {typeof children === "function" ? children(close) : children}
        </div>
      )}
    </>
  );
}

/** One action in a `Menu`: wraps a button so the menu closes after it runs. */
export function MenuItem({
  children,
  onSelect,
  close,
  danger = false,
  disabled = false,
}: {
  children: ReactNode;
  onSelect: () => void;
  close: () => void;
  danger?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className={`menu-item${danger ? " danger" : ""}`}
      disabled={disabled}
      onClick={() => {
        close();
        onSelect();
      }}
    >
      {children}
    </button>
  );
}
