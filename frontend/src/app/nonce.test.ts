import { afterEach, describe, expect, it, vi } from "vitest";

// The page's nonce (Stage 14) reaches every <style> the app makes, the modals' scroll lock's included: without it, the
// content security policy refuses that style whenever a modal opens.
describe("the page's nonce", () => {
  afterEach(() => {
    document.head.innerHTML = "";
    vi.resetModules();
  });

  it("is given to the modals' scroll lock as well as to Mantine and AG Grid", async () => {
    document.head.innerHTML = '<meta name="csp-nonce" content="n0nce-of-this-page">';
    vi.resetModules();
    const { styleNonce } = await import("./nonce");
    const { getNonce } = await import("get-nonce");
    expect(styleNonce).toBe("n0nce-of-this-page");
    expect(getNonce()).toBe("n0nce-of-this-page");
  });

  it("is none on the dev server, where the page keeps its placeholder", async () => {
    document.head.innerHTML = '<meta name="csp-nonce" content="__CSP_NONCE__">';
    vi.resetModules();
    const { getNonce } = await import("get-nonce"); // a package: its state outlives resetModules
    const before = getNonce();
    const { styleNonce } = await import("./nonce");
    expect(styleNonce).toBeUndefined();
    expect(getNonce()).toBe(before); // the placeholder is never given out as a nonce
    expect(getNonce()).not.toBe("__CSP_NONCE__");
  });
});
