#!/usr/bin/env python3
"""Backward-compatible shim launching and re-exporting pokepet.engine."""

from __future__ import annotations

import sys

from pokepet import pid_path, runtime_dir, socket_path  # noqa: F401
from pokepet.engine import PokepetOverlay, main, parse_args  # noqa: F401
from pokepet.hypr import (  # noqa: F401
    GdkMonitorSnapshot,
    HyprMonitorInfo,
    WindowRect,
    match_gdk_and_hypr_monitors,
    parse_hyprland_monitors,
    query_hyprland_clients,
    query_hyprland_monitors,
    snapshot_gdk_monitors,
)
from pokepet.physics import (  # noqa: F401
    EDGE_BOTTOM,
    EDGE_INWARD_NORMAL,
    EDGE_LABELS_FR,
    EDGE_LEFT,
    EDGE_RIGHT,
    EDGE_ROTATION_DEG,
    EDGE_TOP,
    MonitorInfo,
    PerimeterPose,
    PerimeterSegment,
    PerimeterTrack,
    PokemonPet,
    SparkleParticle,
    build_floor_only_segments,
    build_union_outer_perimeter,
    pet_global_bbox,
    reposition_pets_on_track,
    rotate_local_to_global,
)
from pokepet.render import (  # noqa: F401
    AnimMeta,
    LoadedAnim,
    MonitorOverlayWindow,
    SpritePack,
    cairo_edge_matrix,
    pil_to_cairo_surface,
)

if __name__ == "__main__":
    sys.exit(main())
