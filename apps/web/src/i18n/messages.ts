/**
 * Interface messages (tasks/web-i18n): English is bundled; a language pack's
 * messages are laid over it, so any key the pack lacks shows the English one.
 */

export type Messages = { [key: string]: string | Messages };

/** `pack` over `base`, key by key: only strings replace strings; anything
 * else in the pack (a wrong shape, an unknown key) is ignored. */
export function withFallback(base: Messages, pack: Messages | null | undefined): Messages {
  if (!pack) return base;
  const out: Messages = {};
  for (const [key, value] of Object.entries(base)) {
    const theirs = pack[key];
    if (typeof value === 'string') {
      out[key] = typeof theirs === 'string' && theirs.trim() ? theirs : value;
    } else {
      out[key] = withFallback(value, theirs && typeof theirs === 'object' ? theirs : null);
    }
  }
  return out;
}

/** Every key path of `messages`, dotted ("auth.login.title"). */
export function keyPaths(messages: Messages, prefix = ''): string[] {
  return Object.entries(messages).flatMap(([key, value]) =>
    typeof value === 'string' ? [`${prefix}${key}`] : keyPaths(value, `${prefix}${key}.`),
  );
}
