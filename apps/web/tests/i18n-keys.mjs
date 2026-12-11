// Reading which message keys the source uses (tasks/web-i18n). Shared by
// the i18n tests; not a test file itself.
import { readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

export function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(tsx?|mts)$/.test(name) ? [path] : [];
  });
}

// A translator made here, or one passed in and named by a marker comment
// ("// i18n: t = site") where the code receives it.
export const TRANSLATOR = /(?:(?:const|let)\s+(\w+)\s*=\s*(?:await\s+)?(?:useTranslations|getTranslations)\(\s*(?:'([^']*)'|"([^"]*)"|\{\s*[^}]*namespace:\s*'([^']*)'[^}]*\})?\s*\)|\/\/\s*i18n:\s*(\w+)\s*=\s*([\w.]*))/g;

/** The keys one source file uses: exact ones, and prefixes of runtime keys.
 * A call belongs to the nearest translator of that name declared before it
 * (two components in one file may each have their own `t`). */
export function keysIn(source) {
  const decls = [...source.matchAll(TRANSLATOR)].map((m) => ({
    name: m[1] ?? m[5],
    ns: m[2] ?? m[3] ?? m[4] ?? m[6] ?? '',
    at: m.index,
  }));
  const exact = [];
  const prefixes = [];
  for (const name of new Set(decls.map((d) => d.name))) {
    const mine = decls.filter((d) => d.name === name);
    const call = new RegExp(`\\b${name}(?:\\.(?:rich|markup|has|raw))?\\(\\s*(?:'([^']+)'|"([^"]+)"|\`([^\`]+)\`|([A-Za-z_$][\\w.$]*)\\s*[,)])`, 'g');
    for (const c of source.matchAll(call)) {
      const decl = mine.filter((d) => d.at < c.index).at(-1);
      if (!decl) continue;
      const key = (k) => (decl.ns ? `${decl.ns}.${k}` : k);
      const literal = c[1] ?? c[2];
      if (literal) exact.push(key(literal));
      else if (c[3] !== undefined) prefixes.push(key(c[3].split('${')[0].replace(/\.$/, '')));
      else if (decl.ns) prefixes.push(decl.ns); // t(variable): anything in its namespace
    }
  }
  return { exact, prefixes };
}

