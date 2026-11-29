import { describe, expect, it } from "vitest";

import { cleanable, formatBytes, type RendersUsage } from "./renders";

describe("render files", () => {
  it("writes sizes", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1536)).toBe("1,5 KB");
    expect(formatBytes(365 * 1024 * 1024)).toBe("365 MB");
    expect(formatBytes(2.25 * 1024 ** 3)).toBe("2,3 GB");
  });

  it("counts what cleaning would delete", () => {
    const u: RendersUsage = {
      total: { files: 5, bytes: 500 },
      uploaded: { files: 2, bytes: 200 },
      orphan: { files: 1, bytes: 10 },
    };
    expect(cleanable(u)).toEqual({ files: 3, bytes: 210 });
  });
});
