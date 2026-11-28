import { describe, expect, it } from "vitest";

import type { Clip } from "./api";
import { allClipsVolume, commonVolume } from "./clip-volume";

const clip = (id: string, volume_db: number) =>
  ({ id, asset_id: "ast_x", in_ms: 0, out_ms: 1000, volume_db, frame_x: 0.5 }) as Clip;

describe("clip volume", () => {
  it("is common only when every clip agrees", () => {
    expect(commonVolume([clip("clp_1", -6), clip("clp_2", -6)])).toBe(-6);
    expect(commonVolume([clip("clp_1", -6), clip("clp_2", 0)])).toBeNull();
    expect(commonVolume([])).toBeNull();
  });
  it("only changes the clips that differ", () => {
    const ops = allClipsVolume([clip("clp_1", -60), clip("clp_2", 0)], -60);
    expect(ops).toEqual([{ op: "set_clip_volume", clip_id: "clp_2", volume_db: -60 }]);
  });
});
