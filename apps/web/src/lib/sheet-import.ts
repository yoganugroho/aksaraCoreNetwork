/** Past issues from a CSV or XLSX sheet: the API's shapes and pure helpers. Calls are in sheet-import-api.ts. */

export interface SheetIssueRow {
  row: number;
  volume: number | null;
  number: string | null;
  year: number;
  title: string | null;
  /** Set when the journal has this issue already (made by an earlier import) */
  issue_id: string | null;
  articles: number;
}

export interface SheetRowError {
  row: number;
  column: string | null;
  message: string;
}

export interface SheetPreview {
  issues: SheetIssueRow[];
  errors: SheetRowError[];
}

/** What the import will write: new issues, issues added to, and articles. */
export function previewTotals(p: SheetPreview): { newIssues: number; existingIssues: number; articles: number } {
  const existingIssues = p.issues.filter((i) => i.issue_id).length;
  return {
    newIssues: p.issues.length - existingIssues,
    existingIssues,
    articles: p.issues.reduce((n, i) => n + i.articles, 0),
  };
}

/** The row errors a refused import sends (422, detail.rows), if any. */
export function refusedRows(err: unknown): SheetRowError[] {
  const rows = (err as { response?: { data?: { detail?: { rows?: unknown } } } })?.response?.data?.detail?.rows;
  return Array.isArray(rows) ? (rows as SheetRowError[]) : [];
}
