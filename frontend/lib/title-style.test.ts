import { describe, expect, it } from "vitest";

import { fullStyle, rgba, titleCss } from "./title-style";

describe("text element look → preview CSS", () => {
  it("fills defaults like the backend", () => {
    expect(fullStyle(null).outline).toBe(4);
    expect(fullStyle({ color: "#FFE600" }).color).toBe("#FFE600");
  });

  it("converts colours with opacity", () => {
    expect(rgba("#1E5EFF", 0.5)).toBe("rgba(30, 94, 255, 0.5)");
  });

  it("sizes are relative to a 1080 px frame height", () => {
    // the render's font size is Arial's line height (2288/2048 em), so the CSS size is smaller
    const css = titleCss({ outline: 0 }, 108 * (2288 / 2048));
    expect(css.fontSize).toBe("10cqh");
    expect(css.WebkitTextStroke).toBeUndefined();
  });

  it("outline, shadow and box", () => {
    const css = titleCss(
      { color: "#000000", outline: 3, shadow: 4, box: true, box_color: "#FFD400", box_opacity: 1, box_padding: 54 },
      54,
    );
    expect(css.color).toBe("#000000");
    expect(css.WebkitTextStroke).toBe("0.556cqh #000000"); // drawn twice as wide, half under the fill
    expect(css.paintOrder).toBe("stroke fill");
    expect(css.textShadow).toContain("rgba(0, 0, 0, 0.5)");
    expect(css.background).toBe("rgba(255, 212, 0, 1)");
    expect(css.padding).toBe("5cqh");
  });

  it("font, weight and slant", () => {
    const css = titleCss({ font: "Georgia", bold: false, italic: true }, 60);
    expect([css.fontFamily, css.fontWeight, css.fontStyle]).toEqual(['"Georgia", sans-serif', "400", "italic"]);
  });
});
