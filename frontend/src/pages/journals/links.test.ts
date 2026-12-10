import { describe, expect, it } from "vitest";

import { hostOf, isHttpsLink } from "./links";

describe("a journal's links", () => {
  it("takes https addresses only, as the server does", () => {
    expect(isHttpsLink("https://contracts.example/carrier-2026?rev=3")).toBe(true);
    for (const refused of [
      "http://plain.example/x",
      "javascript:alert(1)",
      "https://has space.example",
      "HTTPS://upper.example",
      " https://leading.example",
      "https://",
      `https://long.example/${"x".repeat(2000)}`,
    ]) {
      expect(isHttpsLink(refused), refused).toBe(false);
    }
  });

  it("shows the site a link goes to, and nothing for one it can't read", () => {
    expect(hostOf("https://contracts.example:8443/carrier")).toBe("contracts.example:8443");
    expect(hostOf("https://[")).toBe("");
  });
});
