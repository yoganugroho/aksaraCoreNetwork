import type { Metadata } from 'next';
import './globals.css';
import { NextIntlClientProvider } from 'next-intl';
import { getLocale, getMessages } from 'next-intl/server';
import { SHARED, pick } from '@/i18n/areas';
import { siteName } from '@/lib/site-host';
import { AuthProvider } from '@/contexts/AuthContext';
import TimeZoneSync from '@/components/i18n/TimeZoneSync';
import { Newsreader, Inter } from 'next/font/google';

const newsreader = Newsreader({
  subsets: ['latin'],
  variable: '--font-newsreader',
  display: 'swap',
});

const inter = Inter({
  subsets: ['latin'],
  variable: '--font-inter',
  display: 'swap',
});

const site = siteName(process.env.NEXT_PUBLIC_APP_URL);

export const metadata: Metadata = {
  title: site,
  description:
    'The open-source, AI-powered journal management system by Aksara. Upload manuscripts, get instant AI peer reviews, manage editorial workflows.',
  keywords: ['journal management', 'peer review', 'AI reviewer', 'academic publishing', 'OJS alternative', 'Aksara', 'Aksara Core Network'],
  openGraph: {
    title: site,
    description: 'AI-Native Open-Source Journal Management System',
    type: 'website',
  },
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang={await getLocale()} suppressHydrationWarning>
      <head>
        {/* Apply the saved theme before first paint (see ThemeToggle). */}
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem("theme");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}})()`,
          }}
        />
      </head>
      <body className={`${inter.variable} ${newsreader.variable} font-sans antialiased`}>
        {/* Client components get the shared messages; an area's layout adds its own (src/i18n/areas.ts) */}
        <NextIntlClientProvider messages={pick(await getMessages(), SHARED)}>
          <TimeZoneSync />
          <AuthProvider>{children}</AuthProvider>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
