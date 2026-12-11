import {
  Atkinson_Hyperlegible,
  Crimson_Pro,
  IBM_Plex_Sans,
  IBM_Plex_Serif,
  Inter,
  Newsreader,
  Source_Sans_3,
  Source_Serif_4,
} from 'next/font/google';
import type { SiteFont } from '@/lib/api';

// Every pair writes the same two variables; .journal-site in globals.css maps
// them onto --font-serif / --font-sans. preload: false, so a browser only
// downloads the pair the page actually uses. next/font needs literal options.
const newsreader = Newsreader({ subsets: ['latin'], display: 'swap', preload: false, variable: '--site-serif' });
const inter = Inter({ subsets: ['latin'], display: 'swap', preload: false, variable: '--site-sans' });
const sourceSerif = Source_Serif_4({ subsets: ['latin'], display: 'swap', preload: false, variable: '--site-serif' });
const sourceSans = Source_Sans_3({ subsets: ['latin'], display: 'swap', preload: false, variable: '--site-sans' });
const crimson = Crimson_Pro({ subsets: ['latin'], display: 'swap', preload: false, variable: '--site-serif' });
const atkinson = Atkinson_Hyperlegible({
  subsets: ['latin'],
  display: 'swap',
  preload: false,
  weight: ['400', '700'],
  variable: '--site-sans',
});
const plexSerif = IBM_Plex_Serif({
  subsets: ['latin'],
  display: 'swap',
  preload: false,
  weight: ['400', '600'],
  variable: '--site-serif',
});
const plexSans = IBM_Plex_Sans({
  subsets: ['latin'],
  display: 'swap',
  preload: false,
  weight: ['400', '500', '600'],
  variable: '--site-sans',
});

export const FONT_PAIRS: Record<SiteFont, { label: string; className: string }> = {
  NEWSREADER_INTER: { label: 'Newsreader + Inter', className: `${newsreader.variable} ${inter.variable}` },
  SOURCE_SERIF_SANS: { label: 'Source Serif + Source Sans', className: `${sourceSerif.variable} ${sourceSans.variable}` },
  CRIMSON_ATKINSON: { label: 'Crimson Pro + Atkinson Hyperlegible', className: `${crimson.variable} ${atkinson.variable}` },
  PLEX_SERIF_SANS: { label: 'IBM Plex Serif + Plex Sans', className: `${plexSerif.variable} ${plexSans.variable}` },
};
