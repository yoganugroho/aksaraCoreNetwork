/**
 * Which interface messages reach the browser (tasks/web-i18n). Server
 * components read every message on the server; client components only get
 * what is sent with the page, so each page carries the shared namespaces
 * (root layout) plus its area's (the area's layout, `<AreaMessages>`), not
 * the whole file. No imports, so tests load it directly; a test checks every
 * client file stays within what its page is sent.
 */

/** Sent with every page: the shell, sign-in, and what the shell's parts use. */
export const SHARED = ['common', 'auth', 'orcid', 'nav', 'roles', 'journal', 'theme', 'notifications', 'states', 'demo'];

/** Read only by server components (the landing page), so never sent to the browser. */
export const SERVER_ONLY = ['landing'];

/** An area (a folder under src/app with its own layout) and the namespaces its
 * client components need besides the shared ones. */
export const AREAS: Record<string, string[]> = {
  'dashboard/settings': ['settings', 'testEmail', 'pool', 'publisher', 'imageTips'],
  // The site settings preview renders the public site's components in the browser
  'dashboard/journals/[id]/site': ['site', 'siteSettings', 'imageTips'],
  // The author's pages (L5)
  'dashboard/(home)': ['manuscripts'],
  'dashboard/submit': ['submissions', 'manuscripts', 'ai'],
  // The wizard's Details step has TranslationBar; the author's manuscript page shows
  // the decision letters, production and the timeline
  'dashboard/submissions': ['submissions', 'translation', 'decisions', 'production', 'timeline', 'ai'],
  'dashboard/reviews': ['reviews'],
  'review-invitation': ['reviews'],
  // Editorial (L6): desk review, peer review, decisions and production per manuscript;
  // the journal's queue, submissions and production list
  'dashboard/manuscripts': ['manuscripts', 'submissions', 'editorial', 'timeline', 'peerReview', 'decisions', 'production', 'ai', 'pool'],
  'dashboard/journals/[id]/queue': ['editorial'],
  'dashboard/journals/[id]/submissions': ['submissions', 'editorial', 'timeline'],
  'dashboard/journals/[id]/production': ['editorial'],
  // Publishing and indexing (L7)
  'dashboard/journals/[id]/issues': ['publishing', 'indexing'],
  'dashboard/journals/[id]/articles': ['publishing', 'indexing', 'translation'],
  'dashboard/journals/[id]/indexing': ['indexing'],
  'dashboard/journals/[id]/imports': ['ojsImport'],
  // Journal setup and administration (L8)
  'dashboard/journals/[id]/settings': ['journalSettings', 'pool'],
  'dashboard/journals/[id]/staff': ['staff'],
  'dashboard/journals/[id]/activity': ['activity'],
  'dashboard/journals/[id]/ai': ['journalAi', 'ai'],
  'dashboard/ai-runs': ['aiRuns', 'ai'],
  'dashboard/providers': ['providers', 'ai'],
  'dashboard/journal-specs': ['journalSpecs'],
  'dashboard/knowledge-base': ['kb'],
  'dashboard/domain-frameworks': ['frameworks'],
  'confirm-authorship': ['confirmAuthorship'],
};

/** The deepest area a file under src/app belongs to, or null. */
export function areaOf(path: string): string | null {
  const route = path.replace(/^src\/app\//, '');
  let found: string | null = null;
  for (const area of Object.keys(AREAS)) {
    if ((route === area || route.startsWith(`${area}/`)) && (!found || area.length > found.length)) found = area;
  }
  return found;
}

type Tree = { [key: string]: unknown };

/** Only the given top-level namespaces of `messages`. */
export function pick(messages: Tree, namespaces: readonly string[]): Tree {
  const out: Tree = {};
  for (const ns of namespaces) if (ns in messages) out[ns] = messages[ns];
  return out;
}
