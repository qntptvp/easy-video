import { describe, expect, it } from "vitest";
import { alwaysDark, parsePref, resolveTheme } from "./theme";

describe("theme", () => {
  it("keeps the editor dark whatever the choice", () => {
    expect(alwaysDark("/projects/abc")).toBe(true);
    expect(alwaysDark("/profiles")).toBe(false);
    expect(resolveTheme("light", false, "/projects/abc")).toBe("dark");
  });

  it("follows the system by default, the choice otherwise", () => {
    expect(resolveTheme("system", false, "/")).toBe("light");
    expect(resolveTheme("system", true, "/plan")).toBe("dark");
    expect(resolveTheme("dark", false, "/plan")).toBe("dark");
    expect(resolveTheme("light", true, "/system")).toBe("light");
  });

  it("reads unknown stored values as system", () => {
    expect(parsePref(null)).toBe("system");
    expect(parsePref("blue")).toBe("system");
    expect(parsePref("light")).toBe("light");
  });
});
