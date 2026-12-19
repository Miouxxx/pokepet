"""Kitty terminal graphics protocol pixel-art sprite preview (#71)."""

from __future__ import annotations

import base64
import io
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from PIL import Image


def is_kitty_terminal() -> bool:
    term = os.environ.get("TERM", "")
    return term == "xterm-kitty" or bool(os.environ.get("KITTY_WINDOW_ID"))


def extract_preview_png(sprite_dir: Path, scale: int = 2) -> bytes | None:
    """Extract a single upright frame from Walk/Idle and upscale with nearest-neighbor."""
    xml_path = sprite_dir / "AnimData.xml"
    if not xml_path.is_file():
        return None
    try:
        root = ET.parse(xml_path).getroot()
    except Exception:
        return None

    metas: dict[str, tuple[int, int, Path]] = {}
    copies: dict[str, str] = {}
    for el in root.findall(".//Anim"):
        name = (el.findtext("Name") or "").strip()
        if not name:
            continue
        co = (el.findtext("CopyOf") or "").strip()
        if co:
            copies[name] = co
            continue
        try:
            fw = int((el.findtext("FrameWidth") or "0").strip())
            fh = int((el.findtext("FrameHeight") or "0").strip())
        except ValueError:
            continue
        png = sprite_dir / f"{name}-Anim.png"
        if fw > 0 and fh > 0 and png.is_file():
            metas[name] = (fw, fh, png)

    chosen: tuple[int, int, Path] | None = None
    for cand in ("Idle", "Walk", "Hover", "Float", *metas.keys()):
        cur = cand
        seen = {cur}
        while cur in copies and cur not in seen:
            seen.add(cur)
            cur = copies[cur]
        if cur in metas:
            chosen = metas[cur]
            break
    if chosen is None:
        return None

    fw, fh, png_path = chosen
    try:
        with Image.open(png_path) as im:
            rgba = im.convert("RGBA")
            rows = max(1, rgba.height // fh)
            # Row 0 (front-facing / down) looks great as a preview icon!
            crop = rgba.crop((0, 0, min(fw, rgba.width), min(fh, rgba.height)))
            bbox = crop.getbbox()
            if bbox:
                crop = crop.crop(bbox)
            s = max(1, min(4, int(scale)))
            if s > 1:
                crop = crop.resize((crop.width * s, crop.height * s), Image.Resampling.NEAREST)
            buf = io.BytesIO()
            crop.save(buf, format="PNG")
            return buf.getvalue()
    except Exception:
        return None


def encode_kitty_graphics(png_bytes: bytes) -> str:
    """Encode PNG bytes as a Kitty graphics protocol escape sequence."""
    b64 = base64.b64encode(png_bytes).decode("ascii")
    chunk_size = 4096
    chunks = [b64[i : i + chunk_size] for i in range(0, len(b64), chunk_size)]
    out: list[str] = []
    for idx, chunk in enumerate(chunks):
        more = 1 if idx < len(chunks) - 1 else 0
        if idx == 0:
            out.append(f"\x1b_Ga=T,f=100,m={more};{chunk}\x1b\\")
        else:
            out.append(f"\x1b_Gm={more};{chunk}\x1b\\")
    return "".join(out)


def render_kitty_preview(sprite_dir: Path, scale: int = 2, stream: Any = None) -> bool:
    png = extract_preview_png(sprite_dir, scale=scale)
    if not png:
        return False
    target = sys.stdout if stream is None else stream
    target.write(encode_kitty_graphics(png) + "\n")
    target.flush()
    return True
