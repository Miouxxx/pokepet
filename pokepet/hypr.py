"""Backward-compatible re-export shim for pokepet.platform.linux.hypr."""

from __future__ import annotations

from .platform.linux.hypr import (  # noqa: F401
    GdkMonitorSnapshot,
    HyprEventListener,
    HyprMonitorInfo,
    WindowRect,
    filter_walkable_windows,
    hyprland_socket2_path,
    is_walkable_window,
    match_gdk_and_hypr_monitors,
    parse_hyprland_clients,
    parse_hyprland_monitors,
    query_hyprland_clients,
    query_hyprland_cursorpos,
    query_hyprland_monitors,
    snapshot_gdk_monitors,
)

__all__ = [
    "GdkMonitorSnapshot",
    "HyprEventListener",
    "HyprMonitorInfo",
    "WindowRect",
    "filter_walkable_windows",
    "hyprland_socket2_path",
    "is_walkable_window",
    "match_gdk_and_hypr_monitors",
    "parse_hyprland_clients",
    "parse_hyprland_monitors",
    "query_hyprland_clients",
    "query_hyprland_cursorpos",
    "query_hyprland_monitors",
    "snapshot_gdk_monitors",
]
