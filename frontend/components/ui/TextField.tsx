"use client";

import { useId, useRef, useState } from "react";

/**
 * A labelled text box that commits once (Enter or blur), like `Field` for numbers.
 * Shift+Enter adds a line break when `multiline`. Esc restores the saved text.
 * Typing here never triggers editor shortcuts.
 */
export default function TextField({
  label,
  value,
  onCommit,
  multiline = false,
  placeholder,
  maxLength,
  allowEmpty = false,
}: {
  label: string;
  value: string;
  onCommit: (v: string) => void;
  multiline?: boolean;
  placeholder?: string;
  maxLength?: number;
  allowEmpty?: boolean;
}) {
  const id = useId();
  const [text, setText] = useState(value);
  const [seen, setSeen] = useState(value);
  if (seen !== value) {
    setSeen(value);
    setText(value);
  }
  const cancelled = useRef(false);
  const commit = () => {
    if (cancelled.current) {
      cancelled.current = false;
      return;
    }
    const v = text.trim();
    if (!v && !allowEmpty) setText(value);
    else if (v !== value) onCommit(v);
  };
  const common = {
    id,
    value: text,
    placeholder,
    maxLength,
    autoComplete: "off",
    className: "textfield-input",
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setText(e.target.value),
    onBlur: commit,
    onKeyDown: (e: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      e.stopPropagation();
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        e.currentTarget.blur();
      } else if (e.key === "Escape") {
        cancelled.current = true; // the blur below must not save the edited text
        setText(value);
        e.currentTarget.blur();
      }
    },
  };
  return (
    <div className="textfield">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      {multiline ? <textarea rows={2} {...common} /> : <input {...common} />}
    </div>
  );
}
