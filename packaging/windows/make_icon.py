#!/usr/bin/env python3
"""Generate a crisp multi-size pixel-art Poké Ball .ico file for Windows packaging via Pillow."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

ICON_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

# 16x16 pixel-art Poké Ball sprite grid (scales cleanly by integer factors to 32/48/64/128/256)
_PALETTE: dict[str, tuple[int, int, int, int]] = {
    ".": (0, 0, 0, 0),
    "K": (24, 24, 34, 255),        # dark pixel outline / center band
    "R": (232, 46, 54, 255),       # main red top
    "r": (192, 30, 42, 255),       # shaded red
    "H": (255, 132, 138, 255),     # specular red highlight
    "W": (248, 249, 252, 255),     # bright white bottom / button
    "w": (205, 212, 224, 255),     # soft shaded white
    "G": (148, 156, 174, 255),     # button inner shadow
}

_GRID_16 = [
    ".....KKKKKK.....",
    "...KKRRRRRRKK...",
    "..KRRHHRRRRRrK..",
    ".KRHHRRRRRRRrrK.",
    ".KRRRRRRRRRRrrK.",
    "KRRRRRRRRRRRRrrK",
    "KRRRRRKKKKRRRRrK",
    "KKKKKKKWWKKKKKKK",
    "KKKKKKWGGWKKKKKK",
    "KWWWWWKKKKWWWWwK",
    "KWWWWWWWWWWWWwwK",
    ".KWWWWWWWWWWwwK.",
    ".KWWWWWWWWWWwwK.",
    "..KWWWWWWWWwwK..",
    "...KKwwwwwwKK...",
    ".....KKKKKK.....",
]


def render_pokeball_base_image(grid_size: int = 16) -> Image.Image:
    """Render the 16x16 pixel-art Poké Ball base RGBA image."""
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    px = img.load()
    for y, row in enumerate(_GRID_16):
        for x, ch in enumerate(row):
            px[x, y] = _PALETTE[ch]
    if grid_size != 16:
        img = img.resize((grid_size, grid_size), Image.Resampling.NEAREST)
    return img


def generate_pokeball_ico(output_path: Path) -> Path:
    """Generate a multi-resolution Windows .ico file (16..256 px) with crisp pixel-art scaling."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    base = render_pokeball_base_image(16)
    master = base.resize((256, 256), Image.Resampling.NEAREST)
    # Pillow resizes from master for each size in `sizes`; append_images gives exact NEAREST frames
    sized_frames = [base.resize(sz, Image.Resampling.NEAREST) for sz in ICON_SIZES[:-1]]
    master.save(
        out,
        format="ICO",
        sizes=ICON_SIZES,
        append_images=sized_frames,
    )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate pixel-art Poké Ball Windows .ico")
    default_out = Path(__file__).resolve().parent / "pokepet.ico"
    parser.add_argument("--output", "-o", type=Path, default=default_out, help="Output .ico path")
    args = parser.parse_args(argv)
    out = generate_pokeball_ico(args.output)
    print(f"Icone Pokepet generee : {out} ({out.stat().st_size} octets)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
