// The nonce the app gave this page (Stage 14, ui.py): Mantine's and AG Grid's <style> elements carry it, so the
// content security policy allows them and still refuses any other inline style. Without the app (the dev server),
// the page keeps its placeholder, and no policy asks for one.

const MARK = "__CSP_NONCE__";

function read(): string | undefined {
  if (typeof document === "undefined") return undefined;
  const content = document.querySelector<HTMLMetaElement>('meta[name="csp-nonce"]')?.content;
  return content === undefined || content === "" || content === MARK ? undefined : content;
}

export const styleNonce: string | undefined = read();
