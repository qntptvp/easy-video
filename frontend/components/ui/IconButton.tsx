"use client";

import type { ReactNode } from "react";

/**
 * A small square button showing only an icon. The label is required: it becomes the
 * accessible name and the hover tooltip (editor-ui rule: icon-only buttons are always labelled).
 */
export default function IconButton({
  icon,
  label,
  onClick,
  active = false,
  disabled = false,
  danger = false,
  className,
}: {
  icon: ReactNode;
  label: string;
  onClick: () => void;
  /** a toggle that is on (e.g. muted): shown pressed */
  active?: boolean;
  disabled?: boolean;
  danger?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      className={`icon-btn${danger ? " danger" : ""}${className ? ` ${className}` : ""}`}
      aria-label={label}
      aria-pressed={active || undefined}
      title={label}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
    >
      <span aria-hidden="true">{icon}</span>
    </button>
  );
}
