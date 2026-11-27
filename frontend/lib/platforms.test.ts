import { describe, expect, it } from "vitest";

import { frameRect, lengthWarning, platformOf, PLATFORMS } from "./platforms";

describe("platforms", () => {
  it("recognises the platform of an output and has unique sizes", () => {
    expect(platformOf({ width: 1080, height: 1920 })?.id).toBe("vertical");
    expect(platformOf({ width: 1920, height: 1080 })?.id).toBe("youtube");
    expect(platformOf({ width: 1000, height: 1000 })).toBeUndefined();
    const sizes = PLATFORMS.map((p) => `${p.width}x${p.height}`);
    expect(new Set(sizes).size).toBe(sizes.length);
    expect(PLATFORMS.every((p) => p.width % 2 === 0 && p.height % 2 === 0)).toBe(true);
  });

  it("warns about length only past the limit", () => {
    const v = platformOf({ width: 1080, height: 1920 });
    expect(lengthWarning(v, 180_000)).toBeNull();
    expect(lengthWarning(v, 200_500)).toMatch(/^Video dài 3 phút 21 giây/);
    expect(lengthWarning(platformOf({ width: 1920, height: 1080 }), 3_600_000)).toBeNull();
  });

  it("centres the output frame in the preview area", () => {
    const near = (r: ReturnType<typeof frameRect>, e: ReturnType<typeof frameRect>) =>
      (Object.keys(e) as (keyof typeof e)[]).forEach((k) => expect(r[k]).toBeCloseTo(e[k], 6));
    near(frameRect(1000, 500, 1080, 1920), { left: 359.375, top: 0, width: 281.25, height: 500 });
    near(frameRect(800, 800, 1920, 1080), { left: 0, top: 175, width: 800, height: 450 });
    expect(frameRect(0, 0, 1920, 1080).width).toBe(0);
  });
});
