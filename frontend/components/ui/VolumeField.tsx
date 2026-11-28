"use client";

import { Minus, Plus, Volume2, VolumeX } from "lucide-react";
import { useId, useState } from "react";

export const MUTE_DB = -60; // the lowest volume the schema allows: silent in practice
const MAX_DB = 12;

/** "−6 dB", "+3 dB", "0 dB", or "tắt" at the bottom of the range. */
export function dbLabel(db: number): string {
  if (db <= MUTE_DB) return "tắt";
  const r = Math.round(db * 10) / 10;
  return `${r > 0 ? "+" : r < 0 ? "−" : ""}${Math.abs(r)} dB`;
}

/**
 * Volume in dB: a slider with − / + buttons (1 dB each) and a mute button.
 * Commits once per gesture (slider released, key released, button pressed): each commit is one
 * undoable timeline operation. Double-click the label: back to 0 dB.
 */
export default function VolumeField({
  label,
  value,
  onCommit,
  disabled = false,
  hint = "0 dB = giữ nguyên, −6 dB ≈ nhỏ một nửa. Bấm đúp vào nhãn để về 0",
}: {
  label: string;
  value: number;
  onCommit: (db: number) => void;
  disabled?: boolean;
  hint?: string;
}) {
  const id = useId();
  const [live, setLive] = useState<number | null>(null); // while the slider is held
  const [beforeMute, setBeforeMute] = useState(0);
  const shown = live ?? value;
  const muted = value <= MUTE_DB;

  const commit = (v: number) => {
    const n = Math.max(MUTE_DB, Math.min(MAX_DB, Math.round(v * 10) / 10));
    setLive(null);
    if (n !== value) onCommit(n);
  };
  const toggleMute = () => {
    if (muted) return commit(beforeMute > MUTE_DB ? beforeMute : 0);
    setBeforeMute(value);
    commit(MUTE_DB);
  };

  return (
    <div className={`volume-field ${disabled ? "disabled" : ""}`} title={hint}>
      <label htmlFor={id} className="field-label" onDoubleClick={() => !disabled && commit(0)}>
        {label}
      </label>
      <button
        type="button"
        className="icon-btn"
        aria-label={`${label}: nhỏ đi 1 dB`}
        title="Nhỏ đi 1 dB"
        disabled={disabled || value <= MUTE_DB}
        onClick={() => commit(Math.ceil(value) - 1)}
      >
        <Minus size={12} aria-hidden="true" />
      </button>
      <input
        id={id}
        type="range"
        min={MUTE_DB}
        max={MAX_DB}
        step={1}
        value={shown}
        disabled={disabled}
        aria-valuetext={dbLabel(shown)}
        onChange={(e) => setLive(Number(e.target.value))}
        onPointerUp={(e) => commit(Number((e.target as HTMLInputElement).value))}
        onKeyUp={(e) => commit(Number((e.target as HTMLInputElement).value))}
        onBlur={() => live !== null && commit(live)}
      />
      <button
        type="button"
        className="icon-btn"
        aria-label={`${label}: to lên 1 dB`}
        title="To lên 1 dB"
        disabled={disabled || value >= MAX_DB}
        onClick={() => commit(Math.floor(value) + 1)}
      >
        <Plus size={12} aria-hidden="true" />
      </button>
      <span className="volume-value">{dbLabel(shown)}</span>
      <button
        type="button"
        className={`icon-btn ${muted ? "active" : ""}`}
        aria-label={muted ? `Bật lại ${label.toLowerCase()}` : `Tắt ${label.toLowerCase()}`}
        aria-pressed={muted}
        title={muted ? "Bật lại tiếng" : "Tắt tiếng"}
        disabled={disabled}
        onClick={toggleMute}
      >
        {muted ? <VolumeX size={13} aria-hidden="true" /> : <Volume2 size={13} aria-hidden="true" />}
      </button>
    </div>
  );
}
