/* eslint-disable @next/next/no-img-element -- the API already resizes and
   serves WebP with long caching, so next/image would only add a second hop. */
import type { PublicImage } from '@/lib/api';
import { assetSrc } from './links';

/** A branding image with its stored size, so the layout doesn't shift while it loads. */
export default function SiteImage({
  image,
  alt,
  className = '',
  eager = false,
}: {
  image: PublicImage;
  alt: string;
  className?: string;
  eager?: boolean;
}) {
  return (
    <img
      src={assetSrc(image.url)}
      width={image.width}
      height={image.height}
      alt={alt}
      loading={eager ? 'eager' : 'lazy'}
      decoding="async"
      className={className}
    />
  );
}
