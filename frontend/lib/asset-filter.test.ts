import { describe, expect, it } from "vitest";

import { assetKind, filterAssets, isFiltered, NO_FILTER } from "./asset-filter";

const ref = (has_video: boolean, has_audio: boolean, still = false) => ({
  duration_ms: 1000,
  has_video,
  has_audio,
  width: null,
  height: null,
  fps: null,
  still,
});
const A = [
  { id: "ast_v1", original_name: "Cá Kinmedai Nhật.mp4", ref: ref(true, true) },
  { id: "ast_m1", original_name: "Silent Partner - Spring.mp3", ref: ref(false, true) },
  { id: "ast_i1", original_name: "Đồi mây.jpg", ref: ref(true, false, true) },
  { id: "ast_p1", original_name: "dang tai.mov", ref: null },
];

describe("library filter", () => {
  it("knows the kind of a file", () => {
    expect(A.map((a) => assetKind(a))).toEqual(["video", "audio", "image", null]);
  });

  it("finds by name without diacritics, every word must match", () => {
    const names = (q: string) => filterAssets(A, { ...NO_FILTER, query: q }, new Set()).map((a) => a.id);
    expect(names("ca kin")).toEqual(["ast_v1"]);
    expect(names("doi")).toEqual(["ast_i1"]); // đ → d
    expect(names("  ")).toEqual(A.map((a) => a.id));
    expect(names("kinmedai spring")).toEqual([]);
  });

  it("keeps only files used in the project, or one kind", () => {
    const used = new Set(["ast_v1", "ast_m1"]);
    expect(filterAssets(A, { ...NO_FILTER, scope: "project" }, used).map((a) => a.id)).toEqual(["ast_v1", "ast_m1"]);
    expect(filterAssets(A, { ...NO_FILTER, kind: "audio" }, used).map((a) => a.id)).toEqual(["ast_m1"]);
    expect(isFiltered(NO_FILTER)).toBe(false);
    expect(isFiltered({ ...NO_FILTER, kind: "image" })).toBe(true);
  });
});
