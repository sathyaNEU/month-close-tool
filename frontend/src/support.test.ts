import { afterEach, describe, expect, it, vi } from "vitest";

import { missingFeatures } from "./support";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("browser support", () => {
  it("finds nothing missing in a current engine", () => {
    expect(missingFeatures()).toEqual([]);
  });

  it("names what an older browser lacks", () => {
    vi.spyOn(JSON, "rawJSON").mockImplementation(() => {
      throw new TypeError("no");
    });
    expect(missingFeatures()).toEqual(["JSON.rawJSON"]);
  });
});
