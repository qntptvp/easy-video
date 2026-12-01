"use client";

import { useSyncExternalStore } from "react";
import { PREFS, readPref, savePref, THEME_EVENT, type ThemePref } from "@/lib/theme";

function subscribe(cb: () => void): () => void {
  window.addEventListener(THEME_EVENT, cb);
  window.addEventListener("storage", cb);
  return () => {
    window.removeEventListener(THEME_EVENT, cb);
    window.removeEventListener("storage", cb);
  };
}

/** Light / dark / system for the outer pages (the editor stays dark). */
export default function ThemePicker() {
  // the stored choice; "system" during server rendering, where localStorage does not exist
  const pref = useSyncExternalStore(subscribe, readPref, () => "system" as ThemePref);
  return (
    <label className="theme-picker">
      <span>Giao diện</span>
      <select value={pref} onChange={(e) => savePref(e.target.value as ThemePref)}>
        {PREFS.map((p) => (
          <option key={p.value} value={p.value}>
            {p.label}
          </option>
        ))}
      </select>
    </label>
  );
}
