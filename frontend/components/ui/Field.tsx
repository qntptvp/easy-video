"use client";

import { useId, useRef, useState } from "react";

import { normalizeNum, parseNum, scrubNum, stepNum, type NumSpec } from "@/lib/field-math";

/**
 * A labelled number field with a unit. Commits once (on Enter, blur, arrow keys or the end of a
 * label drag), never per keystroke: each commit is one timeline operation.
 * Typed alternative to every drag gesture; dragging the label left/right scrubs the value.
 */
export default function Field({
  label,
  value,
  unit,
  onCommit,
  min,
  max,
  step = 1,
  decimals = 2,
  width = 56,
  hint,
  disabled = false,
}: {
  label: string;
  value: number;
  unit?: string;
  onCommit: (v: number) => void;
  min?: number;
  max?: number;
  step?: number;
  decimals?: number;
  width?: number;
  /** tooltip explaining the value */
  hint?: string;
  disabled?: boolean;
}) {
  const id = useId();
  const spec: NumSpec = { min, max, step, decimals };
  const [text, setText] = useState(String(value));
  const [seen, setSeen] = useState(value);
  const [scrub, setScrub] = useState<{ x: number; live: number } | null>(null);
  const startX = useRef(0);
  if (seen !== value) {
    setSeen(value);
    setText(String(value));
  }

  const commit = (v: number) => {
    const n = normalizeNum(v, spec);
    setText(String(n));
    if (n !== value) onCommit(n);
  };
  const cancelled = useRef(false);
  const commitText = () => {
    if (cancelled.current) {
      cancelled.current = false;
      return;
    }
    const v = parseNum(text);
    if (v === null) setText(String(value));
    else commit(v);
  };

  return (
    <span className={`field${disabled ? " disabled" : ""}`} title={hint}>
      <label
        htmlFor={id}
        className="field-label"
        onPointerDown={(e) => {
          if (disabled || e.button !== 0) return;
          e.preventDefault();
          (e.target as Element).setPointerCapture?.(e.pointerId);
          startX.current = e.clientX;
          setScrub({ x: e.clientX, live: value });
        }}
        onPointerMove={(e) => {
          if (scrub) setScrub({ ...scrub, live: scrubNum(value, e.clientX - startX.current, spec, e.shiftKey) });
        }}
        onPointerUp={() => {
          if (!scrub) return;
          const v = scrub.live;
          setScrub(null);
          if (v !== value) commit(v);
          else document.getElementById(id)?.focus();
        }}
      >
        {label}
      </label>
      <input
        id={id}
        className="field-input mono"
        inputMode="decimal"
        autoComplete="off"
        spellCheck={false}
        disabled={disabled}
        style={{ width }}
        value={scrub ? String(scrub.live) : text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commitText}
        onKeyDown={(e) => {
          e.stopPropagation(); // typing here must not trigger editor shortcuts
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          else if (e.key === "Escape") {
            cancelled.current = true; // the blur below must not save the edited text
            setText(String(value));
            (e.target as HTMLInputElement).blur();
          } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
            e.preventDefault();
            const base = parseNum(text) ?? value;
            commit(stepNum(base, e.key === "ArrowUp" ? 1 : -1, spec, e.shiftKey));
          }
        }}
      />
      {unit && <span className="field-unit">{unit}</span>}
    </span>
  );
}
