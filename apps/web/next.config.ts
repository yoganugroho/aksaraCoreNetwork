import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";
import { BADGE_HOSTS } from "./src/lib/badge-embed";
import { buildCsp } from "./src/lib/csp";
import { version } from "./package.json";

const cspHeader = buildCsp({
  apiUrl: process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000",
  storageUrl: process.env.NEXT_PUBLIC_STORAGE_URL || "http://localhost:9000",
  // Hotlinked indexing badges (SCImago, openJR) on journal pages
  imgHosts: BADGE_HOSTS.map((h) => `https://${h}`),
  isDev: process.env.NODE_ENV === "development",
});

const nextConfig: NextConfig = {
  output: 'standalone',
  // Hosts other than localhost that may load the dev server, e.g. "203.0.113.5" (comma separated).
  allowedDevOrigins: process.env.ALLOWED_DEV_ORIGINS?.split(',').filter(Boolean),
  // Inlined at build time; shown at the bottom of the dashboard sidebar.
  env: { APP_VERSION: version },
  async headers() {
    return [
      {
        source: '/(.*)',
        headers: [
          {
            key: 'Content-Security-Policy',
            value: cspHeader,
          },
          {
            key: 'X-Content-Type-Options',
            value: 'nosniff',
          },
          {
            key: 'X-Frame-Options',
            value: 'DENY',
          },
          {
            key: 'X-XSS-Protection',
            value: '1; mode=block',
          },
          {
            key: 'Referrer-Policy',
            value: 'strict-origin-when-cross-origin',
          },
          // No includeSubDomains: journals serve this app on their own
          // domains, and HSTS must not reach their other subdomains.
          ...(process.env.NODE_ENV === 'development'
            ? []
            : [{ key: 'Strict-Transport-Security', value: 'max-age=31536000' }]),
        ],
      },
      // The reset link's token is in the URL; never send it on as a referrer
      // (SPEC-identity R2). Listed last so it overrides the policy above.
      {
        source: '/reset-password',
        headers: [{ key: 'Referrer-Policy', value: 'no-referrer' }],
      },
      // The same for the email verification link (SPEC-identity R3).
      {
        source: '/verify-email',
        headers: [{ key: 'Referrer-Policy', value: 'no-referrer' }],
      },
    ];
  },
};
// Finds src/i18n/request.ts (the interface language of each request)
const withNextIntl = createNextIntlPlugin();

export default withNextIntl(nextConfig);
