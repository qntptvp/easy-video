"use client";

import { ChevronDown, ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";

/** A titled group of properties that can be collapsed (inspector sections). */
export default function Section({
  title,
  children,
  defaultOpen = true,
  actions,
}: {
  title: string;
  children: ReactNode;
  defaultOpen?: boolean;
  /** small controls shown at the right of the heading (e.g. a reset button) */
  actions?: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="ui-section">
      <div className="ui-section-head">
        <button type="button" className="ui-section-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
          {title}
        </button>
        {actions}
      </div>
      {open && <div className="ui-section-body">{children}</div>}
    </section>
  );
}
