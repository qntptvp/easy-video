/** Light / dark theme of the outer pages. The editor is always dark (video colours are judged
 * against a dark surround); the other pages follow the choice, by default the system's. */

export type ThemePref = "system" | "light" | "dark";
export type Theme = "light" | "dark";

export const THEME_KEY = "easyvideo.theme";
export const THEME_EVENT = "easyvideo:theme";
export const PREFS: readonly { value: ThemePref; label: string }[] = [
  { value: "system", label: "Theo máy" },
  { value: "light", label: "Sáng" },
  { value: "dark", label: "Tối" },
];

/** Pages that keep the dark theme whatever the choice: the editor. */
export function alwaysDark(pathname: string): boolean {
  return pathname.startsWith("/projects/");
}

export function parsePref(v: string | null | undefined): ThemePref {
  return v === "light" || v === "dark" ? v : "system";
}

export function resolveTheme(pref: ThemePref, systemDark: boolean, pathname: string): Theme {
  if (alwaysDark(pathname)) return "dark";
  if (pref === "system") return systemDark ? "dark" : "light";
  return pref;
}

/** Runs in <head> before the first paint (no flash of the wrong theme); same rules as above. */
export const THEME_SCRIPT = `(function(){try{var p=localStorage.getItem(${JSON.stringify(THEME_KEY)});
var t=location.pathname.indexOf("/projects/")===0?"dark":p==="light"||p==="dark"?p:
(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");
document.documentElement.setAttribute("data-theme",t)}catch(e){}})()`;

export function readPref(): ThemePref {
  try {
    return parsePref(window.localStorage.getItem(THEME_KEY));
  } catch {
    return "system";
  }
}

export function savePref(pref: ThemePref): void {
  try {
    window.localStorage.setItem(THEME_KEY, pref);
  } catch {
    // private mode: the choice lasts for this page only
  }
  window.dispatchEvent(new Event(THEME_EVENT));
}
