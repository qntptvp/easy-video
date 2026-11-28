import { describe, expect, it } from "vitest";

import { fromLocalInput, parseTags, toLocalInput } from "./youtube";

describe("youtube helpers", () => {
  it("parses tags", () => {
    expect(parseTags(" kinmedai, sashimi ,, cá ")).toEqual(["kinmedai", "sashimi", "cá"]);
  });
  it("round-trips the schedule through local time", () => {
    const iso = fromLocalInput("2027-01-02T03:04");
    expect(iso).not.toBeNull();
    expect(toLocalInput(iso)).toBe("2027-01-02T03:04");
    expect(fromLocalInput("")).toBeNull();
    expect(toLocalInput(null)).toBe("");
  });
});
