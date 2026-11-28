import type { Asset } from "./api";
import { foldText } from "./timeline-math";

export type AssetKind = "video" | "audio" | "image";
export type AssetScope = "all" | "project";
export type AssetFilter = { query: string; scope: AssetScope; kind: AssetKind | "any" };

export const NO_FILTER: AssetFilter = { query: "", scope: "all", kind: "any" };

/** Video, sound only, or a still image (unknown while the file is still being read). */
export function assetKind(a: Pick<Asset, "ref">): AssetKind | null {
  const r = a.ref;
  if (!r) return null;
  if (r.still) return "image";
  return r.has_video ? "video" : "audio";
}

/**
 * The library cards to show. `query`: every word must appear in the file name, case and
 * Vietnamese diacritics ignored ("ca kin" finds "Cá Kinmedai"). `scope: "project"`: only files
 * used in the open project's timeline (`used`).
 */
export function filterAssets<A extends Pick<Asset, "id" | "original_name" | "ref">>(
  assets: A[],
  f: AssetFilter,
  used: ReadonlySet<string>,
): A[] {
  const words = foldText(f.query).split(/\s+/).filter(Boolean);
  return assets.filter((a) => {
    if (f.scope === "project" && !used.has(a.id)) return false;
    if (f.kind !== "any" && assetKind(a) !== f.kind) return false;
    const name = foldText(a.original_name);
    return words.every((w) => name.includes(w));
  });
}

export function isFiltered(f: AssetFilter): boolean {
  return f.query.trim() !== "" || f.scope !== "all" || f.kind !== "any";
}
