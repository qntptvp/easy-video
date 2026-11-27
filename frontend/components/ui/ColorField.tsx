"use client";

import { useEffect, useId, useRef, useState } from "react";

/**
 * A colour: the browser's picker plus one-click swatches. Dragging inside the picker updates
 * the preview locally; one commit when the pointer rests (400 ms) or a swatch is clicked, so a
 * drag is one timeline version, not dozens.
 */
export default function ColorField({
  label,
  value,
  onCommit,
  swatches = [],
}: {
  label: string;
  value: string;
  onCommit: (hex: string) => void;
  swatches?: string[];
}) {
  const id = useId();
  const [local, setLocal] = useState(value);
  const [seen, setSeen] = useState(value);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  if (seen !== value) {
    setSeen(value);
    setLocal(value);
  }
  useEffect(() => () => void (timer.current && clearTimeout(timer.current)), []);
  const commitSoon = (hex: string) => {
    setLocal(hex);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => hex.toUpperCase() !== value.toUpperCase() && onCommit(hex.toUpperCase()), 400);
  };
  return (
    <div className="colorfield">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <input id={id} type="color" value={local.toLowerCase()} onChange={(e) => commitSoon(e.target.value)} />
      <span className="swatches" role="group" aria-label={`Màu có sẵn cho ${label.toLowerCase()}`}>
        {swatches.map((c) => (
          <button
            key={c}
            type="button"
            className="swatch"
            style={{ background: c }}
            aria-label={c}
            title={c}
            aria-pressed={c.toUpperCase() === local.toUpperCase()}
            onClick={() => {
              setLocal(c);
              if (c.toUpperCase() !== value.toUpperCase()) onCommit(c.toUpperCase());
            }}
          />
        ))}
      </span>
    </div>
  );
}
