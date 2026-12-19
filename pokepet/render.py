"""Backward-compatible re-export shim for pokepet.platform.linux.render (GTK3/Cairo guarded)."""

from __future__ import annotations

from .platform.linux.render import (  # noqa: F401
    DIR_LEFT_8,
    DIR_RIGHT_8,
    TICKS_PER_SECOND,
    AnimMeta,
    LoadedAnim,
    MonitorOverlayWindow,
    ScaledSurfaceCache,
    SpritePack,
    _CAIRO_AVAILABLE,
    _GTK_AVAILABLE,
    cairo_edge_matrix,
    convert_shadow_tile,
    parse_hex_tint,
    pil_to_cairo_surface,
)

__all__ = [
    "DIR_LEFT_8",
    "DIR_RIGHT_8",
    "TICKS_PER_SECOND",
    "AnimMeta",
    "LoadedAnim",
    "MonitorOverlayWindow",
    "ScaledSurfaceCache",
    "SpritePack",
    "_CAIRO_AVAILABLE",
    "_GTK_AVAILABLE",
    "cairo_edge_matrix",
    "convert_shadow_tile",
    "parse_hex_tint",
    "pil_to_cairo_surface",
]
