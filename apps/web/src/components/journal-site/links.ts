import { API_URL } from '@/lib/api';

/**
 * Absolute link back to the platform. Empty base keeps links relative, which is
 * right on /j/{short_name}; a journal served on its own domain sets
 * NEXT_PUBLIC_APP_URL so sign-in and submit go to the main host.
 */
export function platformHref(path: string): string {
  return `${process.env.NEXT_PUBLIC_APP_URL ?? ''}${path}`;
}

/** Image paths from the API are relative to it. */
export function assetSrc(path: string): string {
  return `${API_URL}${path}`;
}
