import { describe, expect, it } from "vitest";

import { sampleSentence } from "./profiles";

describe("profile preview sentence", () => {
  it("uses the chosen forms of address and topic", () => {
    expect(sampleSentence({ address_self: "tôi", address_viewer: "các bạn", topic: "travel" })).toBe(
      "Chào các bạn, hôm nay tôi sẽ cùng các bạn đi một nơi rất đẹp. Các bạn xem đến cuối nhé!",
    );
    expect(sampleSentence({ address_self: "", address_viewer: "", topic: "x" })).toContain("mình sẽ cùng bạn");
  });
});
