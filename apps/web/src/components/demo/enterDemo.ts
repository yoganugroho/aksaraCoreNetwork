/**
 * Sign in as a seeded demo account and reload the whole page there
 * (docs/design/demo-mode.md §6.1): the reload drops every cached query and
 * the auth state of the previous role. Resolves only on failure, with what
 * to tell the visitor.
 */
import { demoApi } from '@/lib/api';
import type { DemoRole } from '@/lib/demo';
import { safeNext } from '@/lib/submissions';

export async function enterDemo(role: DemoRole, next: string | null = null): Promise<'resetting' | 'failed'> {
  try {
    const { data } = await demoApi.login(role);
    window.location.assign(safeNext(next) ?? data.landing_path);
    return new Promise(() => {}); // the page is going away
  } catch (err) {
    // 503: the accounts aren't there, i.e. the nightly reset is running
    return (err as { response?: { status?: number } }).response?.status === 503 ? 'resetting' : 'failed';
  }
}
