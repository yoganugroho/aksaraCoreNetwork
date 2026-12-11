"""
Public site branding rules (SPEC-journal-setup R8, R9): preset checks, the
accent contrast floor, and image re-encoding.

Images are decoded and saved again as WebP. That drops EXIF and other
metadata (board photos can carry GPS), caps their size, and means what we
serve is an image Pillow wrote, not the bytes that were uploaded.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from app.files.types import JPEG, PNG, detect_media_type
from app.models.journal import SiteFont, SiteTemplate
from app.models.journal_site import AssetKind

WEBP = "image/webp"
MB = 1024 * 1024

# Refuse decompression bombs outright instead of only warning.
Image.MAX_IMAGE_PIXELS = 40_000_000

# Light page background (globals.css --color-bg, oklch(0.98 0.006 85)) in sRGB.
PAGE_BG = (249, 248, 244)
MIN_CONTRAST = 4.5

_HEX = re.compile(r"^#[0-9a-f]{6}$")
_ORCID = re.compile(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")


@dataclass(frozen=True)
class ImageRule:
    max_bytes: int
    max_side: int  # longest edge after resizing


IMAGE_RULES: dict[AssetKind, ImageRule] = {
    AssetKind.LOGO: ImageRule(1 * MB, 800),
    AssetKind.COVER: ImageRule(5 * MB, 2400),
    AssetKind.BOARD_PHOTO: ImageRule(1 * MB, 600),
    AssetKind.INDEXER_LOGO: ImageRule(1 * MB, 800),
}
ACCEPTED_TYPES = frozenset({PNG, JPEG, WEBP})


# ── Presets ────────────────────────────────────────────────────────────────


def check_template(v: Any) -> SiteTemplate:
    try:
        return SiteTemplate(v)
    except ValueError:
        raise ValueError("Use CLASSIC, COVER or MINIMAL") from None


def check_font(v: Any) -> SiteFont:
    try:
        return SiteFont(v)
    except ValueError:
        raise ValueError("Pick one of the listed font pairs") from None


def _luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def hex_to_rgb(v: str) -> tuple[int, int, int]:
    return int(v[1:3], 16), int(v[3:5], 16), int(v[5:7], 16)


def check_accent(v: Any) -> str:
    """
    The accent colours links and buttons (with white text), so it must read
    on the light page. The page background is the lighter of the two
    surfaces it meets, which makes it the binding check.
    """
    if not isinstance(v, str) or not _HEX.match(v.lower()):
        raise ValueError("Use a colour like #1e3a5f")
    v = v.lower()
    ratio = contrast(hex_to_rgb(v), PAGE_BG)
    if ratio < MIN_CONTRAST:
        raise ValueError(
            f"Too light to use for links and buttons ({ratio:.1f}:1, needs"
            f" {MIN_CONTRAST}:1). Pick a darker shade."
        )
    return v


def check_orcid(v: Any) -> str:
    if not isinstance(v, str) or not _ORCID.match(v.strip().upper()):
        raise ValueError("Use the 16-digit form, e.g. 0000-0002-1825-0097")
    return v.strip().upper()


# ── Images ─────────────────────────────────────────────────────────────────


class ImageRejectedError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ProcessedImage:
    data: bytes
    media_type: str
    width: int
    height: int


def process_image(data: bytes, kind: AssetKind) -> ProcessedImage:
    """Check type and size, then re-encode as WebP within the kind's bounds."""
    rule = IMAGE_RULES[kind]
    if len(data) > rule.max_bytes:
        raise ImageRejectedError(
            413, f"The image is larger than {rule.max_bytes // MB} MB"
        )
    if detect_media_type(data) not in ACCEPTED_TYPES:
        # SVG is refused here too: it can carry scripts.
        raise ImageRejectedError(415, "Use a PNG, JPEG or WebP image")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            img = ImageOps.exif_transpose(img)
            img.thumbnail((rule.max_side, rule.max_side))
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            out = io.BytesIO()
            img.save(out, format="WEBP", quality=85, method=6)
            width, height = img.size
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise ImageRejectedError(415, "The image could not be read") from None
    return ProcessedImage(out.getvalue(), WEBP, width, height)
