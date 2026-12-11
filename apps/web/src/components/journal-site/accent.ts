/**
 * The journal's accent colour, as the CSS variables the site uses in light and
 * dark mode. The API refuses accents that fail 4.5:1 on the light page
 * (app/journal_setup/branding.py); here the dark-mode shade is lightened until
 * it passes on the dark page.
 */

type RGB = [number, number, number];

const toLinear = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const fromLinear = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);

function hexToRgb(hex: string): RGB {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as RGB;
}

function rgbToOklch([r, g, b]: RGB): RGB {
  const [lr, lg, lb] = [r, g, b].map(toLinear);
  const l = Math.cbrt(0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb);
  const m = Math.cbrt(0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb);
  const s = Math.cbrt(0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb);
  const L = 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s;
  const A = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const B = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  return [L, Math.hypot(A, B), Math.atan2(B, A)];
}

function oklchToRgb([L, C, H]: RGB): RGB {
  const A = C * Math.cos(H);
  const B = C * Math.sin(H);
  const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3;
  const m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3;
  const s = (L - 0.0894841775 * A - 1.291485548 * B) ** 3;
  const rgb = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  return rgb.map((c) => Math.min(1, Math.max(0, fromLinear(c)))) as RGB;
}

function luminance(rgb: RGB): number {
  const [r, g, b] = rgb.map(toLinear);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastRatio(a: RGB, b: RGB): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const css = ([L, C, H]: RGB) => `oklch(${L.toFixed(3)} ${C.toFixed(3)} ${((H * 180) / Math.PI).toFixed(1)})`;

// Light and dark page backgrounds from globals.css, in sRGB.
const LIGHT_BG = hexToRgb('#f9f8f4');
const DARK_BG = oklchToRgb([0.17, 0.005, (85 * Math.PI) / 180]);

/** Contrast of an accent on the light page: what the API checks. */
export function lightContrast(hex: string): number {
  return contrastRatio(hexToRgb(hex), LIGHT_BG);
}

export const HEX_RE = /^#[0-9a-fA-F]{6}$/;

/** CSS custom properties for a JournalSite root, or {} for the platform default. */
export function accentVars(hex: string | null): Record<string, string> {
  if (!hex || !HEX_RE.test(hex)) return {};
  const base = rgbToOklch(hexToRgb(hex));
  let dark: RGB = [Math.max(base[0], 0.7), base[1], base[2]];
  while (dark[0] < 0.97 && contrastRatio(oklchToRgb(dark), DARK_BG) < 4.5) {
    dark = [dark[0] + 0.02, dark[1], dark[2]];
  }
  return {
    '--site-brand': hex,
    '--site-brand-hover': css([Math.max(0, base[0] - 0.06), base[1], base[2]]),
    '--site-brand-dark': css(dark),
    '--site-brand-dark-hover': css([Math.min(1, dark[0] + 0.06), dark[1], dark[2]]),
  };
}
