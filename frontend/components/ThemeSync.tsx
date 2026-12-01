"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";
import { readPref, resolveTheme, THEME_EVENT, THEME_KEY } from "@/lib/theme";

/** Keeps <html data-theme> right after client-side navigation (editor ↔ outer pages), a new
 * choice, a choice made in another tab, or a change of the system theme. The first paint is
 * handled by THEME_SCRIPT in the root layout. */
export default function ThemeSync() {
  const pathname = usePathname();
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const theme = resolveTheme(readPref(), media.matches, pathname);
      document.documentElement.setAttribute("data-theme", theme);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === THEME_KEY) apply();
    };
    apply();
    media.addEventListener("change", apply);
    window.addEventListener(THEME_EVENT, apply);
    window.addEventListener("storage", onStorage);
    return () => {
      media.removeEventListener("change", apply);
      window.removeEventListener(THEME_EVENT, apply);
      window.removeEventListener("storage", onStorage);
    };
  }, [pathname]);
  return null;
}
