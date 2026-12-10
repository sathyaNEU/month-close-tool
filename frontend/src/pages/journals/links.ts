// A journal's links (Stage 16d-1): what the server takes, an https:// address with no spaces, checked as typed; and
// the site each goes to, shown beside its label.

const HTTPS = /^https:\/\/\S+$/;

/** Whether the server takes the address: https only, so a link can never run script or open another scheme. */
export function isHttpsLink(url: string): boolean {
  return url.length <= 2000 && HTTPS.test(url);
}

/** The site a link goes to; nothing for an address the browser can't read. */
export function hostOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return "";
  }
}
