/** A one-time link token kept in sessionStorage under `key`, so a reload
 * (or a sign-in round trip) after the URL is cleaned up still finds it. */
export function readToken(key: string, fromUrl: string | null): string {
  try {
    if (fromUrl) sessionStorage.setItem(key, fromUrl);
    return fromUrl ?? sessionStorage.getItem(key) ?? '';
  } catch {
    return fromUrl ?? '';
  }
}

export function forgetToken(key: string) {
  try {
    sessionStorage.removeItem(key);
  } catch { /* storage unavailable */ }
}
